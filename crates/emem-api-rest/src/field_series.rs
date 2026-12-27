//! `s2_index_series@1`: a spectral index over an area, through time, as one
//! signed derivation.
//!
//! A trajectory is one 10 m cell. A field, a plot or a catchment is thousands
//! of them, and the honest summary of an area on a date is a distribution, not
//! a number: how much of it the sky let the satellite see, and what the clear
//! part looked like. This reads every pinned Sentinel-2 scene in a window over
//! the area, masks each pixel by its scene classification, computes the index
//! per pixel, and reports per scene the clear-sky fraction and the
//! distribution (median, p10..p90, mean, std) over the clear pixels whose
//! centres fall inside the area. Scenes the sky mostly hid are listed with the
//! reason, never dropped silently and never averaged in.
//!
//! On top of the rows it states three things a reader would otherwise compute
//! wrongly by eye, each with the caution that bounds it:
//! - a Theil-Sen trend with Kendall's S and a normal-approximation p, which
//!   does not remove the seasonal cycle and says so;
//! - a same-season anomaly for the latest scene, against earlier years' scenes
//!   within 30 days of its day-of-year, when the window holds any;
//! - a block map per scene (frames an animation can play) and a first-to-last
//!   change map as GeoJSON, with the day-of-year gap that confounds it.
//!
//! Everything is pinned in the signed record: the scene ids and assets, the
//! mask policy, the index formula, the quantile rule, the selection rule. A
//! stranger re-derives every number from the same scenes.
//!
//! `sensor: "landsat"` reads Landsat 8 and 9 Collection 2 Level-2 surface
//! reflectance instead, signed as `landsat_index_series@1`: the same indices
//! on the corresponding OLI bands, 30 m pixels masked by QA_PIXEL bits, the
//! same rows and statistics. It reaches back to 2013, before Sentinel-2.

use emem_storage::PutAttestationDetached;
use std::time::Instant;

use axum::extract::State;
use axum::Json;
use serde::Deserialize;
use serde_json::{json, Value as JsonValue};

use emem_fact::{Derivation, DerivativeFact, Fact, FactCid, FieldBinding};

use crate::band_raster::{
    aoi_cid, bad_request, parse_ymd, read_masked_scene, scene_tslot, scl_asset, upstream_error,
    BBox, DEFAULT_SCL_REJECT, MAX_SIDE_PX, S2_BANDS,
};
use crate::change_attribution::json_to_cbor;
use crate::{ApiError, AppState, EmemJson, ErrorBody, ErrorCode};

const FN_KEY: &str = "s2_index_series@1";
/// Scenes read per series. Each is four COG window reads (two bands, and the
/// scene classification under each). A 14-month window at Ludhiana held 94
/// capture dates, so the old cap of 24 kept about one in four: too few to
/// date a season to within a week. 24 scenes over a small plot answered in
/// 4.7 s on emem.dev (2026-10-24), so 96 is about 20 s, and a call that
/// outlives a host's timeout still fills the cache for the retry.
const MAX_SCENES: usize = 96;

/// A caution when the scene count asked for was outside 3..=MAX_SCENES and
/// the series read a clamped count instead.
fn scene_clamp_caution(asked: Option<usize>, used: usize) -> Option<String> {
    let a = asked?;
    (a != used).then(|| {
        format!(
            "max_scenes {a} is outside 3 to {MAX_SCENES}, so this series read up to {used} scenes."
        )
    })
}
const DEFAULT_SCENES: usize = 24;
/// Field-scenes one `fields` call reads and signs: 500 fields over 24
/// scenes, the largest record before the scene cap rose. A call with more
/// fields reads fewer scenes, and its `selection` says so.
const MAX_FIELD_SCENES: usize = 12_000;
/// A window longer than this is a climatology, which this is not.
const MAX_WINDOW_DAYS: i64 = 4 * 366;
/// Fewer clear pixels than this and a scene's quantiles describe noise.
const MIN_SUPPORT_PX: usize = 30;
/// Scene-level cloud ceiling for candidates. The per-pixel mask is what
/// decides; this only stops reading scenes that are almost all cloud.
const CANDIDATE_MAX_CLOUD: f64 = 80.0;
/// Catalogue items fetched per series, newest first. Where tiles overlap one
/// date returns several items, and a 200-item cap reached back only about 8
/// months at Lake Manasarovar: a 14-month window silently lost its first half,
/// and with it the earlier year a same-season comparison needs (2026-10-23).
/// That is 25 items a month; over the longest window (four years) and with a
/// third Sentinel-2 satellite in orbit since 2025, up to about 1,800. The
/// catalogue pages 250 at a time, so a full read is 8 requests.
const CANDIDATE_LIMIT: usize = 2000;
const SCENE_READ_CONCURRENCY: usize = 6;
/// Same-season baseline half-width, in days of year.
const SEASON_HALF_WIDTH_DAYS: i64 = 30;
/// A scene at least this clear is `quality: clear`; below it, `partial`.
const CLEAR_SCENE_FRACTION: f64 = 0.9;
/// Below this many kept scenes a trend is not reported.
const MIN_TREND_SCENES: usize = 6;

/// How an index combines its bands.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Form {
    /// `(a - b) / (a + b)`.
    NormDiff,
    /// EVI, with a = NIR, b = red and c = blue, on reflectance.
    Evi,
    /// `a / b - 1`, a chlorophyll index.
    RatioMinusOne,
    /// MTCI, `(a - b) / (b - c)` with a = B06, b = B05 and c = B04.
    Mtci,
}

/// Largest red-edge chlorophyll index kept. Dense green canopy reads about 2
/// to 8; a pixel far past that is a cloud edge or shadow the mask missed, and
/// it is dropped rather than let into the distribution.
const CI_MAX: f32 = 20.0;
/// MTCI is kept within this magnitude, for the same reason; green vegetation
/// reads about 1 to 6 (Dash & Curran 2004).
const MTCI_MAX: f32 = 15.0;
/// Smallest B05 - B04, in harmonised DN (0.005 reflectance), for MTCI. Where
/// the red edge does not rise above red (water, bare soil, a mixed edge) the
/// ratio divides by almost nothing and means nothing.
const MTCI_MIN_DEN: f32 = 50.0;

/// One index: its Sentinel-2 bands, how they combine, and its formula.
struct Index {
    key: &'static str,
    a: &'static str,
    b: &'static str,
    c: Option<&'static str>,
    form: Form,
    formula: &'static str,
    reference: &'static str,
}

impl Index {
    /// What the index's values are and the range a kept pixel lies in.
    fn unit(&self) -> &'static str {
        match self.form {
            Form::NormDiff | Form::Evi => "dimensionless, -1..1",
            Form::RatioMinusOne => {
                "dimensionless, above -1 and at most 20; green canopy reads about 2 to 8"
            }
            Form::Mtci => "dimensionless, -15..15; green vegetation reads about 1 to 6",
        }
    }

    /// The index at one pixel, from harmonised DNs (reflectance x 10000).
    /// `None` where a band has no reading: 0 is L2A no-data after
    /// harmonising, and NaN is masked.
    fn at(&self, a: f32, b: f32, c: Option<f32>) -> Option<f32> {
        let read = |v: f32| v.is_finite() && v > 0.0;
        if !(read(a) && read(b)) {
            return None;
        }
        match self.form {
            Form::NormDiff => return Some(((a - b) / (a + b)).clamp(-1.0, 1.0)),
            Form::RatioMinusOne => {
                let v = a / b - 1.0;
                return (v.is_finite() && v <= CI_MAX).then_some(v);
            }
            Form::Mtci => {
                let c = c.filter(|v| read(*v))?;
                let den = b - c;
                if den < MTCI_MIN_DEN {
                    return None;
                }
                let v = (a - b) / den;
                return (v.is_finite() && v.abs() <= MTCI_MAX).then_some(v);
            }
            Form::Evi => {}
        }
        let c = match (self.c, c) {
            (Some(_), Some(c)) if read(c) => c,
            _ => return None,
        };
        // EVI is not scale-free like a normalised difference, so it needs
        // reflectance. Outside -1..1 it is a bright target (cloud edge,
        // snow, specular water) the mask missed, not vegetation, so the
        // pixel is dropped rather than clamped into the distribution.
        let (n, r, bl) = (a / 10_000.0, b / 10_000.0, c / 10_000.0);
        let den = n + 6.0 * r - 7.5 * bl + 1.0;
        let v = 2.5 * (n - r) / den;
        (den.abs() > 1e-6 && v.is_finite() && (-1.0..=1.0).contains(&v)).then_some(v)
    }
}

const INDICES: [Index; 10] = [
    Index {
        key: "ndvi",
        a: "s2.B08",
        b: "s2.B04",
        c: None,
        form: Form::NormDiff,
        formula: "(B08 - B04) / (B08 + B04)",
        reference: "Rouse et al. 1974; Tucker 1979",
    },
    Index {
        key: "ndwi",
        a: "s2.B03",
        b: "s2.B08",
        c: None,
        form: Form::NormDiff,
        formula: "(B03 - B08) / (B03 + B08)",
        reference: "McFeeters 1996",
    },
    // Canopy and surface water content. B8A, not B08, because B11 is 20 m:
    // both bands then sit on one pixel grid and the median is per pixel.
    // LSWI is this formula under another name (Xiao et al. 2002), and the
    // request accepts that name.
    Index {
        key: "ndmi",
        a: "s2.B8A",
        b: "s2.B11",
        c: None,
        form: Form::NormDiff,
        formula: "(B8A - B11) / (B8A + B11)",
        reference: "Gao 1996; Wilson & Sader 2002; as LSWI, Xiao et al. 2002",
    },
    // Less saturated than NDVI over dense canopy, and the blue band damps
    // the aerosol term. All three bands are 10 m.
    Index {
        key: "evi",
        a: "s2.B08",
        b: "s2.B04",
        c: Some("s2.B02"),
        form: Form::Evi,
        formula: "2.5 * (B08 - B04) / (B08 + 6 * B04 - 7.5 * B02 + 1), on reflectance (DN / 10000)",
        reference: "Huete et al. 2002",
    },
    // Burned ground loses near-infrared and gains shortwave infrared, so NBR
    // falls sharply after a fire, and the drop between two passes (dNBR) is
    // the usual burn-severity measure. B8A, not B08, so both bands are 20 m.
    Index {
        key: "nbr",
        a: "s2.B8A",
        b: "s2.B12",
        c: None,
        form: Form::NormDiff,
        formula: "(B8A - B12) / (B8A + B12)",
        reference: "Key & Benson 2006",
    },
    // Crop residue left on a field reads higher than bare tilled soil: the
    // index that tells a burned or ploughed stubble field from one left
    // standing. Both bands are 20 m.
    Index {
        key: "ndti",
        a: "s2.B11",
        b: "s2.B12",
        c: None,
        form: Form::NormDiff,
        formula: "(B11 - B12) / (B11 + B12)",
        reference: "Van Deventer et al. 1997",
    },
    // Snow and water are bright in green and dark in shortwave infrared, which
    // separates them from cloud, rock and vegetation; as MNDWI the same ratio
    // keeps open water positive where sun glint drives NDWI towards zero.
    // B03 is 10 m and B11 20 m: B03 is averaged 2x2 onto B11's pixels.
    Index {
        key: "ndsi",
        a: "s2.B03",
        b: "s2.B11",
        c: None,
        form: Form::NormDiff,
        formula: "(B03 - B11) / (B03 + B11), B03 averaged 2x2 onto B11's 20 m pixels",
        reference: "Hall et al. 1995 (NDSI); as MNDWI, Xu 2006",
    },
    // The red-edge indices follow canopy chlorophyll and nitrogen, and keep
    // rising over dense canopy where NDVI flattens. Their bands are 20 m.
    Index {
        key: "ndre",
        a: "s2.B8A",
        b: "s2.B05",
        c: None,
        form: Form::NormDiff,
        formula: "(B8A - B05) / (B8A + B05)",
        reference: "Barnes et al. 2000",
    },
    Index {
        key: "cire",
        a: "s2.B07",
        b: "s2.B05",
        c: None,
        form: Form::RatioMinusOne,
        formula: "B07 / B05 - 1; a pixel above 20 is dropped",
        reference: "Gitelson et al. 2003; on Sentinel-2, Clevers & Gitelson 2013",
    },
    Index {
        key: "mtci",
        a: "s2.B06",
        b: "s2.B05",
        c: Some("s2.B04"),
        form: Form::Mtci,
        formula: "(B06 - B05) / (B05 - B04), B04 averaged 2x2 onto the 20 m pixels; a pixel where B05 - B04 \
                  is under 50 DN (0.005 reflectance), or the index is beyond +-15, is dropped",
        reference: "Dash & Curran 2004",
    },
];

/// A two-band Sentinel-2 index as this engine computes it: its bands, its
/// formula and its reference. Other routes state the method from here, so
/// what they say is what the engine ran.
pub(crate) fn s2_index_spec(
    key: &str,
) -> Option<(&'static str, &'static str, &'static str, &'static str)> {
    INDICES
        .iter()
        .find(|i| i.key == key && i.form == Form::NormDiff)
        .map(|i| (i.a, i.b, i.formula, i.reference))
}

/// Other names a caller may use for an index.
fn index_alias(key: &str) -> &str {
    match key {
        "lswi" | "ndwi_gao" => "ndmi",
        "mndwi" => "ndsi",
        "ci_re" | "ci_rededge" => "cire",
        k => k,
    }
}

const LANDSAT_FN_KEY: &str = "landsat_index_series@1";
const LANDSAT_COLLECTION: &str = "landsat-c2-l2";
const LANDSAT_QA_ASSET: &str = "qa_pixel";

/// Planetary Computer's asset key for each Landsat 8-9 OLI surface
/// reflectance band the indices read, and the band's USGS name.
const LANDSAT_BANDS: [(&str, &str); 6] = [
    ("blue", "SR_B2"),
    ("green", "SR_B3"),
    ("red", "SR_B4"),
    ("nir08", "SR_B5"),
    ("swir16", "SR_B6"),
    ("swir22", "SR_B7"),
];

/// The Sentinel-2 indices on the corresponding OLI bands, by Planetary
/// Computer asset key. OLI has one near-infrared band (B5), so it stands in
/// for both B08 and B8A. Every band is 30 m.
const LANDSAT_INDICES: [Index; 7] = [
    Index {
        key: "ndvi",
        a: "nir08",
        b: "red",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B5 - SR_B4) / (SR_B5 + SR_B4), on surface reflectance",
        reference: "Rouse et al. 1974; Tucker 1979",
    },
    Index {
        key: "ndwi",
        a: "green",
        b: "nir08",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B3 - SR_B5) / (SR_B3 + SR_B5), on surface reflectance",
        reference: "McFeeters 1996",
    },
    Index {
        key: "ndmi",
        a: "nir08",
        b: "swir16",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B5 - SR_B6) / (SR_B5 + SR_B6), on surface reflectance",
        reference: "Gao 1996; Wilson & Sader 2002; as LSWI, Xiao et al. 2002",
    },
    Index {
        key: "evi",
        a: "nir08",
        b: "red",
        c: Some("blue"),
        form: Form::Evi,
        formula:
            "2.5 * (SR_B5 - SR_B4) / (SR_B5 + 6 * SR_B4 - 7.5 * SR_B2 + 1), on surface reflectance",
        reference: "Huete et al. 2002",
    },
    Index {
        key: "nbr",
        a: "nir08",
        b: "swir22",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B5 - SR_B7) / (SR_B5 + SR_B7), on surface reflectance",
        reference: "Key & Benson 2006",
    },
    Index {
        key: "ndti",
        a: "swir16",
        b: "swir22",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B6 - SR_B7) / (SR_B6 + SR_B7), on surface reflectance",
        reference: "Van Deventer et al. 1997",
    },
    Index {
        key: "ndsi",
        a: "green",
        b: "swir16",
        c: None,
        form: Form::NormDiff,
        formula: "(SR_B3 - SR_B6) / (SR_B3 + SR_B6), on surface reflectance",
        reference: "Hall et al. 1995 (NDSI); as MNDWI, Xu 2006",
    },
];

/// Where a series reads from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Sensor {
    Sentinel2,
    Landsat,
    Sentinel1,
}

impl Sensor {
    fn key(self) -> &'static str {
        match self {
            Sensor::Sentinel2 => "sentinel-2",
            Sensor::Landsat => "landsat",
            Sensor::Sentinel1 => "sentinel-1",
        }
    }

    /// The derivation key a series from this source is signed under, so a
    /// Landsat series never passes as a Sentinel-2 one.
    fn fn_key(self) -> &'static str {
        match self {
            Sensor::Sentinel2 => FN_KEY,
            Sensor::Landsat => LANDSAT_FN_KEY,
            Sensor::Sentinel1 => RADAR_FN_KEY,
        }
    }
}

/// The source a request reads. Without `sensor` the index decides, as it
/// always has: a radar index reads Sentinel-1, every other Sentinel-2. An
/// empty string is no `sensor`: some hosts send one for an unset argument.
fn pick_sensor(asked: Option<&str>, index_key: &str) -> Result<Sensor, ApiError> {
    let radar = RADAR_INDICES.contains(&index_key);
    let asked = asked
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty());
    let Some(asked) = asked else {
        return Ok(if radar {
            Sensor::Sentinel1
        } else {
            Sensor::Sentinel2
        });
    };
    let sensor = match asked.as_str() {
        "sentinel-2" | "sentinel2" | "s2" | "sentinel-2-l2a" => Sensor::Sentinel2,
        "landsat" | "landsat-c2-l2" | "landsat-8-9" => Sensor::Landsat,
        "sentinel-1" | "sentinel1" | "s1" | "sentinel-1-rtc" => Sensor::Sentinel1,
        other => {
            return Err(bad_request(format!(
                "sensor `{other}` is not served; give sentinel-2 (the default), landsat (Landsat 8 and 9 Collection 2 Level-2, 30 m, from 2013) or sentinel-1 (the radar indices {})",
                RADAR_INDICES.join(", ")
            )))
        }
    };
    match (sensor, radar) {
        (Sensor::Sentinel1, false) => Err(bad_request(format!(
            "index `{index_key}` is optical; Sentinel-1 serves {}",
            RADAR_INDICES.join(", ")
        ))),
        (Sensor::Sentinel2 | Sensor::Landsat, true) => Err(bad_request(format!(
            "index `{index_key}` is Sentinel-1 radar backscatter; send sensor sentinel-1, or leave sensor out"
        ))),
        _ => Ok(sensor),
    }
}

/// An optical series' cache key: every argument that changes the answer,
/// and the source, so a Landsat series and a Sentinel-2 one over the same
/// area and window are two entries.
fn optical_cache_key(sensor: Sensor, mut parts: JsonValue) -> String {
    if let Some(o) = parts.as_object_mut() {
        o.insert("sensor".into(), json!(sensor.key()));
    }
    serde_json::to_string(&parts).unwrap_or_default()
}

/// The QA_PIXEL bits of Landsat 8-9 Collection 2 a caller may reject, as
/// the product defines them. Bit 6 is "clear" and bits 8-15 are two-bit
/// confidence levels, so neither is a thing to reject on its own.
const LANDSAT_QA_BITS: [(u8, &str); 7] = [
    (0, "fill"),
    (1, "dilated cloud"),
    (2, "cirrus, high confidence"),
    (3, "cloud, high confidence"),
    (4, "cloud shadow, high confidence"),
    (5, "snow or ice, high confidence"),
    (7, "water"),
];

/// Fill, dilated cloud, cirrus, cloud and cloud shadow. Snow (bit 5) is
/// kept, as SCL 11 is on Sentinel-2: it is surface, not occlusion.
const LANDSAT_QA_REJECT: [u8; 5] = [0, 1, 2, 3, 4];

/// The QA_PIXEL bits a Landsat series rejects, ascending, and their mask.
/// Fill is always among them.
fn landsat_reject_bits(asked: Option<&[u8]>) -> Result<(Vec<u8>, u16), ApiError> {
    let mut bits: Vec<u8> = asked.unwrap_or(&LANDSAT_QA_REJECT).to_vec();
    if let Some(bad) = bits
        .iter()
        .find(|b| !LANDSAT_QA_BITS.iter().any(|(k, _)| k == *b))
    {
        return Err(bad_request(format!(
            "qa_reject_bits: bit {bad} is not one this path rejects on; the QA_PIXEL bits are {}",
            LANDSAT_QA_BITS
                .iter()
                .map(|(k, what)| format!("{k} ({what})"))
                .collect::<Vec<_>>()
                .join(", ")
        )));
    }
    bits.push(0);
    bits.sort_unstable();
    bits.dedup();
    let mask = bits.iter().fold(0u16, |m, b| m | (1u16 << *b));
    Ok((bits, mask))
}

/// Collection 2 Level-2 surface reflectance is `DN * 0.0000275 - 0.2`
/// (USGS, Landsat 8-9 Collection 2 Level-2 Science Product Guide). These
/// stand in only for an item that states no scale or offset of its own.
const LANDSAT_SR_SCALE: f64 = 2.75e-5;
const LANDSAT_SR_OFFSET: f64 = -0.2;

/// One asset's `(scale, offset)` and where they came from.
fn landsat_scaling(item: &emem_fetch::stac::StacItem, asset: &str) -> (f64, f64, &'static str) {
    match item.asset_scale_offset.get(asset) {
        Some(&(s, o)) if s.is_finite() && s > 0.0 && o.is_finite() => (s, o, "raster:bands"),
        _ => (LANDSAT_SR_SCALE, LANDSAT_SR_OFFSET, "collection-2 constant"),
    }
}

/// One Landsat pixel as surface reflectance x 10^4, the scale `Index::at`
/// reads, or NaN: fill (DN 0, which is also what `sample_window` returns
/// off the image), a rejected or unreadable QA_PIXEL value, or reflectance
/// outside (0, 1], the range USGS calls valid (DN 7273 to 43636 at the
/// Collection 2 scale).
fn landsat_pixel(dn: f64, qa: f64, scale: f64, offset: f64, reject: u16) -> f32 {
    if !(dn.is_finite() && dn > 0.0 && qa.is_finite()) {
        return f32::NAN;
    }
    let q = qa.round();
    if !(0.0..=f64::from(u16::MAX)).contains(&q) || ((q as u16) & reject) != 0 {
        return f32::NAN;
    }
    let r = dn * scale + offset;
    if r > 0.0 && r <= 1.0 {
        (r * 1e4) as f32
    } else {
        f32::NAN
    }
}

/// Landsat 8 or 9, from the item's `platform`, or from its product id
/// when the catalogue gives no platform.
fn landsat_platform(it: &emem_fetch::stac::StacItem) -> Option<u8> {
    match it.platform.as_deref() {
        Some("landsat-8") => Some(8),
        Some("landsat-9") => Some(9),
        Some(_) => None,
        None => match it.id.get(2..4) {
            Some("08") if it.id.starts_with('L') => Some(8),
            Some("09") if it.id.starts_with('L') => Some(9),
            _ => None,
        },
    }
}

/// Candidates a Landsat series may read, and how many of each kind were
/// left out. Landsat 8 and 9 Tier 1 only: Landsat 7's scan-line corrector
/// failed in 2003 and every later scene is striped, and Tier 2 misses the
/// criteria USGS sets Tier 1 by for time-series use. The tier is the
/// product id's suffix.
fn landsat_keep(
    items: Vec<emem_fetch::stac::StacItem>,
) -> (Vec<emem_fetch::stac::StacItem>, JsonValue) {
    let (mut l7, mut tier2, mut other) = (0usize, 0usize, 0usize);
    let mut kept = Vec::with_capacity(items.len());
    for it in items {
        if landsat_platform(&it).is_none() {
            if it.platform.as_deref() == Some("landsat-7") || it.id.starts_with("LE07") {
                l7 += 1;
            } else {
                other += 1;
            }
        } else if !it.id.ends_with("_T1") {
            tier2 += 1;
        } else {
            kept.push(it);
        }
    }
    (
        kept,
        json!({"landsat_7": l7, "tier_2": tier2, "other_platforms": other}),
    )
}

/// The north-west corner of the `w` x `h` window [`emem_fetch::cog::sample_window`]
/// reads centred on a point. `pixel_to_world` names a pixel's centre on a
/// PixelIsPoint raster, and Landsat Collection 2 is one, so there the
/// corner is half a pixel up and left of it.
fn window_corner(
    prof: &emem_fetch::cog::CogProfile,
    cx: f64,
    cy: f64,
    w: u32,
    h: u32,
) -> (f64, f64) {
    let (c, r) = prof.world_to_pixel(cx, cy);
    let (x, y) = prof.pixel_to_world(c - (w as i64) / 2, r - (h as i64) / 2);
    if prof.pixel_is_point {
        (
            x - prof.pixel_scale.0.abs() / 2.0,
            y + prof.pixel_scale.1.abs() / 2.0,
        )
    } else {
        (x, y)
    }
}

/// A Sentinel-2 band's native pixel size in metres.
fn s2_native_m(band: &str) -> f64 {
    match band {
        "s2.B02" | "s2.B03" | "s2.B04" | "s2.B08" => 10.0,
        "s2.B01" | "s2.B09" => 60.0,
        _ => 20.0,
    }
}

/// The band whose pixels a Sentinel-2 index is computed on: its coarsest, the
/// first of equals.
fn s2_lattice_band(index: &Index) -> &'static str {
    [Some(index.a), Some(index.b), index.c]
        .into_iter()
        .flatten()
        .fold(index.a, |m, b| {
            if s2_native_m(b) > s2_native_m(m) {
                b
            } else {
                m
            }
        })
}

/// The mean of each `f`x`f` block of a fine grid that is `w`x`h` blocks; a
/// block whose pixels the mask all rejected stays NaN.
fn coarsen(raw: &[f32], w: u32, h: u32, f: u32) -> Vec<f32> {
    let (w, h, f) = (w as usize, h as usize, f as usize);
    let fw = w * f;
    let mut out = vec![f32::NAN; w * h];
    for r in 0..h {
        for c in 0..w {
            let (mut sum, mut n) = (0.0f32, 0u32);
            for i in 0..f {
                for v in &raw[(r * f + i) * fw + c * f..(r * f + i) * fw + (c + 1) * f] {
                    if v.is_finite() {
                        sum += v;
                        n += 1;
                    }
                }
            }
            if n > 0 {
                out[r * w + c] = sum / n as f32;
            }
        }
    }
    out
}

/// A band finer than the lattice, read onto it: twice the window at the band's
/// own pixel size, its corner on the lattice corner (`x0`, `y0`), masked, then
/// averaged block by block. Sentinel-2's 20 m grid lines are every other 10 m
/// line of the same tile, so the blocks are the lattice pixels exactly; and the
/// scene classification is 20 m, so a block's pixels are kept or dropped
/// together.
#[allow(clippy::too_many_arguments)]
async fn read_masked_scene_coarsened(
    cli: &reqwest::Client,
    host: &'static str,
    item: &emem_fetch::stac::StacItem,
    aliases: &[&str],
    (x0, y0): (f64, f64),
    w: u32,
    h: u32,
    lattice_m: f64,
    fine_m: f64,
    reject: &std::collections::BTreeSet<u8>,
) -> Option<(Vec<f32>, JsonValue)> {
    let f = (lattice_m / fine_m).round() as u32;
    if f < 2 || (f as f64 * fine_m - lattice_m).abs() > 0.01 {
        return None;
    }
    let (fw, fh) = (w * f, h * f);
    // The shared reader centres its window on the floored pixel under the
    // centre; half a pixel past the middle puts the window's corner at x0, y0.
    let cx = x0 + (fw / 2) as f64 * fine_m + fine_m / 2.0;
    let cy = y0 - (fh / 2) as f64 * fine_m - fine_m / 2.0;
    let (raw, meta) =
        read_masked_scene(cli, host, item, aliases, cx, cy, fw, fh, fine_m, reject).await?;
    Some((coarsen(&raw, w, h, f), meta))
}

/// One Sentinel-2 band of a scene on the series lattice: read as it is when
/// its pixels are the lattice's, averaged onto it when they are finer.
#[allow(clippy::too_many_arguments)]
async fn read_on_lattice(
    cli: &reqwest::Client,
    host: &'static str,
    item: &emem_fetch::stac::StacItem,
    aliases: &[&str],
    band_m: f64,
    (cx, cy): (f64, f64),
    corner: (f64, f64),
    (w, h): (u32, u32),
    lattice_m: f64,
    reject: &std::collections::BTreeSet<u8>,
) -> Option<(Vec<f32>, JsonValue)> {
    if band_m < lattice_m - 0.01 {
        read_masked_scene_coarsened(
            cli, host, item, aliases, corner, w, h, lattice_m, band_m, reject,
        )
        .await
    } else {
        read_masked_scene(cli, host, item, aliases, cx, cy, w, h, lattice_m, reject).await
    }
}

/// One band's window on the series lattice, and the window's corner.
async fn read_landsat_window(
    cli: &reqwest::Client,
    url: &str,
    cx: f64,
    cy: f64,
    w: u32,
    h: u32,
    native_m: f64,
) -> Option<(Vec<f64>, (f64, f64))> {
    let prof = emem_fetch::cog::open_profile(cli, url).await.ok()?;
    if (prof.pixel_scale.0.abs() - native_m).abs() > 0.01 {
        return None;
    }
    let raw = emem_fetch::cog::sample_window(cli, url, &prof, cx, cy, w, h)
        .await
        .ok()?;
    Some((raw, window_corner(&prof, cx, cy, w, h)))
}

/// One Landsat scene on the series lattice: per band, the grid as
/// [`landsat_pixel`] makes it and what the record pins. QA_PIXEL is read
/// once for every band. `None` when any window cannot be read, or when a
/// band's window does not start where the QA window does, since then the
/// mask would not be per pixel.
#[allow(clippy::too_many_arguments)]
async fn read_landsat_scene(
    cli: &reqwest::Client,
    item: &emem_fetch::stac::StacItem,
    bands: &[&str],
    cx: f64,
    cy: f64,
    w: u32,
    h: u32,
    native_m: f64,
    reject: u16,
) -> Option<Vec<(Vec<f32>, JsonValue)>> {
    let qa_url = item.assets.get(LANDSAT_QA_ASSET)?;
    let mut urls: Vec<&String> = Vec::with_capacity(bands.len());
    for band in bands {
        urls.push(item.assets.get(*band)?);
    }
    let (qa, reads) = futures_util::future::join(
        read_landsat_window(cli, qa_url, cx, cy, w, h, native_m),
        futures_util::future::join_all(
            urls.iter()
                .map(|u| read_landsat_window(cli, u, cx, cy, w, h, native_m)),
        ),
    )
    .await;
    let (qa, qa_corner) = qa?;
    let mut out = Vec::with_capacity(bands.len());
    for ((band, url), read) in bands.iter().zip(&urls).zip(reads) {
        let (raw, corner) = read?;
        if (corner.0 - qa_corner.0).abs() > 1e-6 || (corner.1 - qa_corner.1).abs() > 1e-6 {
            return None;
        }
        let (scale, offset, scale_from) = landsat_scaling(item, band);
        let grid: Vec<f32> = raw
            .iter()
            .zip(&qa)
            .map(|(dn, q)| landsat_pixel(*dn, *q, scale, offset, reject))
            .collect();
        let name = LANDSAT_BANDS
            .iter()
            .find(|(k, _)| k == band)
            .map(|(_, n)| *n);
        out.push((
            grid,
            json!({
                "id": item.id,
                "band": name,
                "asset": crate::s2_url_for_record(url),
                "qa_pixel_asset": crate::s2_url_for_record(qa_url),
                "catalogue": emem_fetch::stac::STAC_MPC_V1,
                "scale": scale,
                "offset": offset,
                "scale_from": scale_from,
                "platform": item.platform,
                "captured_at": item.datetime,
                "cloud_cover": item.cloud_cover,
                "sun_azimuth_deg": item.sun_azimuth,
                "sun_elevation_deg": item.sun_elevation,
                "tslot": scene_tslot(&item.datetime),
            }),
        ));
    }
    Some(out)
}

/// A polygon's identity: blake3 over the canonical CBOR of its type and its
/// rings, each coordinate rounded to 1e-7 degrees (about 1 cm) and held as
/// an integer, so the same outline serialised by two float formatters gets
/// one id and a corner moved by more than a centimetre gets another. Rings
/// keep their order and their start vertex: a rotated ring is a different
/// id, which is said in the response rather than hidden. `aoi_cid` stays the
/// bbox hash the receipt binds; this sits beside it.
pub(crate) fn polygon_cid(geometry: &JsonValue) -> Option<String> {
    let kind = geometry.get("type")?.as_str()?;
    let q = |v: &JsonValue| -> Option<Vec<Vec<[i64; 2]>>> {
        v.as_array()?
            .iter()
            .map(|ring| {
                ring.as_array()?
                    .iter()
                    .map(|p| {
                        let lng = p.get(0)?.as_f64()?;
                        let lat = p.get(1)?.as_f64()?;
                        Some([(lng * 1e7).round() as i64, (lat * 1e7).round() as i64])
                    })
                    .collect()
            })
            .collect()
    };
    let coords = geometry.get("coordinates")?;
    let parts: Vec<Vec<Vec<[i64; 2]>>> = match kind {
        "Polygon" => vec![q(coords)?],
        "MultiPolygon" => coords.as_array()?.iter().map(q).collect::<Option<_>>()?,
        _ => return None,
    };
    let mut buf = Vec::new();
    ciborium::ser::into_writer(&(kind, parts), &mut buf).ok()?;
    Some(
        data_encoding::BASE32_NOPAD
            .encode(blake3::hash(&buf).as_bytes())
            .to_lowercase(),
    )
}

/// Distance from a point to the nearest edge of any ring, in the rings' units.
fn distance_to_edge(x: f64, y: f64, rings: &[Vec<[f64; 2]>]) -> f64 {
    let mut best = f64::INFINITY;
    for ring in rings {
        for w in ring.windows(2) {
            let ([ax, ay], [bx, by]) = (w[0], w[1]);
            let (dx, dy) = (bx - ax, by - ay);
            let len2 = dx * dx + dy * dy;
            let t = if len2 > 0.0 {
                (((x - ax) * dx + (y - ay) * dy) / len2).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let (px, py) = (ax + t * dx - x, ay + t * dy - y);
            best = best.min((px * px + py * py).sqrt());
        }
    }
    best
}

#[derive(Debug, Deserialize)]
pub struct FieldSeriesReq {
    /// WGS-84 bbox. Give this or `geometry`. Read as JSON so a host that
    /// sends the object as a string still lands (see `as_object_value`).
    #[serde(default)]
    pub bbox: Option<JsonValue>,
    /// A GeoJSON Polygon (or a Feature wrapping one), WGS-84. Pixels count
    /// when their centre is inside the outer ring and outside every hole.
    #[serde(default)]
    pub geometry: Option<JsonValue>,
    /// `ndvi` (default), `ndwi`, `ndmi`, `evi`, `nbr` or `ndti`; or radar `vv`, `vh`, `vh_vv`.
    #[serde(default)]
    pub index: Option<String>,
    pub start_date: String,
    pub end_date: String,
    #[serde(default)]
    pub max_scenes: Option<usize>,
    /// Scenes whose clear-sky share of the area is below this are excluded,
    /// with the share stated. Default 0.4. `min_valid_share` is the same.
    #[serde(default, alias = "min_valid_share")]
    pub min_clear_fraction: Option<f64>,
    /// Count a pixel only when its centre is at least this far inside the
    /// area's edge, in metres (0..=60). A field pipeline drops the mixed
    /// pixels on a bund this way. Default 0.
    #[serde(default)]
    pub inner_buffer_m: Option<f64>,
    /// The fewest pixels the area may hold, 4..=30. Default 30: below it a
    /// distribution of one scene is a handful of values, and the answer says
    /// how many it rests on either way.
    #[serde(default)]
    pub min_support_px: Option<usize>,
    /// Radar indices only: the Sentinel-1 relative orbit to read. Default:
    /// the orbit with the most scenes over the area in the window.
    #[serde(default)]
    pub orbit: Option<u64>,
    /// `sentinel-2` (the default for an optical index), `landsat` (Landsat
    /// 8 and 9 Collection 2 Level-2, 30 m, from 2013) or `sentinel-1` (what
    /// a radar index reads anyway).
    #[serde(default)]
    pub sensor: Option<String>,
    /// Landsat only: the QA_PIXEL bits rejected per pixel, in place of
    /// `mask_policy`. Default [0, 1, 2, 3, 4]; fill (0) is always rejected.
    #[serde(default)]
    pub qa_reject_bits: Option<Vec<u8>>,
    /// Map blocks per side, 2..=8. Default 6.
    #[serde(default)]
    pub blocks: Option<u32>,
    /// `fields` only: when `true`, each field's summary carries `memory`, its
    /// seasonal normal over the window ([`seasonal_memory`]). Ask for two years
    /// or more: a shorter window fits one harmonic and no drift.
    #[serde(default)]
    pub memory: Option<bool>,
    /// `fields` only, optical only: when `true`, the answer and the signed
    /// record add `pooled`, one row per pass over the union of the fields'
    /// pixels ([`Pooled`]). Each pixel counts once, so a larger field weighs
    /// more and a pixel inside two fields is not counted twice.
    #[serde(default)]
    pub pool: Option<bool>,
    /// SCL classes rejected per pixel; defaults to the composite's policy.
    #[serde(default)]
    pub mask_policy: Option<Vec<u8>>,
    /// Several areas in one call, in place of `geometry`/`bbox`: a list of
    /// `{id, geometry | bbox}`, at most [`MAX_AREAS`]. Each is its own
    /// signed series; the answer adds `chart_rows`, one row per area and
    /// scene, so one chart can draw them all.
    #[serde(default)]
    pub areas: Option<JsonValue>,
    /// Many fields in one window, in place of `geometry`/`bbox`: a list of
    /// `{id, geometry}`, at most [`MAX_FIELDS`]. Each scene is read once over
    /// the fields' joint box and every field is summarised from that one
    /// read, so the cost is the window's, not the field count's.
    #[serde(default)]
    pub fields: Option<JsonValue>,
    /// Run the registered canopy-loss rule ([`crate::canopy_loss::KEY`]) on each
    /// field's series over this window. Sentinel-2 NBR with `fields` only; the
    /// series must start at least a year and ten days before `from`, so every
    /// date can be compared with the same weeks a year earlier.
    #[serde(default)]
    pub canopy_loss: Option<CanopyLossWindow>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CanopyLossWindow {
    pub from: String,
    pub to: String,
}

/// One area of a multi-area request.
#[derive(Debug, Deserialize)]
struct FieldSeriesArea {
    #[serde(default)]
    id: Option<String>,
    #[serde(default)]
    bbox: Option<JsonValue>,
    #[serde(default)]
    geometry: Option<JsonValue>,
}

/// A dashboard compares a handful of fields, not a region's worth: each
/// area is a full scene read, so the cap keeps one call inside a host's
/// tool timeout.
pub const MAX_AREAS: usize = 6;

/// Fields read from one window. The window cap (512 px a side) bounds the
/// read; this bounds the signed record, about 1 KB a field over 16 scenes.
pub const MAX_FIELDS: usize = 500;

/// One field of a `fields` request.
struct Zone {
    id: String,
    rings: Vec<Vec<[f64; 2]>>,
    polygon_cid: Option<String>,
}

fn parse_fields(raw: &JsonValue) -> Result<Vec<Zone>, ApiError> {
    let list = as_object_value(raw, "fields")?;
    let list = list
        .as_array()
        .ok_or_else(|| bad_request("`fields` is a list of {id, geometry}".into()))?;
    if list.is_empty() || list.len() > MAX_FIELDS {
        return Err(bad_request(format!(
            "`fields` takes 1 to {MAX_FIELDS} fields; this call gave {}",
            list.len()
        )));
    }
    let mut zones: Vec<Zone> = Vec::with_capacity(list.len());
    for (i, f) in list.iter().enumerate() {
        let id = match f.get("id") {
            Some(JsonValue::String(t)) => t.clone(),
            Some(JsonValue::Number(n)) => n.to_string(),
            _ => format!("field-{}", i + 1),
        };
        if zones.iter().any(|z| z.id == id) {
            return Err(bad_request(format!("field id `{id}` is given twice")));
        }
        let g = f
            .get("geometry")
            .ok_or_else(|| bad_request(format!("field `{id}` has no geometry")))?;
        let aoi = aoi_from_geometry(&as_object_value(g, "geometry")?)
            .map_err(|e| bad_request(format!("field `{id}`: {}", e.1.message)))?;
        let polygon_cid = polygon_cid(&json!({"type": "Polygon", "coordinates": aoi.rings}));
        zones.push(Zone {
            id,
            rings: aoi.rings,
            polygon_cid,
        });
    }
    Ok(zones)
}

/// The box that holds every field.
fn zones_bbox(zones: &[Zone]) -> Result<BBox, ApiError> {
    let (mut min_lng, mut min_lat, mut max_lng, mut max_lat) =
        (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
    for [lng, lat] in zones.iter().filter_map(|z| z.rings.first()).flatten() {
        min_lng = min_lng.min(*lng);
        max_lng = max_lng.max(*lng);
        min_lat = min_lat.min(*lat);
        max_lat = max_lat.max(*lat);
    }
    let bbox = BBox {
        min_lat,
        min_lng,
        max_lat,
        max_lng,
    };
    check_bbox(&bbox)?;
    Ok(bbox)
}

/// The read window: the point every read is centred on, the window's size in
/// pixels and its north-west corner on the raster's own grid.
#[derive(Debug, Clone, Copy, PartialEq)]
struct ReadWindow {
    cx: f64,
    cy: f64,
    w: u32,
    h: u32,
    x0: f64,
    y0: f64,
}

/// The window read for an area. `corner(cx, cy, w, h)` is the north-west
/// corner the reader uses for a `w` x `h` window centred on (cx, cy).
///
/// It is the window this responder has always read, sized from the
/// projections of the box's (min_lat, min_lng) and (max_lat, max_lng) corners
/// and centred on the box's middle, whenever that window holds every pixel
/// centre the area holds ([`holds_every_pixel`]): those answers, grids and
/// receipts do not change. Away from a zone's central meridian a lat/lng box
/// projects to a turned quadrilateral, and its other two corners, with the
/// fields near them, fall outside that window, which then read those fields in
/// part or not at all. Then the window is the one [`covering_window`] builds
/// around the area's whole UTM extent ([`utm_extent`]), centred on it.
fn read_window(
    b: &BBox,
    rings: &[Vec<[f64; 2]>],
    zones: &[Zone],
    epsg: u32,
    step: f64,
    corner: impl Fn(f64, f64, u32, u32) -> (f64, f64),
) -> Result<ReadWindow, ApiError> {
    let utm = |lat: f64, lng: f64| {
        emem_fetch::proj::latlng_to_utm_with_epsg(lat, lng, epsg)
            .ok_or_else(|| upstream_error(format!("epsg {epsg} is not a UTM code")))
    };
    let c = utm((b.min_lat + b.max_lat) / 2.0, (b.min_lng + b.max_lng) / 2.0)?;
    let lo = utm(b.min_lat, b.min_lng)?;
    let hi = utm(b.max_lat, b.max_lng)?;
    let w = (((hi.easting - lo.easting).abs() / step).ceil() as u32).max(1);
    let h = (((hi.northing - lo.northing).abs() / step).ceil() as u32).max(1);
    let (x0, y0) = corner(c.easting, c.northing, w, h);
    let old = ReadWindow {
        cx: c.easting,
        cy: c.northing,
        w,
        h,
        x0,
        y0,
    };
    let ext = utm_extent(b, rings, zones, epsg)
        .ok_or_else(|| upstream_error(format!("epsg {epsg} is not a UTM code")))?;
    if holds(x0, y0, w, h, step, ext) {
        return Ok(old);
    }
    let (cx, cy) = ((ext.0 + ext.1) / 2.0, (ext.2 + ext.3) / 2.0);
    let (nw, nh, nx0, ny0) = covering_window(ext, step, |w, h| corner(cx, cy, w, h))?;
    // The old window misses part of the extent. It is kept when that part
    // holds no pixel centre of the area, so no answer changes for nothing.
    let project = |ring: &Vec<[f64; 2]>| -> Vec<[f64; 2]> {
        ring.iter()
            .filter_map(|[lng, lat]| {
                emem_fetch::proj::latlng_to_utm_with_epsg(*lat, *lng, epsg)
                    .map(|u| [u.easting, u.northing])
            })
            .collect()
    };
    let polygons: Vec<Vec<Vec<[f64; 2]>>> = if !zones.is_empty() {
        zones
            .iter()
            .map(|z| z.rings.iter().map(project).collect())
            .collect()
    } else if !rings.is_empty() {
        vec![rings.iter().map(project).collect()]
    } else {
        Vec::new()
    };
    let boxed = (
        lo.easting.min(hi.easting),
        lo.easting.max(hi.easting),
        lo.northing.min(hi.northing),
        lo.northing.max(hi.northing),
    );
    if holds_every_pixel(&old, step, (nx0, ny0), &polygons, boxed) {
        return Ok(old);
    }
    Ok(ReadWindow {
        cx,
        cy,
        w: nw,
        h: nh,
        x0: nx0,
        y0: ny0,
    })
}

/// Whether `win` holds every pixel centre the area holds, on the raster grid
/// through the corner `grid` with pixel `step`. The area is each field's
/// polygon (`polygons`, in UTM, outer ring first) or, with none, the box
/// `boxed` (min x, max x, min y, max y): the same inside tests the series runs.
fn holds_every_pixel(
    win: &ReadWindow,
    step: f64,
    grid: (f64, f64),
    polygons: &[Vec<Vec<[f64; 2]>>],
    boxed: (f64, f64, f64, f64),
) -> bool {
    let (gx, gy) = grid;
    // A window's pixel centres run from half a pixel inside its edges; a
    // quarter-pixel margin absorbs rounding between grids that share a phase.
    let in_win = |x: f64, y: f64| {
        x >= win.x0 + 0.25 * step
            && x <= win.x0 + (win.w as f64 - 0.25) * step
            && y <= win.y0 - 0.25 * step
            && y >= win.y0 - (win.h as f64 - 0.25) * step
    };
    if polygons.is_empty() {
        let (bx0, bx1, by0, by1) = boxed;
        let (i0, i1) = (
            ((bx0 - gx) / step - 0.5).ceil(),
            ((bx1 - gx) / step - 0.5).floor(),
        );
        let (j0, j1) = (
            ((gy - by1) / step - 0.5).ceil(),
            ((gy - by0) / step - 0.5).floor(),
        );
        if i0 > i1 || j0 > j1 {
            return true;
        }
        let (xa, xb) = (gx + (i0 + 0.5) * step, gx + (i1 + 0.5) * step);
        let (ya, yb) = (gy - (j0 + 0.5) * step, gy - (j1 + 0.5) * step);
        return in_win(xa, ya) && in_win(xb, yb);
    }
    for rings in polygons {
        let Some(outer) = rings.first() else {
            continue;
        };
        let (zx0, zx1, zy0, zy1) = outer.iter().fold(
            (f64::MAX, f64::MIN, f64::MAX, f64::MIN),
            |(a, b, c, d), [x, y]| (a.min(*x), b.max(*x), c.min(*y), d.max(*y)),
        );
        if outer.is_empty() {
            continue;
        }
        let (i0, i1) = (
            ((zx0 - gx) / step).floor() as i64,
            ((zx1 - gx) / step).ceil() as i64,
        );
        let (j0, j1) = (
            ((gy - zy1) / step).floor() as i64,
            ((gy - zy0) / step).ceil() as i64,
        );
        for j in j0..=j1 {
            for i in i0..=i1 {
                let (x, y) = (gx + (i as f64 + 0.5) * step, gy - (j as f64 + 0.5) * step);
                if in_polygon(x, y, rings) && !in_win(x, y) {
                    return false;
                }
            }
        }
    }
    true
}

/// Whether the `w` x `h` window at (x0, y0) holds the UTM extent `ext`
/// (min x, max x, min y, max y).
fn holds(x0: f64, y0: f64, w: u32, h: u32, step: f64, ext: (f64, f64, f64, f64)) -> bool {
    x0 <= ext.0 && x0 + w as f64 * step >= ext.1 && y0 >= ext.3 && y0 - h as f64 * step <= ext.2
}

/// The UTM extent a read window must hold, as (min x, max x, min y, max y):
/// all four corners of the WGS-84 box, every vertex of the area's polygon and
/// every vertex of each field. `None` when `epsg` is not a UTM code.
fn utm_extent(
    b: &BBox,
    rings: &[Vec<[f64; 2]>],
    zones: &[Zone],
    epsg: u32,
) -> Option<(f64, f64, f64, f64)> {
    let corners = [
        [b.min_lng, b.min_lat],
        [b.max_lng, b.min_lat],
        [b.max_lng, b.max_lat],
        [b.min_lng, b.max_lat],
    ];
    let mut e = (f64::MAX, f64::MIN, f64::MAX, f64::MIN);
    for [lng, lat] in corners
        .iter()
        .chain(rings.iter().flatten())
        .chain(zones.iter().flat_map(|z| z.rings.iter().flatten()))
    {
        let u = emem_fetch::proj::latlng_to_utm_with_epsg(*lat, *lng, epsg)?;
        e = (
            e.0.min(u.easting),
            e.1.max(u.easting),
            e.2.min(u.northing),
            e.3.max(u.northing),
        );
    }
    Some(e)
}

/// The smallest window, in pixels, that holds the UTM extent `ext` once the
/// reader has snapped it to the raster, and its north-west corner.
/// `corner(w, h)` is the corner of a `w` x `h` window centred on the extent's
/// middle. A side of `2 ceil(span / 2 step) + 2` pixels holds the span at any
/// pixel phase of the centre; should the snap still leave an edge out, the
/// window grows by two pixels a side, at most twice, and then the call is
/// refused rather than read part of the area.
fn covering_window(
    ext: (f64, f64, f64, f64),
    step: f64,
    corner: impl Fn(u32, u32) -> (f64, f64),
) -> Result<(u32, u32, f64, f64), ApiError> {
    let side = |span: f64| 2 * ((span / (2.0 * step)).ceil().max(0.0) as u32) + 2;
    let (mut w, mut h) = (side(ext.1 - ext.0), side(ext.3 - ext.2));
    for _ in 0..3 {
        let (x0, y0) = corner(w, h);
        if holds(x0, y0, w, h, step, ext) {
            return Ok((w, h, x0, y0));
        }
        w += 2;
        h += 2;
    }
    Err(upstream_error(format!(
        "no read window up to {w}x{h} px holds the area's UTM extent; nothing was read"
    )))
}

/// The refusal for an area with too few pixel centres. It names only what
/// the caller can change: a smaller inner buffer when one was asked, and a
/// lower `min_support_px` only above its floor of 4.
fn too_few_pixels(n_inside: usize, native_m: f64, buffer_m: f64, min_support: usize) -> ApiError {
    let after = if buffer_m > 0.0 {
        format!(" after a {buffer_m} m inner buffer")
    } else {
        String::new()
    };
    let buffer = if buffer_m > 0.0 {
        ", a smaller inner_buffer_m"
    } else {
        ""
    };
    let lower = if min_support > 4 {
        ", or a lower min_support_px (4 or more)"
    } else {
        ""
    };
    bad_request(format!(
        "the area holds {n_inside} pixel centres at {native_m} m{after}; this call needs at least {min_support}. Give a larger area{buffer}{lower}."
    ))
}

/// A read window's pixel grid in the scene CRS: north-west corner, step, size.
struct Lattice {
    epsg: u32,
    x0: f64,
    y0: f64,
    step: f64,
    w: u32,
    h: u32,
}

/// Each field's pixels on the window's lattice, scanned over its own box
/// only. A field under the support floor is reported in the second list and
/// gets no pixels, so it is never read.
fn zone_pixels(
    zones: &[Zone],
    g: &Lattice,
    buffer_m: f64,
    min_support: usize,
) -> (Vec<Vec<usize>>, Vec<JsonValue>) {
    let mut zone_px: Vec<Vec<usize>> = Vec::with_capacity(zones.len());
    let mut skipped: Vec<JsonValue> = Vec::new();
    for z in zones {
        let zr: Vec<Vec<[f64; 2]>> = z
            .rings
            .iter()
            .map(|ring| {
                ring.iter()
                    .filter_map(|[lng, lat]| {
                        emem_fetch::proj::latlng_to_utm_with_epsg(*lat, *lng, g.epsg)
                            .map(|u| [u.easting, u.northing])
                    })
                    .collect()
            })
            .collect();
        let outer = zr.first().map(Vec::as_slice).unwrap_or(&[]);
        let (zx0, zx1, zy0, zy1) = outer.iter().fold(
            (f64::MAX, f64::MIN, f64::MAX, f64::MIN),
            |(a, b, c, d), [x, y]| (a.min(*x), b.max(*x), c.min(*y), d.max(*y)),
        );
        // The field's box on the lattice, not clamped to the window: a pixel
        // centre of the field that falls outside the window means the field
        // would be read in part and its median biased, so it is skipped with
        // that reason instead. The window holds every pixel of every field
        // ([`read_window`]), so this is a guard.
        let col = |x: f64| ((x - g.x0) / g.step).floor() as i64;
        let row = |y: f64| ((g.y0 - y) / g.step).floor() as i64;
        let mut px: Vec<usize> = Vec::new();
        let mut past_window = false;
        if !outer.is_empty() {
            'scan: for r in row(zy1)..=row(zy0) {
                for c in col(zx0)..=col(zx1) {
                    let x = g.x0 + (c as f64 + 0.5) * g.step;
                    let y = g.y0 - (r as f64 + 0.5) * g.step;
                    if in_polygon(x, y, &zr)
                        && (buffer_m <= 0.0 || distance_to_edge(x, y, &zr) >= buffer_m)
                    {
                        if c < 0 || r < 0 || c >= g.w as i64 || r >= g.h as i64 {
                            past_window = true;
                            break 'scan;
                        }
                        px.push((r as usize) * (g.w as usize) + c as usize);
                    }
                }
            }
        }
        if past_window {
            skipped.push(json!({"id": z.id, "n_px": 0,
                "reason": "the field reaches past the read window, so none of it was read"}));
            zone_px.push(Vec::new());
            continue;
        }
        if px.len() < min_support {
            skipped.push(json!({"id": z.id, "n_px": px.len(),
                "reason": format!("{} pixel centres, under the {min_support}-pixel support floor", px.len())}));
            px.clear();
        }
        zone_px.push(px);
    }
    (zone_px, skipped)
}

/// Scenes and span a field needs before it has a seasonal memory: under 8
/// scenes or half a year, one harmonic is fitted to noise.
const MEMORY_MIN_SCENES: usize = 8;
const MEMORY_MIN_SPAN_DAYS: i64 = 180;

/// The field's seasonal memory over the window: the medians fitted by least
/// squares to a mean, annual harmonics (two when the record spans two years and
/// 20 scenes, else one) and, over two years or more, a linear drift. Beside the
/// fit, the residuals' robust scale (1.4826 MAD) and the spread of the calendar
/// years' mean residuals, which is how far a whole year departs from the normal.
/// Every number is named, in the index's units, and recomputable from the rows,
/// so the block is the field's own embedding: two places or two windows compare
/// coefficient by coefficient. None when the record is too short to fit.
fn seasonal_memory(days: &[i64], vals: &[f64]) -> Option<JsonValue> {
    let pts: Vec<(i64, f64)> = days
        .iter()
        .zip(vals)
        .filter(|(_, v)| v.is_finite())
        .map(|(d, v)| (*d, *v))
        .collect();
    let n = pts.len();
    let first = pts.iter().map(|p| p.0).min()?;
    let last = pts.iter().map(|p| p.0).max()?;
    let span = last - first;
    if n < MEMORY_MIN_SCENES || span < MEMORY_MIN_SPAN_DAYS {
        return None;
    }
    let k = if n >= 20 && span >= 730 { 2 } else { 1 };
    let drift = span >= 730;
    let t0 = pts.iter().map(|p| p.0 as f64).sum::<f64>() / n as f64;
    let row = |d: i64| -> Vec<f64> {
        let a = 2.0 * std::f64::consts::PI * (day_of_year(d).1 as f64 - 1.0) / 365.25;
        let mut x = vec![1.0];
        if drift {
            x.push((d as f64 - t0) / 365.25);
        }
        for h in 1..=k {
            x.push((h as f64 * a).cos());
            x.push((h as f64 * a).sin());
        }
        x
    };
    let p = row(first).len();
    let mut ata = vec![vec![0.0; p]; p];
    let mut atb = vec![0.0; p];
    for (d, v) in &pts {
        let x = row(*d);
        for i in 0..p {
            atb[i] += x[i] * v;
            for j in 0..p {
                ata[i][j] += x[i] * x[j];
            }
        }
    }
    let beta = solve_small(ata, atb)?;
    let fit = |d: i64| row(d).iter().zip(&beta).map(|(x, b)| x * b).sum::<f64>();
    let resid: Vec<(i64, f64)> = pts.iter().map(|(d, v)| (*d, v - fit(*d))).collect();
    let mad = median_abs_deviation(&resid.iter().map(|r| r.1).collect::<Vec<_>>());
    let mut by_year: std::collections::BTreeMap<i32, (f64, usize)> = Default::default();
    for (d, r) in &resid {
        let e = by_year.entry(day_of_year(*d).0).or_default();
        e.0 += r;
        e.1 += 1;
    }
    let year_means: Vec<f64> = by_year
        .values()
        .filter(|(_, c)| *c >= 3)
        .map(|(s, c)| s / *c as f64)
        .collect();
    let year_sd = (year_means.len() >= 2).then(|| {
        let m = year_means.iter().sum::<f64>() / year_means.len() as f64;
        (year_means.iter().map(|y| (y - m).powi(2)).sum::<f64>() / (year_means.len() - 1) as f64)
            .sqrt()
    });
    let off = if drift { 2 } else { 1 };
    let harmonics: Vec<JsonValue> = (0..k)
        .map(|h| {
            let (c, s) = (beta[off + 2 * h], beta[off + 2 * h + 1]);
            let period = 365.25 / (h + 1) as f64;
            let peak = (s.atan2(c) / (2.0 * std::f64::consts::PI) * period).rem_euclid(period) + 1.0;
            json!({"cos": round6(c), "sin": round6(s), "amplitude": round6(c.hypot(s)), "peak_day_of_year": peak.round()})
        })
        .collect();
    Some(json!({
        "n": n,
        "span_days": span,
        "mean": round6(beta[0]),
        "drift_per_year": drift.then(|| round6(beta[1])),
        "harmonics": harmonics,
        "resid_scale": round6(1.4826 * mad),
        "year_sd": year_sd.map(round6),
        "years": year_means.len(),
    }))
}

fn median_of(mut v: Vec<f64>) -> f64 {
    v.sort_by(|a, b| a.total_cmp(b));
    let n = v.len();
    if n % 2 == 1 {
        v[n / 2]
    } else {
        (v[n / 2 - 1] + v[n / 2]) / 2.0
    }
}

/// median(|r - median(r)|). Centred on the residuals' own median, not on the
/// fit: least squares is pulled by one-sided outliers such as cloud dips, so
/// the residuals' median sits off zero, and |r| alone would count that offset
/// as noise.
fn median_abs_deviation(r: &[f64]) -> f64 {
    let m = median_of(r.to_vec());
    median_of(r.iter().map(|x| (x - m).abs()).collect())
}

/// Gaussian elimination with partial pivoting for the few-by-few normal
/// equations of [`seasonal_memory`]; None when they are singular.
fn solve_small(mut a: Vec<Vec<f64>>, mut b: Vec<f64>) -> Option<Vec<f64>> {
    let n = b.len();
    for c in 0..n {
        let piv = (c..n).max_by(|&i, &j| a[i][c].abs().total_cmp(&a[j][c].abs()))?;
        if a[piv][c].abs() < 1e-12 {
            return None;
        }
        a.swap(c, piv);
        b.swap(c, piv);
        let pivot = a[c].clone();
        for r in c + 1..n {
            let f = a[r][c] / pivot[c];
            for (x, p) in a[r][c..].iter_mut().zip(&pivot[c..]) {
                *x -= f * p;
            }
            b[r] -= f * b[c];
        }
    }
    let mut x = vec![0.0; n];
    for r in (0..n).rev() {
        x[r] = (b[r] - (r + 1..n).map(|k| a[r][k] * x[k]).sum::<f64>()) / a[r][r];
    }
    Some(x)
}

/// A request that asked for the memory block is a different answer, so its
/// cache key says so; every other key stays as it was.
fn with_memory(mut key: JsonValue, memory: Option<bool>) -> JsonValue {
    if memory == Some(true) {
        key["memory"] = json!(true);
    }
    key
}

const POOL_NEEDS_FIELDS: &str =
    "pool reads the union of `fields`: send `fields` with it, not `geometry`, `bbox` or `areas`";

/// The pooled row of a `fields` request: per pass, one distribution over the
/// union of the fields' pixels. A pixel inside two fields is one pixel, so it
/// counts once, and a field weighs as many pixels as it holds. This is the
/// statistic of the fields as one area, which a median of field medians is not.
struct Pooled {
    /// The union, sorted: every pixel of every field that was read, once.
    px: Vec<usize>,
    /// Fields that added pixels.
    fields: usize,
    rows: Vec<JsonValue>,
    excluded: Vec<JsonValue>,
    days: Vec<i64>,
    medians: Vec<f64>,
}

impl Pooled {
    fn new(zone_px: &[Vec<usize>]) -> Self {
        let mut px: Vec<usize> = zone_px.iter().flatten().copied().collect();
        px.sort_unstable();
        px.dedup();
        Pooled {
            px,
            fields: zone_px.iter().filter(|p| !p.is_empty()).count(),
            rows: Vec::new(),
            excluded: Vec::new(),
            days: Vec::new(),
            medians: Vec::new(),
        }
    }

    /// One pass, from the index values at the union's pixels (`vals` holds
    /// only the clear ones). The pass is kept on the union's own clear share.
    fn add(
        &mut self,
        date: &str,
        scene: &str,
        day: i64,
        vals: &mut [f32],
        min_share: f64,
        min_support: usize,
    ) {
        if self.px.is_empty() {
            return;
        }
        let st = distribution(vals, self.px.len());
        let share = st.n_clear as f64 / self.px.len() as f64;
        if share < min_share || st.n_clear < min_support {
            self.excluded.push(json!({
                "date": date, "scene": scene,
                "clear_fraction": round6(share), "n_clear": st.n_clear,
                "reason": if st.n_clear < min_support {
                    format!("{} clear pixels in the union, under the {min_support}-pixel support floor", st.n_clear)
                } else {
                    format!("{:.0}% of the union clear, under the {:.0}% floor", share * 100.0, min_share * 100.0)
                },
            }));
            return;
        }
        self.rows.push(json!({
            "date": date,
            "scene": scene,
            "quality": if share >= CLEAR_SCENE_FRACTION { "clear" } else { "partial" },
            "clear_fraction": round6(share),
            "n_clear": st.n_clear,
            "median": round6(st.median),
            "p10": round6(st.p10), "p25": round6(st.p25),
            "p75": round6(st.p75), "p90": round6(st.p90),
            "mean": round6(st.mean), "std": round6(st.std),
        }));
        self.days.push(day);
        self.medians.push(st.median);
    }

    /// The `pooled` block of the record and the answer.
    fn block(
        mut self,
        index_key: &str,
        pass: &str,
        native_m: f64,
        buffer_m: f64,
        min_share: f64,
        min_support: usize,
    ) -> JsonValue {
        // The same check as the area's own rows: a pass both neighbours in
        // time refute is marked, and stays in the rows for the reader.
        for (row, dip) in self
            .rows
            .iter_mut()
            .zip(scene_dips(&self.days, &self.medians))
        {
            if let (Some((expected, residual)), Some(o)) = (dip, row.as_object_mut()) {
                o.insert("quality".into(), json!("suspect"));
                o.insert(
                    "scene_check".into(),
                    json!({"expected": round6(expected), "residual": round6(residual),
                           "reason": "both neighbouring passes refute it: fog, haze or a bad tile the mask passed"}),
                );
            }
        }
        let n = self.px.len();
        let inside = if buffer_m > 0.0 {
            format!(" and at least {buffer_m} m inside its edge")
        } else {
            String::new()
        };
        json!({
            "area": "pooled",
            "estimand": {
                "quantity": format!("{} of the fields together, per {pass}", index_key.to_uppercase()),
                "support": format!("pixel-weighted over the union of the fields: the {n} distinct {native_m} m window pixels whose centre lies inside at least one field that was read{inside}. A pixel inside two overlapping fields counts once. A field in `fields.skipped` adds no pixels"),
                "statistic": "per pass: median and nearest-rank p10/p25/p75/p90 over the clear pixels of the union, plus mean and sample std. Every pixel has the same weight, so a larger field weighs more. This is not the median of the field medians",
                "clear_fraction_means": "clear pixels of the union divided by all pixels of the union",
                "kept_when": format!("clear_fraction is at least {min_share} and n_clear is at least {min_support}; other passes are in `excluded`"),
                "unit": "dimensionless, -1..1",
            },
            "n_px": n,
            "fields_pooled": self.fields,
            "columns": ["date", "median", "p10", "p25", "p75", "p90", "mean", "std", "clear_fraction", "n_clear"],
            "rows": self.rows,
            "excluded": self.excluded,
        })
    }
}

/// The record with its pooled block, when the request asked for one. The
/// block goes into the signed value, so the series' token resolves to it.
fn with_pooled(mut record: JsonValue, pooled: Option<JsonValue>) -> JsonValue {
    if let (Some(o), Some(p)) = (record.as_object_mut(), pooled) {
        o.insert("pooled".into(), p);
    }
    record
}

/// Backscatter statistics of a set of pixels from their linear power sums
/// (count, VV sum and sum of squares, VH sum and sum of squares): the mean in
/// dB (10 log10 of the mean power; for vh_vv, of the ratio of the two channel
/// means), its standard error in dB from the pixels' scatter, and the pixels'
/// ENL (mean^2 / variance of power). One function for the window rows and the
/// field rows, so the two cannot drift.
fn power_stats(
    index: &str,
    n: usize,
    (sa, sa2): (f64, f64),
    (sc, sc2): (f64, f64),
) -> (Option<f64>, Option<f64>, Option<f64>) {
    let nlf = n.max(1) as f64;
    // Neighbouring pixels share speckle (20 m resolution on 10 m spacing),
    // so the standard error understates it by up to about 2x.
    let se_db = |s: f64, s2: f64| {
        let m = s / nlf;
        let var = ((s2 / nlf - m * m) * nlf / (nlf - 1.0).max(1.0)).max(0.0);
        (m > 0.0).then(|| 10.0 / std::f64::consts::LN_10 * var.sqrt() / (m * nlf.sqrt()))
    };
    let enl = |s: f64, s2: f64| {
        let m = s / nlf;
        let var = (s2 / nlf - m * m).max(0.0);
        (var > 0.0).then_some(m * m / var)
    };
    match index {
        "vv" => (
            (sa > 0.0).then(|| 10.0 * (sa / nlf).log10()),
            se_db(sa, sa2),
            enl(sa, sa2),
        ),
        "vh" => (
            (sc > 0.0).then(|| 10.0 * (sc / nlf).log10()),
            se_db(sc, sc2),
            enl(sc, sc2),
        ),
        _ => (
            (sa > 0.0 && sc > 0.0).then(|| 10.0 * (sc / sa).log10()),
            se_db(sa, sa2)
                .zip(se_db(sc, sc2))
                .map(|(x, y)| (x * x + y * y).sqrt()),
            enl(sc, sc2),
        ),
    }
}

/// What a `fields` request carries per field and scene, as it accumulates.
struct FieldsAcc {
    /// (field index, day, row)
    rows: Vec<(usize, i64, JsonValue)>,
    series: Vec<(Vec<i64>, Vec<f64>)>,
    /// Add each field's [`seasonal_memory`] to its summary.
    memory: bool,
    /// Run [`crate::canopy_loss::seasonal_canopy_loss`] over this window of days.
    canopy: Option<(i64, i64)>,
    /// Columns a sensor adds after the shared ones, in the order `add` gets them.
    extra_cols: &'static [&'static str],
}

/// A date is a fault across the window when at least this share of the
/// fields read on it fail their own time-neighbour check.
const DISTRICT_DIP_SHARE: f64 = 0.25;

impl FieldsAcc {
    fn new(n: usize) -> Self {
        FieldsAcc {
            rows: Vec::new(),
            series: vec![(Vec::new(), Vec::new()); n],
            memory: false,
            canopy: None,
            extra_cols: &[],
        }
    }

    /// One field's reading of one scene, from its values at its pixels. The
    /// scene counts for the field on the field's own valid share.
    #[allow(clippy::too_many_arguments)]
    fn add(
        &mut self,
        zi: usize,
        id: &str,
        date: &str,
        day: i64,
        vals: &mut [f32],
        n_px: usize,
        min_share: f64,
        min_support: usize,
        extra: &[JsonValue],
    ) {
        let zs = distribution(vals, n_px);
        let share = zs.n_clear as f64 / n_px as f64;
        if share < min_share || zs.n_clear < min_support {
            return;
        }
        let mut row = vec![
            json!(id),
            json!(date),
            round6(zs.median),
            round6(zs.p10),
            round6(zs.p90),
            json!(zs.n_clear),
            round6(share),
        ];
        row.extend_from_slice(extra);
        self.rows.push((zi, day, JsonValue::Array(row)));
        self.series[zi].0.push(day);
        self.series[zi].1.push(zs.median);
    }

    /// The `fields` block of the record, or null when there are no fields.
    /// With `check_scenes`, each field's series is checked against its own
    /// time neighbours ([`scene_dips`]), and a date that fails for a large
    /// share of the fields is a fault for all of them. Radar does not take the
    /// check: a sudden drop there is often a flood, which is the signal.
    fn block(
        mut self,
        zones: &[Zone],
        zone_px: &[Vec<usize>],
        skipped: Vec<JsonValue>,
        count_cols: [&str; 2],
        rule: &str,
        check_scenes: bool,
    ) -> JsonValue {
        let memory = self.memory;
        let canopy = self.canopy;
        if zones.is_empty() {
            return JsonValue::Null;
        }
        let mut flagged: std::collections::BTreeSet<(usize, i64)> = Default::default();
        let mut district: std::collections::BTreeSet<i64> = Default::default();
        if check_scenes {
            let mut read_on: std::collections::BTreeMap<i64, (usize, usize)> = Default::default();
            for (zi, (days, vals)) in self.series.iter().enumerate() {
                for (day, dip) in days.iter().zip(scene_dips(days, vals)) {
                    let e = read_on.entry(*day).or_default();
                    e.1 += 1;
                    if dip.is_some() {
                        e.0 += 1;
                        flagged.insert((zi, *day));
                    }
                }
            }
            district = read_on
                .into_iter()
                .filter(|(_, (bad, n))| *n >= 3 && *bad as f64 >= DISTRICT_DIP_SHARE * *n as f64)
                .map(|(d, _)| d)
                .collect();
            for (zi, day, row) in &mut self.rows {
                let suspect = district.contains(day) || flagged.contains(&(*zi, *day));
                if let Some(a) = row.as_array_mut() {
                    a.push(json!(suspect));
                }
            }
            for (zi, (days, vals)) in self.series.iter_mut().enumerate() {
                let keep: Vec<bool> = days
                    .iter()
                    .map(|d| !district.contains(d) && !flagged.contains(&(zi, *d)))
                    .collect();
                let mut k = keep.iter();
                days.retain(|_| *k.next().unwrap_or(&true));
                let mut k = keep.iter();
                vals.retain(|_| *k.next().unwrap_or(&true));
            }
        }
        let summary: Vec<JsonValue> = zones
            .iter()
            .zip(zone_px)
            .zip(&self.series)
            .filter(|((_, px), _)| !px.is_empty())
            .map(|((z, px), (days, medians))| {
                let trend = (days.len() >= MIN_TREND_SCENES)
                    .then(|| {
                        let t: Vec<f64> = days.iter().map(|d| *d as f64 / 365.25).collect();
                        theil_sen_kendall(&t, medians)
                    })
                    .flatten()
                    .map(|(slope, _i, _s, _z, p)| {
                        let t: Vec<f64> = days.iter().map(|d| *d as f64 / 365.25).collect();
                        let mut tr = trend_p_fields(&t, p, hamed_rao_inflation(&t, medians, slope));
                        tr["slope_per_year"] = round6(slope);
                        tr
                    });
                let mut f = json!({"id": z.id, "polygon_cid": z.polygon_cid, "n_px": px.len(), "scenes_kept": days.len(), "trend": trend});
                if memory {
                    f["memory"] = seasonal_memory(days, medians).unwrap_or(JsonValue::Null);
                }
                if let Some((lo, hi)) = canopy {
                    f["canopy_loss"] = canopy_loss_of(days, medians, lo, hi);
                }
                f
            })
            .collect();
        let ps: Vec<Option<f64>> = summary
            .iter()
            .map(|f| f["trend"]["p_value"].as_f64())
            .collect();
        let mut summary = summary;
        for (f, q) in summary.iter_mut().zip(bh_q_values(&ps)) {
            if let Some(q) = q {
                f["trend"]["q_value"] = round6(q);
            }
        }
        let mut columns = vec![
            "id",
            "date",
            "median",
            "p10",
            "p90",
            count_cols[0],
            count_cols[1],
        ];
        columns.extend_from_slice(self.extra_cols);
        if check_scenes {
            columns.push("suspect");
        }
        let mut out = json!({
            "columns": columns,
            "rows": self.rows.into_iter().map(|(_, _, r)| r).collect::<Vec<_>>(),
            "summary": summary,
            "skipped": skipped,
            "rule": rule,
        });
        if check_scenes {
            if let Some(o) = out.as_object_mut() {
                o.insert(
                    "suspect_dates".into(),
                    json!(district
                        .iter()
                        .map(|d| {
                            let (y, m, dd) = crate::civil_from_days(*d);
                            format!("{y:04}-{m:02}-{dd:02}")
                        })
                        .collect::<Vec<_>>()),
                );
                o.insert(
                    "scene_check".into(),
                    json!(format!("a row is suspect when the field's value sits on the same side of both neighbouring scenes by at least {DIP_MIN} from each (neighbours at most {DIP_MAX_GAP_DAYS} days apart), or on a `suspect_dates` date, where at least {:.0}% of the fields read that day failed that check. Suspect rows are left out of each field's trend.", DISTRICT_DIP_SHARE * 100.0)),
                );
            }
        }
        out
    }
}

/// The area: a bbox, plus the polygon rings when one was given.
struct Aoi {
    bbox: BBox,
    /// Rings in WGS-84 `[lng, lat]`; the first is the outer ring.
    rings: Vec<Vec<[f64; 2]>>,
}

/// An object argument as an object. Hosts stringify object arguments their
/// cached schema does not declare, so a polygon can arrive as the text of
/// one; that is parsed rather than refused.
fn as_object_value(v: &JsonValue, what: &str) -> Result<JsonValue, ApiError> {
    match v {
        JsonValue::String(text) => serde_json::from_str::<JsonValue>(text)
            .map_err(|e| bad_request(format!("`{what}` arrived as text that is not JSON: {e}"))),
        other => Ok(other.clone()),
    }
}

fn parse_aoi(req: &FieldSeriesReq) -> Result<Aoi, ApiError> {
    let geometry = req
        .geometry
        .as_ref()
        .map(|g| as_object_value(g, "geometry"))
        .transpose()?;
    if let Some(g) = &geometry {
        return aoi_from_geometry(g);
    }
    let raw = req
        .bbox
        .as_ref()
        .ok_or_else(|| bad_request("give the area as `bbox` or `geometry`".into()))?;
    let raw = bbox_array_as_object(raw)?;
    let bbox: BBox = serde_json::from_value(as_object_value(&raw, "bbox")?).map_err(|e| {
        bad_request(format!(
            "bbox must be {{min_lat, min_lng, max_lat, max_lng}}: {e}"
        ))
    })?;
    check_bbox(&bbox)?;
    Ok(Aoi {
        bbox,
        rings: Vec::new(),
    })
}

/// Said when the first usable scene is more than a month after the window's
/// start: the series, its trend and any same-season comparison begin there.
fn coverage_caution(start: &str, covered_from: Option<&str>, capped: bool) -> Option<String> {
    let (sy, sm, sd) = parse_ymd(start)?;
    let (fy, fm, fd) = parse_ymd(covered_from?)?;
    let late = crate::days_from_civil(fy, fm, fd) - crate::days_from_civil(sy, sm, sd);
    if late <= 31 {
        return None;
    }
    Some(format!(
        "no usable scene before {}, {late} days into the window{}: the series, its trend and any \
same-season comparison start there, not at {start}.",
        covered_from?,
        if capped {
            format!(", because the catalogue search reached its {CANDIDATE_LIMIT}-item cap")
        } else {
            String::new()
        }
    ))
}

/// An array bbox is `[w, s, e, n]`, longitude first: GeoJSON's order, and the
/// one `field_burn_scar`, `field_actual_et` and `scene.png` take. Left to
/// serde, an array fills `BBox` in field order, latitude first, so
/// `[77.59, 12.97, 77.60, 12.98]` for Bengaluru read as 77.6 N and returned a
/// signed series of Svalbard scenes (2026-10-23).
fn bbox_array_as_object(raw: &JsonValue) -> Result<JsonValue, ApiError> {
    let Some(a) = raw.as_array() else {
        return Ok(raw.clone());
    };
    let n: Vec<f64> = a.iter().filter_map(|v| v.as_f64()).collect();
    if a.len() != 4 || n.len() != 4 {
        return Err(bad_request(
            "an array bbox is [w, s, e, n]: four numbers in degrees, longitude first".into(),
        ));
    }
    Ok(json!({"min_lng": n[0], "min_lat": n[1], "max_lng": n[2], "max_lat": n[3]}))
}

fn aoi_from_geometry(g: &JsonValue) -> Result<Aoi, ApiError> {
    {
        let g = if g.get("type").and_then(|t| t.as_str()) == Some("Feature") {
            g.get("geometry").unwrap_or(&JsonValue::Null)
        } else {
            g
        };
        if g.get("type").and_then(|t| t.as_str()) != Some("Polygon") {
            return Err(bad_request(
                "geometry must be a GeoJSON Polygon (or a Feature wrapping one); send each part of a MultiPolygon as its own series".into(),
            ));
        }
        let rings: Vec<Vec<[f64; 2]>> = g
            .get("coordinates")
            .and_then(|c| c.as_array())
            .ok_or_else(|| bad_request("Polygon has no coordinates".into()))?
            .iter()
            .map(|ring| {
                ring.as_array()
                    .map(|pts| {
                        pts.iter()
                            .filter_map(|p| {
                                let p = p.as_array()?;
                                Some([p.first()?.as_f64()?, p.get(1)?.as_f64()?])
                            })
                            .collect::<Vec<_>>()
                    })
                    .unwrap_or_default()
            })
            .collect();
        let outer = rings
            .first()
            .filter(|r| r.len() >= 4)
            .ok_or_else(|| bad_request("Polygon outer ring needs at least 4 positions".into()))?;
        let (mut min_lng, mut min_lat, mut max_lng, mut max_lat) =
            (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
        for [lng, lat] in outer {
            min_lng = min_lng.min(*lng);
            max_lng = max_lng.max(*lng);
            min_lat = min_lat.min(*lat);
            max_lat = max_lat.max(*lat);
        }
        let bbox = BBox {
            min_lat,
            min_lng,
            max_lat,
            max_lng,
        };
        check_bbox(&bbox)?;
        Ok(Aoi { bbox, rings })
    }
}

fn check_bbox(b: &BBox) -> Result<(), ApiError> {
    if !(b.min_lat < b.max_lat && b.min_lng < b.max_lng) {
        return Err(bad_request(
            "bbox must satisfy min_lat < max_lat and min_lng < max_lng".into(),
        ));
    }
    if b.min_lat < -90.0 || b.max_lat > 90.0 || b.min_lng < -180.0 || b.max_lng > 180.0 {
        return Err(bad_request("bbox exceeds WGS-84 bounds".into()));
    }
    Ok(())
}

/// Even-odd ray cast. Points exactly on an edge fall either way, which at a
/// pixel centre on a vertex is a measure-zero question.
fn in_ring(x: f64, y: f64, ring: &[[f64; 2]]) -> bool {
    let mut inside = false;
    let n = ring.len();
    let mut j = n.wrapping_sub(1);
    for i in 0..n {
        let [xi, yi] = ring[i];
        let [xj, yj] = ring[j];
        if (yi > y) != (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi {
            inside = !inside;
        }
        j = i;
    }
    inside
}

fn in_polygon(x: f64, y: f64, rings: &[Vec<[f64; 2]>]) -> bool {
    match rings.split_first() {
        None => true,
        Some((outer, holes)) => in_ring(x, y, outer) && !holes.iter().any(|h| in_ring(x, y, h)),
    }
}

/// Nearest-rank quantile (Hyndman and Fan type 1) of an ascending slice: a
/// value some pixel actually had, never an interpolation between two.
fn quantile(sorted: &[f32], p: f64) -> f64 {
    if sorted.is_empty() {
        return f64::NAN;
    }
    let rank = (p * sorted.len() as f64).ceil().max(1.0) as usize;
    sorted[rank.min(sorted.len()) - 1] as f64
}

struct SceneStats {
    n_aoi: usize,
    n_clear: usize,
    mean: f64,
    std: f64,
    p10: f64,
    p25: f64,
    median: f64,
    p75: f64,
    p90: f64,
}

fn distribution(values: &mut [f32], n_aoi: usize) -> SceneStats {
    values.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = values.len();
    let mean = if n > 0 {
        values.iter().map(|v| *v as f64).sum::<f64>() / n as f64
    } else {
        f64::NAN
    };
    let std = if n > 1 {
        (values
            .iter()
            .map(|v| (*v as f64 - mean).powi(2))
            .sum::<f64>()
            / (n - 1) as f64)
            .sqrt()
    } else {
        f64::NAN
    };
    SceneStats {
        n_aoi,
        n_clear: n,
        mean,
        std,
        p10: quantile(values, 0.10),
        p25: quantile(values, 0.25),
        median: quantile(values, 0.50),
        p75: quantile(values, 0.75),
        p90: quantile(values, 0.90),
    }
}

/// Theil-Sen slope (median of pairwise slopes) and Kendall's S with its
/// no-ties normal approximation. Returns (slope, intercept, s, z, p).
/// A scene must jump at least this far (index units) from EACH neighbour in
/// time, the same way, to be called a fault. Smaller swings are within what
/// a partly clear scene or a field operation does.
const DIP_MIN: f64 = 0.2;
/// Neighbours further apart than this leave room for a real change between.
const DIP_MAX_GAP_DAYS: i64 = 30;

/// Scenes the cloud mask passed that the series itself refutes. An interior
/// scene is flagged when it sits on the same side of BOTH neighbours by at
/// least [`DIP_MIN`] each, with the neighbours at most [`DIP_MAX_GAP_DAYS`]
/// apart: a field does not lose and regain that much canopy inside a month,
/// while fog, haze and a bad tile do exactly that. No spread estimate: a
/// seasonal series' own swings would set it, and the dip would inflate it.
/// The first and last scenes have one neighbour and are never flagged.
/// Returns `(expected, residual)` per flagged index, `expected` being the
/// line between the neighbours.
fn scene_dips(days: &[i64], vals: &[f64]) -> Vec<Option<(f64, f64)>> {
    let n = days.len().min(vals.len());
    let mut out = vec![None; n];
    for i in 1..n.saturating_sub(1) {
        if days[i + 1] - days[i - 1] > DIP_MAX_GAP_DAYS {
            continue;
        }
        let (a, b) = (vals[i] - vals[i - 1], vals[i] - vals[i + 1]);
        if a.signum() == b.signum() && a.abs().min(b.abs()) >= DIP_MIN {
            let span = (days[i + 1] - days[i - 1]) as f64;
            let w = if span > 0.0 {
                (days[i] - days[i - 1]) as f64 / span
            } else {
                0.5
            };
            let expected = vals[i - 1] + w * (vals[i + 1] - vals[i - 1]);
            out[i] = Some((expected, vals[i] - expected));
        }
    }
    out
}

/// Kendall's S variance inflation for autocorrelated data (Hamed and Rao 1998):
/// from the rank autocorrelations of the detrended series, at the lags where
/// they pass their 95% bound. Consecutive scene medians are correlated, and
/// without it the p-value of a seasonal series is far too small. Never below 1,
/// so the correction cannot make a trend look surer.
fn hamed_rao_inflation(t: &[f64], y: &[f64], slope: f64) -> f64 {
    let n = y.len();
    if n < 4 {
        return 1.0;
    }
    let mut by_time: Vec<usize> = (0..n).collect();
    by_time.sort_by(|a, b| {
        t[*a]
            .partial_cmp(&t[*b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let r: Vec<f64> = by_time.iter().map(|&i| y[i] - slope * t[i]).collect();
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|a, b| {
        r[*a]
            .partial_cmp(&r[*b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    // Ties take their mid-rank: an exact line's residuals are all tied, and
    // ranking them by sort order would invent an autocorrelation.
    let mut rank = vec![0.0; n];
    let mut i = 0;
    while i < n {
        let mut j = i;
        while j + 1 < n && (r[order[j + 1]] - r[order[i]]).abs() <= 1e-12 {
            j += 1;
        }
        let mid = (i + j) as f64 / 2.0 + 1.0;
        for &k in &order[i..=j] {
            rank[k] = mid;
        }
        i = j + 1;
    }
    let nf = n as f64;
    let mean = (nf + 1.0) / 2.0;
    let den: f64 = rank.iter().map(|x| (x - mean).powi(2)).sum();
    if den <= 0.0 {
        return 1.0;
    }
    let mut sum = 0.0;
    for k in 1..n - 2 {
        let num: f64 = (0..n - k)
            .map(|i| (rank[i] - mean) * (rank[i + k] - mean))
            .sum();
        let rho = num / den;
        let kf = k as f64;
        let half = 1.96 * (nf - kf - 1.0).sqrt();
        if rho > (-1.0 - half) / (nf - kf) && rho < (-1.0 + half) / (nf - kf) {
            continue;
        }
        sum += (nf - kf) * (nf - kf - 1.0) * (nf - kf - 2.0) * rho;
    }
    (1.0 + 2.0 * sum / (nf * (nf - 1.0) * (nf - 2.0))).max(1.0)
}

/// How much of the span of the scenes kept is a partial year, as a share of
/// that span, and the span in years. It is the scenes, not the window asked
/// for, that the line is fitted through. Past
/// [`MAX_PARTIAL_YEAR_SHARE`] the season itself tilts a straight line through
/// the scenes, so a trend's p-value is withheld rather than read as a trend.
fn partial_year_share(t: &[f64]) -> (f64, f64) {
    let lo = t.iter().copied().fold(f64::INFINITY, f64::min);
    let hi = t.iter().copied().fold(f64::NEG_INFINITY, f64::max);
    let span = hi - lo;
    if !span.is_finite() || span <= 0.0 {
        return (1.0, 0.0);
    }
    let frac = span - span.floor();
    (frac.min(1.0 - frac).min(span) / span, span)
}

const MAX_PARTIAL_YEAR_SHARE: f64 = 0.1;

/// Benjamini-Hochberg adjusted p-values, in the input's order: with one trend
/// per field, about one field in twenty reads as trending at p < 0.05 by chance.
fn bh_q_values(p: &[Option<f64>]) -> Vec<Option<f64>> {
    let mut idx: Vec<usize> = (0..p.len()).filter(|i| p[*i].is_some()).collect();
    idx.sort_by(|a, b| {
        p[*a]
            .partial_cmp(&p[*b])
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let m = idx.len() as f64;
    let mut out = vec![None; p.len()];
    let mut running = 1.0_f64;
    for (pos, &i) in idx.iter().enumerate().rev() {
        let q = (p[i].unwrap_or(1.0) * m / (pos as f64 + 1.0)).min(1.0);
        running = running.min(q);
        out[i] = Some(running);
    }
    out
}

/// A trend's JSON tail: the p-value corrected for autocorrelation, or withheld
/// when a partial year is too large a share of the window.
fn trend_p_fields(t: &[f64], p: f64, inflation: f64) -> JsonValue {
    let (share, span) = partial_year_share(t);
    if share > MAX_PARTIAL_YEAR_SHARE {
        json!({"p_value": JsonValue::Null, "variance_inflation": round6(inflation),
               "p_value_withheld": format!("the scenes kept span {span:.2} years and {:.0}% of that is a partial year, so the season tilts the line; a window whose clear scenes span whole years gives a p-value", 100.0 * share)})
    } else {
        json!({"p_value": round6(p), "variance_inflation": round6(inflation)})
    }
}

fn theil_sen_kendall(t: &[f64], y: &[f64]) -> Option<(f64, f64, i64, f64, f64)> {
    let n = t.len();
    if n < 2 || n != y.len() {
        return None;
    }
    let mut slopes = Vec::with_capacity(n * (n - 1) / 2);
    let mut s: i64 = 0;
    for i in 0..n {
        for j in (i + 1)..n {
            let dt = t[j] - t[i];
            if dt != 0.0 {
                slopes.push((y[j] - y[i]) / dt);
            }
            s += match (y[j] - y[i]).partial_cmp(&0.0) {
                Some(std::cmp::Ordering::Greater) => 1,
                Some(std::cmp::Ordering::Less) => -1,
                _ => 0,
            } * if dt >= 0.0 { 1 } else { -1 };
        }
    }
    if slopes.is_empty() {
        return None;
    }
    slopes.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let m = slopes.len();
    let slope = if m % 2 == 1 {
        slopes[m / 2]
    } else {
        (slopes[m / 2 - 1] + slopes[m / 2]) / 2.0
    };
    let mut resid: Vec<f64> = t.iter().zip(y).map(|(ti, yi)| yi - slope * ti).collect();
    resid.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let intercept = if n % 2 == 1 {
        resid[n / 2]
    } else {
        (resid[n / 2 - 1] + resid[n / 2]) / 2.0
    };
    let nf = n as f64;
    let var = nf * (nf - 1.0) * (2.0 * nf + 5.0) / 18.0 * hamed_rao_inflation(t, y, slope);
    let z = if s > 0 {
        (s as f64 - 1.0) / var.sqrt()
    } else if s < 0 {
        (s as f64 + 1.0) / var.sqrt()
    } else {
        0.0
    };
    let p = erfc(z.abs() / std::f64::consts::SQRT_2);
    Some((slope, intercept, s, z, p))
}

/// Complementary error function, Abramowitz and Stegun 7.1.26 (|error| below
/// 1.5e-7), enough for a p-value reported to three figures.
fn erfc(x: f64) -> f64 {
    let t = 1.0 / (1.0 + 0.327_591_1 * x.abs());
    let poly = t
        * (0.254_829_592
            + t * (-0.284_496_736
                + t * (1.421_413_741 + t * (-1.453_152_027 + t * 1.061_405_429))));
    let r = poly * (-x * x).exp();
    if x >= 0.0 {
        r
    } else {
        2.0 - r
    }
}

fn day_of_year(day_number: i64) -> (i32, i64) {
    let (y, m, d) = crate::civil_from_days(day_number);
    (
        y,
        crate::days_from_civil(y, m, d) - crate::days_from_civil(y, 1, 1) + 1,
    )
}

/// Circular distance between two days of year.
fn doy_gap(a: i64, b: i64) -> i64 {
    let d = (a - b).abs();
    d.min(365 - d)
}

/// Whether `day` is an earlier year's same season for `newest`: at least a year
/// back, less the half-width, and within the half-width of its day of year. A
/// calendar-year test took 20 December as last year's season for 15 January.
fn earlier_same_season(day: i64, newest: i64) -> bool {
    newest - day >= 365 - SEASON_HALF_WIDTH_DAYS
        && doy_gap(day_of_year(day).1, day_of_year(newest).1) <= SEASON_HALF_WIDTH_DAYS
}

/// Pick up to `k` of `n` ascending items, evenly spaced in rank, keeping both
/// ends: the series covers the window instead of its most recent month.
fn spread(n: usize, k: usize) -> Vec<usize> {
    if n <= k {
        return (0..n).collect();
    }
    if k == 1 {
        return vec![n - 1];
    }
    let mut out: Vec<usize> = (0..k)
        .map(|i| ((i as f64) * (n - 1) as f64 / (k - 1) as f64).round() as usize)
        .collect();
    out.dedup();
    out
}

fn item_day(it: &emem_fetch::stac::StacItem) -> Option<i64> {
    let (y, m, d) = parse_ymd(it.datetime.get(..10)?)?;
    Some(crate::days_from_civil(y, m, d))
}

/// For the newest candidate, the best candidate in each earlier year within
/// `SEASON_HALF_WIDTH_DAYS` of its day of year (at most three years back),
/// lowest `rank` first; `rank` sees the item and its day-of-year gap to the
/// newest. Even spacing alone almost never lands on the same season twice,
/// and without a same-season pair there is no anomaly and no honest change
/// map.
fn same_season_partners(
    candidates: &[&emem_fetch::stac::StacItem],
    chosen: &[usize],
    rank: impl Fn(&emem_fetch::stac::StacItem, i64) -> f64,
) -> Vec<usize> {
    let Some(&newest) = chosen.iter().max() else {
        return Vec::new();
    };
    let Some(newest_day) = item_day(candidates[newest]) else {
        return Vec::new();
    };
    let newest_doy = day_of_year(newest_day).1;
    let mut best: std::collections::BTreeMap<i64, (usize, f64)> = Default::default();
    for (i, it) in candidates.iter().enumerate() {
        let Some(day) = item_day(it) else { continue };
        let years_back = ((newest_day - day) as f64 / 365.25).round() as i64;
        if !(1..=3).contains(&years_back) || !earlier_same_season(day, newest_day) {
            continue;
        }
        let gap = doy_gap(day_of_year(day).1, newest_doy);
        let score = rank(it, gap);
        if best.get(&years_back).is_none_or(|(_, c)| score < *c) {
            best.insert(years_back, (i, score));
        }
    }
    let mut picked: Vec<usize> = best.into_values().map(|(i, _)| i).collect();
    picked.sort_unstable();
    picked
}

/// Map blocks per side: 2..=8, default 6.
fn blocks_per_side(asked: Option<u32>) -> u32 {
    asked.unwrap_or(6).clamp(2, 8)
}

/// The map block a lattice pixel falls in: the window cut into
/// `blocks x blocks`, numbered row-major from the north-west.
fn block_index(r: u32, c: u32, w: u32, h: u32, blocks: u32) -> usize {
    let bi = (r * blocks / h).min(blocks - 1);
    let bj = (c * blocks / w).min(blocks - 1);
    (bi * blocks + bj) as usize
}

/// Each block's WGS-84 quad, in [`block_index`] order, from the inverse
/// projection of its corners on the lattice.
fn block_quads(g: &Lattice, blocks: u32) -> Vec<JsonValue> {
    let corner = |r: u32, c: u32| {
        let x = g.x0 + c as f64 * g.step;
        let y = g.y0 - r as f64 * g.step;
        emem_fetch::proj::utm_to_latlng_with_epsg(x, y, g.epsg)
            .map(|(la, lo)| json!([round6(lo), round6(la)]))
            .unwrap_or(JsonValue::Null)
    };
    let mut quads = Vec::with_capacity((blocks * blocks) as usize);
    for bi in 0..blocks {
        for bj in 0..blocks {
            let r0 = (bi * g.h).div_ceil(blocks);
            let r1 = ((bi + 1) * g.h).div_ceil(blocks);
            let c0 = (bj * g.w).div_ceil(blocks);
            let c1 = ((bj + 1) * g.w).div_ceil(blocks);
            quads.push(json!([[
                corner(r0, c0),
                corner(r0, c1),
                corner(r1, c1),
                corner(r1, c0),
                corner(r0, c0)
            ]]));
        }
    }
    quads
}

/// The newest value against the median of earlier years' values within
/// [`SEASON_HALF_WIDTH_DAYS`] of its day of year: `(latest, baseline,
/// baseline_n)`, or `None` when no earlier year has one.
fn same_season_anomaly(days: &[i64], values: &[f64]) -> Option<(f64, f64, usize)> {
    let last = *days.last()?;
    let mut baseline: Vec<f64> = days
        .iter()
        .zip(values)
        .filter(|(d, _)| earlier_same_season(**d, last))
        .map(|(_, m)| *m)
        .collect();
    if baseline.is_empty() {
        return None;
    }
    baseline.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = baseline.len();
    let base = if n % 2 == 1 {
        baseline[n / 2]
    } else {
        (baseline[n / 2 - 1] + baseline[n / 2]) / 2.0
    };
    Some((*values.last()?, base, n))
}

/// The block change map as GeoJSON: the newest kept scene against the
/// earlier-year kept scene nearest its day of year, within
/// [`SEASON_HALF_WIDTH_DAYS`]; without one, against the first kept scene,
/// and `pairing` says which. `days`, `block_values` and `dates` are the kept
/// scenes, oldest first; `quads` is [`block_quads`]. A pair further apart in
/// day of year than the half-width adds a caution.
fn block_change_map(
    days: &[i64],
    block_values: &[Vec<Option<f64>>],
    dates: &[JsonValue],
    quads: &[JsonValue],
    cautions: &mut Vec<String>,
) -> Option<JsonValue> {
    let from_idx = days.last().and_then(|last| {
        let ld = day_of_year(*last).1;
        days.iter()
            .enumerate()
            .filter(|(_, d)| earlier_same_season(**d, *last))
            .min_by_key(|(_, d)| doy_gap(day_of_year(**d).1, ld))
            .map(|(i, _)| i)
    });
    let pairing = if from_idx.is_some() {
        "same_season"
    } else {
        "first_to_last"
    };
    let from = from_idx.unwrap_or(0);
    if block_values.len() < 2 {
        return None;
    }
    let (first, last) = (block_values.get(from)?, block_values.last()?);
    let gap = doy_gap(
        day_of_year(*days.get(from)?).1,
        day_of_year(*days.last()?).1,
    );
    if gap > SEASON_HALF_WIDTH_DAYS {
        cautions.push(format!(
            "the change map compares scenes {gap} days of year apart: part of every block's change is the season."
        ));
    }
    let features: Vec<JsonValue> = first
        .iter()
        .zip(last)
        .zip(quads)
        .enumerate()
        .map(|(k, ((f, l), quad))| {
            json!({
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": quad},
                "properties": {
                    "block": k,
                    "first": f.map(round6),
                    "last": l.map(round6),
                    "change": match (f, l) { (Some(f), Some(l)) => round6(l - f), _ => JsonValue::Null },
                },
            })
        })
        .collect();
    Some(json!({
        "type": "FeatureCollection",
        "from": dates.get(from).cloned(),
        "to": dates.last().cloned(),
        "pairing": pairing,
        "day_of_year_gap": gap,
        "features": features,
    }))
}

/// The scoring window in days, refused when the series cannot give every date
/// its year-ago reference.
fn canopy_window(
    w: &CanopyLossWindow,
    start_day: i64,
    end_day: i64,
) -> Result<(i64, i64), ApiError> {
    let day = |s: &str, what: &str| {
        parse_ymd(s)
            .map(|(y, m, d)| crate::days_from_civil(y, m, d))
            .ok_or_else(|| bad_request(format!("canopy_loss.{what} must be YYYY-MM-DD")))
    };
    let (lo, hi) = (day(&w.from, "from")?, day(&w.to, "to")?);
    if lo > hi || hi > end_day {
        return Err(bad_request(
            "canopy_loss needs from <= to <= end_date".to_string(),
        ));
    }
    if lo - start_day < crate::canopy_loss::HISTORY_DAYS {
        return Err(bad_request(format!(
            "canopy_loss compares each date with the same weeks a year earlier, so start_date must be at least {} days before canopy_loss.from",
            crate::canopy_loss::HISTORY_DAYS
        )));
    }
    Ok((lo, hi))
}

/// One field's canopy-loss answer. The rule reads the medians as the record
/// prints them (to six decimals) and in date order, as the lab scored them.
fn canopy_loss_of(days: &[i64], medians: &[f64], lo: i64, hi: i64) -> JsonValue {
    let mut s: Vec<(i64, f64)> = days
        .iter()
        .zip(medians)
        .filter(|(_, v)| v.is_finite())
        .map(|(d, v)| (*d, (v * 1e6).round() / 1e6))
        .collect();
    s.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.total_cmp(&b.1)));
    let (d, v): (Vec<i64>, Vec<f64>) = s.into_iter().unzip();
    let in_window = d.iter().filter(|x| (lo..=hi).contains(*x)).count();
    let judged = crate::canopy_loss::judged_dates(&d, lo, hi);
    match crate::canopy_loss::seasonal_canopy_loss(&d, &v, lo, hi) {
        Some(l) => {
            let (y, m, dd) = crate::civil_from_days(l.day);
            json!({"loss": true, "date": format!("{y:04}-{m:02}-{dd:02}"),
                   "median_before": round6(l.pre), "median_year_ago": round6(l.year_ago),
                   "median_after": round6(l.post),
                   "dates_in_window": in_window, "dates_judged": judged})
        }
        None if judged == 0 => {
            json!({"loss": null, "dates_in_window": in_window, "dates_judged": 0,
            "why": "no date in the window had two kept scenes in the 45 days from it, two in the 90 days before and one a year earlier, so the rule judged nothing; send a larger max_scenes, or check how many scenes the field kept"})
        }
        None => json!({"loss": false, "dates_in_window": in_window, "dates_judged": judged}),
    }
}

fn round6(x: f64) -> JsonValue {
    if x.is_finite() {
        json!((x * 1e6).round() / 1e6)
    } else {
        JsonValue::Null
    }
}

/// The scenes a call reads: what it asked for, less where its fields would
/// take it past [`MAX_FIELD_SCENES`]. Never below the 3 a series needs.
fn scenes_within_field_budget(asked: usize, fields: usize) -> usize {
    match fields {
        0 => asked,
        n => asked.min((MAX_FIELD_SCENES / n).max(3)),
    }
}

pub async fn field_series(req: FieldSeriesReq, s: &AppState) -> Result<JsonValue, ApiError> {
    let started = Instant::now();
    let zones = match &req.fields {
        Some(raw) => {
            if req.geometry.is_some() || req.bbox.is_some() {
                return Err(bad_request(
                    "give `fields`, or one `geometry`/`bbox`, not both".into(),
                ));
            }
            parse_fields(raw)?
        }
        None => Vec::new(),
    };
    let aoi = if zones.is_empty() {
        parse_aoi(&req)?
    } else {
        Aoi {
            bbox: zones_bbox(&zones)?,
            rings: Vec::new(),
        }
    };
    let b = &aoi.bbox;
    let index_key =
        index_alias(&req.index.as_deref().unwrap_or("ndvi").to_ascii_lowercase()).to_string();
    let sensor = pick_sensor(req.sensor.as_deref(), &index_key)?;
    if req.canopy_loss.is_some()
        && (zones.is_empty() || index_key != "nbr" || sensor != Sensor::Sentinel2)
    {
        return Err(bad_request(format!(
            "canopy_loss runs {} on Sentinel-2 NBR per field: send index `nbr`, no `sensor`, and `fields`. It was validated on that input only",
            crate::canopy_loss::KEY
        )));
    }
    let pool = req.pool == Some(true);
    if pool && zones.is_empty() {
        return Err(bad_request(POOL_NEEDS_FIELDS.into()));
    }
    if pool && sensor == Sensor::Sentinel1 {
        return Err(bad_request(
            "pool is served for an optical index only (Sentinel-2 or Landsat). For radar, read each field's rows".into(),
        ));
    }
    if sensor == Sensor::Sentinel1 {
        return Box::pin(radar_series(req, aoi, zones, index_key, s, started)).await;
    }
    let landsat = sensor == Sensor::Landsat;
    let table: &[Index] = if landsat { &LANDSAT_INDICES } else { &INDICES };
    let index = table.iter().find(|i| i.key == index_key).ok_or_else(|| {
        bad_request(format!(
            "index `{index_key}` is not served{}; this executor computes {} (lswi is ndmi, mndwi is \
             ndsi, ci_re is cire), and from Sentinel-1 {}",
            if landsat { " from Landsat" } else { "" },
            table.iter().map(|i| i.key).collect::<Vec<_>>().join(", "),
            RADAR_INDICES.join(", ")
        ))
    })?;
    let aliases_of = |band: &str| {
        S2_BANDS
            .iter()
            .find(|(k, _)| *k == band)
            .map(|(_, a)| *a)
            .unwrap_or(&[])
    };
    // A Landsat index names Planetary Computer's asset keys directly.
    let (alias_a, alias_b, alias_c): (&[&str], &[&str], &[&str]) = if landsat {
        (
            std::slice::from_ref(&index.a),
            std::slice::from_ref(&index.b),
            index.c.as_slice(),
        )
    } else {
        (
            aliases_of(index.a),
            aliases_of(index.b),
            index.c.map(aliases_of).unwrap_or(&[]),
        )
    };

    let (sy, sm, sd) = parse_ymd(&req.start_date)
        .ok_or_else(|| bad_request(format!("start_date `{}` is not YYYY-MM-DD", req.start_date)))?;
    let (ey, em, ed) = parse_ymd(&req.end_date)
        .ok_or_else(|| bad_request(format!("end_date `{}` is not YYYY-MM-DD", req.end_date)))?;
    let start_day = crate::days_from_civil(sy, sm, sd);
    let end_day = crate::days_from_civil(ey, em, ed);
    if start_day > end_day {
        return Err(bad_request(
            "start_date must be on or before end_date".into(),
        ));
    }
    let window_days = end_day - start_day + 1;
    let canopy = match &req.canopy_loss {
        Some(w) => Some(canopy_window(w, start_day, end_day)?),
        None => None,
    };
    if window_days > MAX_WINDOW_DAYS {
        return Err(bad_request(format!(
            "the window is {window_days} days; the cap is {MAX_WINDOW_DAYS}. Split it, or use emem_compare_same_doy for a multi-year same-season comparison."
        )));
    }
    // The canopy rule compares 45- and 90-day windows, which 24 scenes over
    // several years leave too thin to judge, so it reads the most by default.
    let asked_scenes = req
        .max_scenes
        .unwrap_or(if canopy.is_some() {
            MAX_SCENES
        } else {
            DEFAULT_SCENES
        })
        .clamp(3, MAX_SCENES);
    let max_scenes = scenes_within_field_budget(asked_scenes, zones.len());
    let min_clear = req.min_clear_fraction.unwrap_or(0.4).clamp(0.05, 1.0);
    let buffer_m = req.inner_buffer_m.unwrap_or(0.0).clamp(0.0, 60.0);
    let min_support = req
        .min_support_px
        .unwrap_or(MIN_SUPPORT_PX)
        .clamp(4, MIN_SUPPORT_PX);
    let blocks = blocks_per_side(req.blocks);
    let mut reject_vec = req
        .mask_policy
        .clone()
        .unwrap_or_else(|| DEFAULT_SCL_REJECT.to_vec());
    reject_vec.sort_unstable();
    reject_vec.dedup();
    let reject: std::collections::BTreeSet<u8> = reject_vec.iter().copied().collect();
    // Each sensor has its own mask vocabulary, and a list meant for one read
    // as the other would reject the wrong pixels without a word.
    let (qa_bits, qa_mask) = if landsat {
        if req.mask_policy.is_some() {
            return Err(bad_request(
                "mask_policy names Sentinel-2 SCL classes; a Landsat series is masked by QA_PIXEL bits, set with qa_reject_bits (default [0, 1, 2, 3, 4])".into(),
            ));
        }
        landsat_reject_bits(req.qa_reject_bits.as_deref())?
    } else {
        if req.qa_reject_bits.is_some() {
            return Err(bad_request(
                "qa_reject_bits names Landsat QA_PIXEL bits; send it with sensor landsat, or give Sentinel-2 SCL classes as mask_policy".into(),
            ));
        }
        (Vec::new(), 0)
    };

    // Same area, index, window and policy: same answer, from memory. A
    // dashboard re-runs its query for every reader, and each run would
    // otherwise re-read every scene and sign a fresh derivation of identical
    // rows. It also lets a call that outlived the host's budget (the work is
    // not cancelled) answer on the retry.
    let mut cache_key_parts = with_memory(
        json!({
            "bbox": [b.min_lat, b.min_lng, b.max_lat, b.max_lng],
            "rings": aoi.rings, "index": index.key, "start": req.start_date, "end": req.end_date,
            "max_scenes": max_scenes, "min_clear": min_clear, "blocks": blocks,
            "reject": if landsat { json!({"qa_pixel_bits": qa_bits}) } else { json!(reject_vec) },
            "buffer_m": buffer_m, "min_support": min_support,
            "fields": zones.iter().map(|z| (&z.id, &z.polygon_cid)).collect::<Vec<_>>(),
            "canopy_loss": canopy,
        }),
        req.memory,
    );
    if pool {
        cache_key_parts["pool"] = json!(true);
    }
    let cache_key = optical_cache_key(sensor, cache_key_parts);
    if let Some(hit) = cache_hit(&cache_key) {
        return Ok(hit);
    }
    // One computation per request at a time: a dashboard's cards ask the
    // same question together, and so do readers opening it at once. Later
    // arrivals wait here, then read the cache the first one filled.
    let gate = inflight_gate(&cache_key);
    let _turn = gate.lock().await;
    if let Some(hit) = cache_hit(&cache_key) {
        return Ok(hit);
    }

    let centre_lat = (b.min_lat + b.max_lat) / 2.0;
    let centre_lng = (b.min_lng + b.max_lng) / 2.0;
    let cli = crate::s2_http_client();

    // ── candidates: every scene in the window, both bands + SCL present. ──
    let datetime = format!("{}T00:00:00Z/{}T23:59:59Z", req.start_date, req.end_date);
    let (host, items, searched_n, left_out) = if landsat {
        // Planetary Computer only: Earth Search lists Landsat too, but its
        // assets sit in USGS's requester-pays bucket.
        let host = emem_fetch::stac::STAC_MPC_V1;
        let found = emem_fetch::stac::search_many_at(
            &cli,
            host,
            LANDSAT_COLLECTION,
            centre_lng,
            centre_lat,
            &datetime,
            Some(CANDIDATE_MAX_CLOUD),
            CANDIDATE_LIMIT,
        )
        .await
        .map_err(|e| upstream_error(format!("stac: the Landsat catalogue failed: {host}: {e}")))?;
        let searched_n = found.len();
        let (mut kept, left_out) = landsat_keep(found);
        if kept
            .iter()
            .any(|it| it.assets.values().any(|h| !h.contains('?')))
        {
            let sas = emem_fetch::stac::mpc_sas_token(&cli, LANDSAT_COLLECTION)
                .await
                .map_err(|e| upstream_error(format!("planetary computer sas: {e}")))?;
            for href in kept.iter_mut().flat_map(|it| it.assets.values_mut()) {
                if !href.contains('?') {
                    href.push('?');
                    href.push_str(&sas);
                }
            }
        }
        (host, kept, searched_n, Some(left_out))
    } else {
        let mut failures: Vec<String> = Vec::new();
        let mut found = None;
        for host in crate::s2_catalogues() {
            let searched = emem_fetch::stac::search_many_at(
                &cli,
                host,
                "sentinel-2-l2a",
                centre_lng,
                centre_lat,
                &datetime,
                Some(CANDIDATE_MAX_CLOUD),
                CANDIDATE_LIMIT,
            )
            .await;
            let signed = match searched {
                Ok(v) if host == emem_fetch::stac::STAC_MPC_V1 => {
                    crate::s2_sign_mpc_items(&cli, v).await
                }
                other => other,
            };
            match signed {
                Ok(v) => {
                    found = Some((host, v));
                    break;
                }
                Err(e) => failures.push(format!("{host}: {e}")),
            }
        }
        let (host, items) = found.ok_or_else(|| {
            upstream_error(format!(
                "stac: every Sentinel-2 catalogue failed: {}",
                failures.join("; ")
            ))
        })?;
        let searched_n = items.len();
        (host, items, searched_n, None)
    };
    let has_mask = |it: &emem_fetch::stac::StacItem| {
        if landsat {
            it.assets.contains_key(LANDSAT_QA_ASSET)
        } else {
            scl_asset(it).is_some()
        }
    };
    let usable: Vec<&emem_fetch::stac::StacItem> = items
        .iter()
        .filter(|it| {
            it.epsg.is_some()
                && has_mask(it)
                && alias_a.iter().any(|a| it.assets.contains_key(*a))
                && alias_b.iter().any(|a| it.assets.contains_key(*a))
                && (alias_c.is_empty() || alias_c.iter().any(|a| it.assets.contains_key(*a)))
        })
        .collect();
    // One CRS for the whole series: the one most candidates share. An area on
    // a zone boundary is seen in two, and pixels from two CRSs are not one
    // lattice.
    let mut by_epsg: std::collections::BTreeMap<u32, usize> = Default::default();
    for it in &usable {
        *by_epsg.entry(it.epsg.unwrap_or(0)).or_default() += 1;
    }
    let epsg = by_epsg
        .iter()
        .max_by_key(|(_, n)| **n)
        .map(|(e, _)| *e)
        .ok_or_else(|| {
            let (what, mask) = if landsat {
                ("Landsat 8 or 9 Tier 1", "QA_PIXEL")
            } else {
                ("Sentinel-2", "SCL")
            };
            upstream_error(format!(
                "no {what} scene with {}, {}{} and {mask} in {}..{} under {CANDIDATE_MAX_CLOUD}% scene cloud",
                index.a, index.b, index.c.map(|c| format!(", {c}")).unwrap_or_default(), req.start_date, req.end_date
            ))
        })?;
    // One scene per capture date: overlapping tiles see the same overpass, and
    // counting it twice would weight that day double. Keep the least cloudy.
    let mut per_date: std::collections::BTreeMap<String, &emem_fetch::stac::StacItem> =
        Default::default();
    for it in usable.iter().filter(|it| it.epsg == Some(epsg)) {
        let date = it.datetime.get(..10).unwrap_or("").to_string();
        let better = per_date
            .get(&date)
            .is_none_or(|cur| it.cloud_cover.unwrap_or(100.0) < cur.cloud_cover.unwrap_or(100.0));
        if better {
            per_date.insert(date, it);
        }
    }
    let candidates: Vec<&emem_fetch::stac::StacItem> = per_date.into_values().collect();
    let search_capped = searched_n >= CANDIDATE_LIMIT;
    let covered_from: Option<String> = candidates
        .first()
        .and_then(|it| it.datetime.get(..10))
        .map(str::to_string);
    let mut chosen: Vec<usize> = spread(candidates.len(), max_scenes);
    let same_season = same_season_partners(&candidates, &chosen, |it, _| {
        it.cloud_cover.unwrap_or(100.0)
    });
    for i in &same_season {
        if !chosen.contains(i) {
            chosen.push(*i);
        }
    }
    chosen.sort_unstable();
    let picked: Vec<&emem_fetch::stac::StacItem> = chosen.iter().map(|i| candidates[*i]).collect();
    let anchor = picked
        .last()
        .copied()
        .ok_or_else(|| upstream_error("no candidate scene survived selection".into()))?;

    // ── the pixel lattice, from the newest picked scene. ──────────────────
    // A Sentinel-2 index's lattice is its coarsest band's; a finer band is
    // averaged onto it (NDSI: B03 onto B11's 20 m).
    let lattice_band = if landsat {
        index.a
    } else {
        s2_lattice_band(index)
    };
    let alias_lattice: &[&str] = if landsat {
        alias_a
    } else {
        aliases_of(lattice_band)
    };
    let anchor_url = alias_lattice
        .iter()
        .find_map(|a| anchor.assets.get(*a).cloned())
        .ok_or_else(|| upstream_error("anchor scene lost its band asset".into()))?;
    let prof = emem_fetch::cog::open_profile(&cli, &anchor_url)
        .await
        .map_err(|e| upstream_error(format!("open anchor COG: {e}")))?;
    let native_m = prof.pixel_scale.0.abs();
    if !(native_m > 0.0 && native_m.is_finite()) {
        return Err(upstream_error(format!(
            "anchor COG has implausible pixel scale {:?}",
            prof.pixel_scale
        )));
    }
    let to_utm = |lat: f64, lng: f64| {
        emem_fetch::proj::latlng_to_utm_with_epsg(lat, lng, epsg)
            .ok_or_else(|| upstream_error(format!("epsg {epsg} is not a UTM code")))
    };
    let utm_c = to_utm(centre_lat, centre_lng)?;
    let utm_min = to_utm(b.min_lat, b.min_lng)?;
    let utm_max = to_utm(b.max_lat, b.max_lng)?;
    let win = read_window(b, &aoi.rings, &zones, epsg, native_m, |cx, cy, w, h| {
        window_corner(&prof, cx, cy, w, h)
    })?;
    // Every read below is centred on `utm_c`, so it is the window's centre.
    let utm_c = emem_fetch::proj::UtmCoord {
        easting: win.cx,
        northing: win.cy,
        ..utm_c
    };
    let (w, h, wx0, wy0) = (win.w, win.h, win.x0, win.y0);
    if w > MAX_SIDE_PX || h > MAX_SIDE_PX {
        return Err(bad_request(format!(
            "the area is {w}x{h} px at {native_m} m; the cap is {MAX_SIDE_PX} per side. Shrink it or split it."
        )));
    }
    let centre_of = |r: u32, c: u32| {
        (
            wx0 + (c as f64 + 0.5) * native_m,
            wy0 - (r as f64 + 0.5) * native_m,
        )
    };
    // The area in UTM, so the inside test runs in the lattice's own metres.
    let rings_utm: Vec<Vec<[f64; 2]>> = aoi
        .rings
        .iter()
        .map(|ring| {
            ring.iter()
                .filter_map(|[lng, lat]| {
                    emem_fetch::proj::latlng_to_utm_with_epsg(*lat, *lng, epsg)
                        .map(|u| [u.easting, u.northing])
                })
                .collect()
        })
        .collect();
    // The inner buffer measures to the polygon's edges, or the box's when
    // there is no polygon.
    let edge_rings: Vec<Vec<[f64; 2]>> = if rings_utm.is_empty() {
        let (x0, x1) = (
            utm_min.easting.min(utm_max.easting),
            utm_min.easting.max(utm_max.easting),
        );
        let (y0, y1) = (
            utm_min.northing.min(utm_max.northing),
            utm_min.northing.max(utm_max.northing),
        );
        vec![vec![[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]
    } else {
        rings_utm.clone()
    };
    let npix = (w as usize) * (h as usize);
    let mut inside = vec![false; npix];
    for r in 0..h {
        for c in 0..w {
            let (x, y) = centre_of(r, c);
            let in_box = x >= utm_min.easting.min(utm_max.easting)
                && x <= utm_min.easting.max(utm_max.easting)
                && y >= utm_min.northing.min(utm_max.northing)
                && y <= utm_min.northing.max(utm_max.northing);
            let within = if rings_utm.is_empty() {
                in_box
            } else {
                in_polygon(x, y, &rings_utm)
            };
            let deep = buffer_m <= 0.0 || within && distance_to_edge(x, y, &edge_rings) >= buffer_m;
            inside[(r * w + c) as usize] = within && deep;
        }
    }
    let n_inside = inside.iter().filter(|v| **v).count();
    if n_inside < min_support {
        return Err(too_few_pixels(n_inside, native_m, buffer_m, min_support));
    }

    let lattice = Lattice {
        epsg,
        x0: wx0,
        y0: wy0,
        step: native_m,
        w,
        h,
    };
    let (zone_px, fields_skipped) = zone_pixels(&zones, &lattice, buffer_m, min_support);
    let mut fields_acc = FieldsAcc::new(zones.len());
    fields_acc.memory = req.memory == Some(true);
    fields_acc.canopy = canopy;
    let mut pooled = pool.then(|| Pooled::new(&zone_px));
    let quads = block_quads(&lattice, blocks);

    // ── read every picked scene: two bands, each masked by its SCL. ───────
    // Bounded in chunks rather than a buffered stream: a stream of async
    // blocks borrowing the client is not provably Send to the MCP dispatcher's
    // spawn, and the plain futures `band_composite` joins are.
    let mut reads = Vec::with_capacity(picked.len());
    if landsat {
        let bands: Vec<&str> = [Some(index.a), Some(index.b), index.c]
            .into_iter()
            .flatten()
            .collect();
        for chunk in picked.chunks(SCENE_READ_CONCURRENCY) {
            let scenes = futures_util::future::join_all(chunk.iter().map(|it| {
                read_landsat_scene(
                    &cli,
                    it,
                    &bands,
                    utm_c.easting,
                    utm_c.northing,
                    w,
                    h,
                    native_m,
                    qa_mask,
                )
            }))
            .await;
            for (it, scene) in chunk.iter().zip(scenes) {
                let mut band = scene.unwrap_or_default().into_iter();
                reads.push((*it, band.next(), band.next(), band.next()));
            }
        }
    } else {
        for chunk in picked.chunks(SCENE_READ_CONCURRENCY) {
            let pairs = futures_util::future::join_all(chunk.iter().map(|it| {
                futures_util::future::join3(
                    read_on_lattice(
                        &cli,
                        host,
                        it,
                        alias_a,
                        s2_native_m(index.a),
                        (utm_c.easting, utm_c.northing),
                        (wx0, wy0),
                        (w, h),
                        native_m,
                        &reject,
                    ),
                    read_on_lattice(
                        &cli,
                        host,
                        it,
                        alias_b,
                        s2_native_m(index.b),
                        (utm_c.easting, utm_c.northing),
                        (wx0, wy0),
                        (w, h),
                        native_m,
                        &reject,
                    ),
                    // No third band: an empty alias list returns at once.
                    read_on_lattice(
                        &cli,
                        host,
                        it,
                        alias_c,
                        index.c.map(s2_native_m).unwrap_or(native_m),
                        (utm_c.easting, utm_c.northing),
                        (wx0, wy0),
                        (w, h),
                        native_m,
                        &reject,
                    ),
                )
            }))
            .await;
            for (it, (a, b, c)) in chunk.iter().zip(pairs) {
                reads.push((*it, a, b, c));
            }
        }
    }

    let nblocks = (blocks * blocks) as usize;
    let mut rows: Vec<JsonValue> = Vec::new();
    let mut excluded: Vec<JsonValue> = Vec::new();
    let mut sources: Vec<JsonValue> = Vec::new();
    let mut kept_days: Vec<i64> = Vec::new();
    let mut kept_medians: Vec<f64> = Vec::new();
    let mut kept_block_medians: Vec<Vec<Option<f64>>> = Vec::new();
    let mut kept_platforms: std::collections::BTreeSet<String> = Default::default();
    let mask_name = if landsat {
        "QA_PIXEL mask"
    } else {
        "scene classification"
    };
    for (item, ra, rb, rc) in reads {
        let date = item.datetime.get(..10).unwrap_or("").to_string();
        // A Landsat scene is read whole or not at all, so its missing third
        // band is the scene's failure and takes the general reason.
        if index.c.is_some() && rc.is_none() && !(landsat && ra.is_none()) {
            excluded.push(json!({
                "date": date, "scene": item.id,
                "reason": format!("unreadable: the third band or its {mask_name} could not be read on this lattice"),
            }));
            continue;
        }
        let (gc, meta_c) = match rc {
            Some((g, m)) => (Some(g), Some(m)),
            None => (None, None),
        };
        let (Some((ga, meta_a)), Some((gb, meta_b))) = (ra, rb) else {
            excluded.push(json!({
                "date": date, "scene": item.id,
                "reason": format!("unreadable: a band or its {mask_name} could not be read on this lattice"),
            }));
            continue;
        };
        let mut clear: Vec<f32> = Vec::new();
        let mut per_block: Vec<Vec<f32>> = vec![Vec::new(); nblocks];
        let mut inside_per_block = vec![0usize; nblocks];
        for r in 0..h {
            for c in 0..w {
                let p = (r * w + c) as usize;
                if !inside[p] {
                    continue;
                }
                let k = block_index(r, c, w, h, blocks);
                inside_per_block[k] += 1;
                let Some(v) = index.at(ga[p], gb[p], gc.as_ref().map(|g| g[p])) else {
                    continue;
                };
                clear.push(v);
                per_block[k].push(v);
            }
        }
        let st = distribution(&mut clear, n_inside);
        let clear_fraction = st.n_clear as f64 / st.n_aoi as f64;
        let day = crate::days_from_civil(
            date.get(..4).and_then(|x| x.parse().ok()).unwrap_or(1970),
            date.get(5..7).and_then(|x| x.parse().ok()).unwrap_or(1),
            date.get(8..10).and_then(|x| x.parse().ok()).unwrap_or(1),
        );
        for (zi, px) in zone_px.iter().enumerate().filter(|(_, px)| !px.is_empty()) {
            let mut vals: Vec<f32> = px
                .iter()
                .filter_map(|p| index.at(ga[*p], gb[*p], gc.as_ref().map(|g| g[*p])))
                .collect();
            fields_acc.add(
                zi,
                &zones[zi].id,
                &date,
                day,
                &mut vals,
                px.len(),
                min_clear,
                min_support,
                &[],
            );
        }
        if let Some(pl) = pooled.as_mut() {
            let mut vals: Vec<f32> = pl
                .px
                .iter()
                .filter_map(|p| index.at(ga[*p], gb[*p], gc.as_ref().map(|g| g[*p])))
                .collect();
            pl.add(&date, &item.id, day, &mut vals, min_clear, min_support);
        }
        let mut source = json!({"scene": item.id, "date": date, "a": meta_a, "b": meta_b});
        if let (Some(o), Some(m)) = (source.as_object_mut(), meta_c) {
            o.insert("c".into(), m);
        }
        if let (true, Some(o)) = (landsat, source.as_object_mut()) {
            o.insert("platform".into(), json!(item.platform));
        }
        sources.push(source);
        if clear_fraction < min_clear || st.n_clear < min_support {
            excluded.push(json!({
                "date": date, "scene": item.id,
                "clear_fraction": round6(clear_fraction),
                "n_clear": st.n_clear,
                "reason": if st.n_clear < min_support {
                    format!("{} clear pixels, under the {min_support}-pixel support floor", st.n_clear)
                } else {
                    format!("{:.0}% of the area clear, under the {:.0}% floor", clear_fraction * 100.0, min_clear * 100.0)
                },
            }));
            continue;
        }
        let block_medians: Vec<Option<f64>> = per_block
            .iter_mut()
            .zip(&inside_per_block)
            .map(|(v, n_in)| {
                // A block counts only when at least half of its in-area
                // pixels are clear, so a cloud edge does not paint a block.
                if *n_in == 0 || v.len() * 2 < *n_in {
                    return None;
                }
                v.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                Some(quantile(v, 0.5))
            })
            .collect();
        rows.push(json!({
            "date": date,
            "scene": item.id,
            "scene_cloud_cover": item.cloud_cover,
            // The scene classification misses haze and thin cloud edges, and
            // what it misses reads low, so a partly clear scene is the likely
            // place for a biased median. A chart draws these lighter.
            "quality": if clear_fraction >= CLEAR_SCENE_FRACTION { "clear" } else { "partial" },
            "clear_fraction": round6(clear_fraction),
            "n_clear": st.n_clear,
            "median": round6(st.median),
            "p10": round6(st.p10), "p25": round6(st.p25),
            "p75": round6(st.p75), "p90": round6(st.p90),
            "mean": round6(st.mean), "std": round6(st.std),
            "block_medians": block_medians.iter().map(|m| m.map(round6).unwrap_or(JsonValue::Null)).collect::<Vec<_>>(),
        }));
        if let (true, Some(o)) = (landsat, rows.last_mut().and_then(|r| r.as_object_mut())) {
            o.insert("platform".into(), json!(item.platform));
            if let Some(p) = &item.platform {
                kept_platforms.insert(p.clone());
            }
        }
        kept_days.push(day);
        kept_medians.push(st.median);
        kept_block_medians.push(block_medians);
    }

    // The series checks its own scenes: one the mask passed but both
    // neighbours in time refute is marked, kept in the rows for the reader,
    // and left out of the trend.
    let dips = scene_dips(&kept_days, &kept_medians);
    for (row, dip) in rows.iter_mut().zip(&dips) {
        if let (Some((expected, residual)), Some(o)) = (dip, row.as_object_mut()) {
            o.insert("quality".into(), json!("suspect"));
            o.insert(
                "scene_check".into(),
                json!({"expected": round6(*expected), "residual": round6(*residual),
                       "reason": format!("both neighbouring scenes refute it: fog, haze or a bad tile the {mask_name} passed")}),
            );
        }
    }
    let n_suspect = dips.iter().filter(|d| d.is_some()).count();
    let (trend_days, trend_medians): (Vec<i64>, Vec<f64>) = kept_days
        .iter()
        .zip(&kept_medians)
        .zip(&dips)
        .filter(|(_, d)| d.is_none())
        .map(|((d, m), _)| (*d, *m))
        .unzip();

    // ── what a reader would otherwise get wrong by eye. ───────────────────
    let mut cautions: Vec<String> = Vec::new();
    if let Some(c) = coverage_caution(&req.start_date, covered_from.as_deref(), search_capped) {
        cautions.push(c);
    }
    if let Some(c) = scene_clamp_caution(req.max_scenes, asked_scenes) {
        cautions.push(c);
    }
    if n_suspect > 0 {
        cautions.push(format!(
            "{n_suspect} scene(s) passed the cloud mask but fall far from both neighbours in time, the same way (`quality: suspect`, with `scene_check`). They stay in the rows and are left out of the trend. In January on the Indo-Gangetic plain this is usually fog."
        ));
    }
    if zones.len() > 1 && candidates.len() > max_scenes {
        cautions.push(format!(
            "{} candidate dates, {max_scenes} read: the evenly spaced dates are chosen over this call's whole area, so the same field sent in another batch can get other dates. For dates that do not depend on the batch, send max_scenes of at least {} (and fewer fields if `scenes_capped_by_fields` says the call's budget cut it).",
            candidates.len(),
            candidates.len()
        ));
    }
    let months: std::collections::BTreeSet<u32> = kept_days
        .iter()
        .map(|d| crate::civil_from_days(*d).1)
        .collect();
    let trend = if trend_days.len() >= MIN_TREND_SCENES {
        let t: Vec<f64> = trend_days.iter().map(|d| *d as f64 / 365.25).collect();
        theil_sen_kendall(&t, &trend_medians).map(|(slope, _icpt, s, z, p)| {
            let mut tr = json!({
                "method": "Theil-Sen slope of the per-scene median; Kendall S with the no-ties normal approximation, two-sided, its variance corrected for autocorrelation (Hamed and Rao 1998); scenes marked suspect are left out",
                "slope_per_year": round6(slope),
                "kendall_s": s,
                "z": round6(z),
                "n": trend_days.len(),
                "seasonal_cycle_removed": false,
            });
            let tail = trend_p_fields(&t, p, hamed_rao_inflation(&t, &trend_medians, slope));
            for (k, v) in tail.as_object().into_iter().flatten() {
                tr[k] = v.clone();
            }
            tr
        })
    } else {
        None
    };
    if trend.is_some() && (window_days < 365 || months.len() < 6) {
        cautions.push(format!(
            "the trend is over {window_days} days with clear scenes in {} of 12 months: on a seasonal index it measures the season as much as change. Compare the same season across years (emem_compare_same_doy) before calling it change.",
            months.len()
        ));
    }
    // A trend line through a strongly seasonal series reports the sampling
    // calendar as much as change. Say how much bigger the swing is.
    if let Some(slope) = trend
        .as_ref()
        .and_then(|t| t.get("slope_per_year"))
        .and_then(|v| v.as_f64())
    {
        let (lo, hi) = kept_medians
            .iter()
            .fold((f64::MAX, f64::MIN), |(a, b), m| (a.min(*m), b.max(*m)));
        let span_years =
            (kept_days.last().unwrap_or(&0) - kept_days.first().unwrap_or(&0)) as f64 / 365.25;
        let fitted = (slope * span_years).abs();
        let swing = hi - lo;
        if swing > 4.0 * fitted {
            cautions.push(format!(
                "the series swings {swing:.2} across scenes while the fitted trend moves {fitted:.2} over the window: the seasonal cycle dominates, so read the trend as weak evidence and use the same-season anomaly for change."
            ));
        }
    }
    if rows.len() < MIN_TREND_SCENES {
        cautions.push(format!(
            "{} scene(s) cleared the mask; a trend needs {MIN_TREND_SCENES}, so none is reported.",
            rows.len()
        ));
    }
    let anomaly = same_season_anomaly(&kept_days, &kept_medians).map(|(latest, base, n)| {
        json!({
            "method": format!("latest scene's median minus the median of earlier years' scene medians within {SEASON_HALF_WIDTH_DAYS} days of its day of year"),
            "latest": round6(latest),
            "same_season_baseline": round6(base),
            "anomaly": round6(latest - base),
            "baseline_n": n,
        })
    });
    if anomaly.is_none() && !rows.is_empty() {
        cautions.push(if window_days >= 365 {
            format!("no same-season anomaly: no earlier-year scene within {SEASON_HALF_WIDTH_DAYS} days of the latest one's day of year was clear enough (scene cloud under {CANDIDATE_MAX_CLOUD}% and the area's clear floor). That season is cloudy here; the latest value has no like-for-like baseline.")
        } else {
            format!("no same-season anomaly: the window is {window_days} days, so it holds no earlier year. Start it at least a year before the end to get one.")
        });
    }
    let dates: Vec<JsonValue> = rows
        .iter()
        .map(|r| r.get("date").cloned().unwrap_or(JsonValue::Null))
        .collect();
    let change_map = block_change_map(
        &kept_days,
        &kept_block_medians,
        &dates,
        &quads,
        &mut cautions,
    );
    if landsat {
        cautions.push("Landsat OLI and Sentinel-2 MSI bands differ in width and placement, and USGS and ESA correct them with different processors (LaSRC, Sen2Cor). So this series and a Sentinel-2 one over the same ground differ by a small offset that depends on the cover: do not join them in one line without a cross-calibration such as HLS (Claverie et al. 2018).".to_string());
        let l7 = left_out
            .as_ref()
            .and_then(|l| l["landsat_7"].as_u64())
            .unwrap_or(0);
        if l7 > 0 {
            cautions.push(format!(
                "{l7} Landsat 7 catalogue item(s) in the window were left out: its scan-line corrector failed on 2003-05-31, so every later scene has stripes with no data. Landsat 8 and 9 alone begin in 2013."
            ));
        }
        if kept_platforms.len() > 1 {
            cautions.push(format!(
                "the series mixes {}, which pass 8 days apart. Their OLI instruments are cross-calibrated to agree, not to be identical, so a small zig-zag between alternate scenes can be the instruments; `platform` names each row's.",
                kept_platforms.iter().cloned().collect::<Vec<_>>().join(" and ")
            ));
        }
    }

    let fields_block = fields_acc.block(
        &zones,
        &zone_px,
        fields_skipped,
        ["n_clear", "clear_fraction"],
        "each field's pixels are the window pixels whose centre lies inside it (and inner_buffer_m inside its edge); a field's scene counts when it meets min_clear_fraction and min_support_px on its own pixels, whatever the window's clear share",
        true,
    );
    // On a thin series the first date the rule can judge may come months after
    // the clearing, so a flag can be late and no flag means little.
    if canopy.is_some() {
        let thin = fields_block["summary"]
            .as_array()
            .map(|a| {
                a.iter()
                    .filter(|f| {
                        let c = &f["canopy_loss"];
                        let judged = c["dates_judged"].as_u64().unwrap_or(0);
                        judged * 2 < c["dates_in_window"].as_u64().unwrap_or(0)
                    })
                    .count()
            })
            .unwrap_or(0);
        if thin > 0 {
            cautions.push(format!(
                "canopy_loss judged fewer than half of the window's dates on {thin} field(s) (`dates_judged` against `dates_in_window`). On so few passes a flagged date can be months after the clearing, and no flag says little. Send a larger max_scenes."
            ));
        }
    }

    // ── sign the series. ──────────────────────────────────────────────────
    let aoi_id = aoi_cid(b)?;
    let polygon_cid_v = if aoi.rings.is_empty() {
        JsonValue::Null
    } else {
        let g = json!({"type": "Polygon", "coordinates": aoi.rings});
        polygon_cid(&g)
            .map(JsonValue::String)
            .unwrap_or(JsonValue::Null)
    };
    let estimand = if landsat {
        let missed = if index.form == Form::Evi {
            "CFMask, the cloud mask behind QA_PIXEL, misses haze and thin cloud. Haze raises blue more than red, and blue enters EVI's denominator with a minus sign, so a hazy scene reads EVI HIGH where NDVI would read low; pixels where EVI leaves -1..1 are dropped as bright targets"
        } else {
            "CFMask, the cloud mask behind QA_PIXEL, misses haze and thin cloud; what it misses lowers the index, so `partial` scenes can read low"
        };
        json!({
            "quantity": format!("{} of the area, per Landsat 8 or 9 overpass", index.key.to_uppercase()),
            "operator": index.formula,
            "reference": index.reference,
            "source": "USGS Landsat 8 and 9 OLI Collection 2 Level-2 surface reflectance, Tier 1, as Microsoft Planetary Computer serves it (landsat-c2-l2)",
            "scaling": format!("surface reflectance = DN x scale + offset, per band. Each `sources` entry gives the scale and offset it used, and whether they came from the item's raster:bands or stand in for them (Collection 2: {LANDSAT_SR_SCALE} and {LANDSAT_SR_OFFSET}). DN 0 is fill, and a band reading counts when its reflectance lies in (0, 1], the range USGS calls valid"),
            "support": format!("{native_m} m Landsat pixels whose centre lies {}inside the area ({n_inside} pixels); each scene is read on its own grid, centred on the area, so the pixels of two scenes align within one pixel",
                if buffer_m > 0.0 { format!("at least {buffer_m} m ") } else { String::new() }),
            "statistic": "per scene: median and nearest-rank p10/p25/p75/p90 over clear pixels, plus mean and sample std",
            "mask": {
                "reject_qa_pixel_bits": qa_bits,
                "qa_pixel_bits": LANDSAT_QA_BITS.iter().map(|(k, what)| (k.to_string(), json!(what))).collect::<serde_json::Map<String, JsonValue>>(),
                "keep_snow_bit_5": !qa_bits.contains(&5),
                "not_read": "QA_RADSAT (saturation) and SR_QA_AEROSOL (aerosol level): neither rejects a pixel here",
            },
            "unit": index.unit(),
            "clear_fraction_means": "share of the area's pixels with an unmasked, in-swath reading of every band the index uses",
            "known_bias": format!("{missed}. A 30 m pixel covers nine 10 m ones, so on a small field more of the pixels straddle its edge; an inner_buffer_m of 22 m keeps only pixels whose whole footprint lies inside."),
        })
    } else {
        json!({
            "quantity": format!("{} of the area, per Sentinel-2 overpass", index.key.to_uppercase()),
            "operator": index.formula,
            "reference": index.reference,
            "support": if buffer_m > 0.0 {
                format!("{native_m} m Sentinel-2 L2A pixels whose centre lies at least {buffer_m} m inside the area's edge ({n_inside} pixels)")
            } else {
                format!("{native_m} m Sentinel-2 L2A pixels whose centre lies inside the area ({n_inside} pixels)")
            },
            "statistic": "per scene: median and nearest-rank p10/p25/p75/p90 over clear pixels, plus mean and sample std",
            "mask": {"reject_scl": reject_vec, "keep_snow_11": !reject.contains(&11)},
            "unit": index.unit(),
            "clear_fraction_means": "share of the area's pixels with an unmasked, in-swath reading of every band the index uses",
            "known_bias": if index.form == Form::Evi {
                "the scene classification misses haze and thin cloud edges. Haze raises blue more than red, and blue enters EVI's denominator with a minus sign, so a hazy scene reads EVI HIGH where NDVI would read low (a monsoon scene can show EVI above its NDVI); pixels where EVI leaves -1..1 are dropped as bright targets"
            } else {
                "the scene classification misses haze and thin cloud edges; what it misses lowers the index, so `partial` scenes can read low"
            },
        })
    };
    let selection_rule = if landsat {
        "Landsat 8 and 9 Collection 2 Level-2 Tier 1 scenes only, then one scene per capture date (least scene cloud; overlapping rows of one path see one overpass), then up to max_scenes evenly spaced in time keeping both ends, plus for the newest the least cloudy scene within 30 days of its day of year in each of up to three earlier years"
    } else {
        "one scene per capture date (least scene cloud), then up to max_scenes evenly spaced in time keeping both ends, plus for the newest the least cloudy scene within 30 days of its day of year in each of up to three earlier years"
    };
    let fn_key = sensor.fn_key();
    let record = json!({
        "schema": "emem.field_series.v1",
        "fn_key": fn_key,
        "aoi": {"bbox": {"min_lat": b.min_lat, "min_lng": b.min_lng, "max_lat": b.max_lat, "max_lng": b.max_lng},
                "polygon": if aoi.rings.is_empty() { JsonValue::Null } else { json!(aoi.rings) }},
        "aoi_cid": aoi_id,
        "polygon_cid": polygon_cid_v,
        "index": index.key,
        "estimand": estimand,
        "window": {"start": req.start_date, "end": req.end_date, "days": window_days},
        "selection": {
            "rule": selection_rule,
            "same_season_added": same_season.len(),
            "candidate_dates": candidates.len(),
            "covered_from": covered_from,
            "search_capped": search_capped,
            "max_scenes": max_scenes,
            "max_scenes_asked": req.max_scenes.unwrap_or(asked_scenes),
            "scenes_capped_by_fields": (max_scenes < asked_scenes).then(|| format!(
                "{} fields over {asked_scenes} scenes is more than the {MAX_FIELD_SCENES} field-scenes one call signs, so {max_scenes} scenes were read; send fewer fields for more scenes",
                zones.len()
            )),
            "scene_max_cloud_pct": CANDIDATE_MAX_CLOUD,
            "epsg": epsg,
            "min_clear_fraction": min_clear,
            "min_support_px": min_support,
            "inner_buffer_m": buffer_m,
        },
        // The window's north-west corner in the CRS: with width, height and
        // the step it fixes every pixel and every block quad, so the map
        // re-derives from the record.
        "grid": {"width": w, "height": h, "native_m": native_m, "epsg": epsg, "blocks_per_side": blocks,
                 "x0": wx0, "y0": wy0, "origin": "north-west corner of the window, in the scene CRS"},
        "rows": rows,
        "excluded": excluded,
        "trend": trend,
        "anomaly": anomaly,
        "fields": fields_block,
        "sources": sources,
    });
    let pass = if landsat {
        "Landsat 8 or 9 overpass"
    } else {
        "Sentinel-2 overpass"
    };
    let mut record = with_pooled(
        record,
        pooled.map(|p| p.block(index.key, pass, native_m, buffer_m, min_clear, min_support)),
    );
    if let (Some(o), Some((lo, hi))) = (record.as_object_mut(), canopy) {
        let date = |d: i64| {
            let (y, m, dd) = crate::civil_from_days(d);
            format!("{y:04}-{m:02}-{dd:02}")
        };
        o.insert("canopy_loss".into(), json!({
            "method": crate::canopy_loss::KEY,
            "registered_from": {"lab_method": crate::canopy_loss::LAB_KEY,
                                "source_blake3": crate::canopy_loss::LAB_SOURCE_BLAKE3,
                                "status": "replicated under the methods lab's rule v2 (exploratory): pooled MCC +0.153 over the registry's NDVI-drop rule, 95% interval +0.092 to +0.214, I² 59%, six disjoint sets of forests, against Hansen's loss year",
                                "record": "docs/research/canopy-loss-2026-10.md, section 5.22"},
            "window": [date(lo), date(hi)],
            "rule": crate::canopy_loss::RULE,
            "read": "each field's median NBR per scene, after the scene check; a suspect scene is left out. Each field states dates_judged: loss is false only when the rule judged at least one date, and null when the series was too thin to judge any",
            "limits": "Validated at 400 m cells against Hansen's annual loss year, which maps loss from Landsat. At 240 m it found fewer small clearings beyond chance than the memory detectors. A date near the end of the window has too few later passes to be judged",
        }));
    }
    if let (Some(o), Some(left_out)) = (record.as_object_mut(), left_out) {
        o.insert("sensor".into(), json!(sensor.key()));
        if let Some(sel) = o.get_mut("selection").and_then(|v| v.as_object_mut()) {
            sel.insert("platforms".into(), json!(["landsat-8", "landsat-9"]));
            sel.insert("left_out".into(), left_out);
            sel.insert(
                "left_out_why".into(),
                json!("counts are catalogue items in the window under the scene-cloud ceiling, before one scene per date is kept. Landsat 7: its scan-line corrector failed on 2003-05-31, so every later scene has stripes with no data, about 22% of each scene per USGS. Tier 2: short of the criteria USGS sets Tier 1 by for time-series use, among them geometry within 12 m RMSE. Other platforms: Landsat 4 and 5 carry TM, another instrument, not cross-calibrated here"),
            );
        }
    }
    let signed_at = emem_storage::server::iso8601_now();
    let centre_cell = emem_codec::geo::cell64_from_latlng(centre_lat, centre_lng);
    let first_slot = kept_days.first().copied().unwrap_or(start_day).max(0) as u64;
    let last_slot = kept_days.last().copied().unwrap_or(end_day).max(0) as u64;
    let fact = DerivativeFact {
        cell: centre_cell.clone(),
        band: "field.series".to_string(),
        tslot_window: [first_slot, last_slot],
        op: "index_series".to_string(),
        parents: vec![],
        value: json_to_cbor(&record),
        confidence: 1.0,
        derivation: Derivation {
            fn_key: fn_key.to_string(),
            args: None,
        },
        schema_cid: s.manifests.schema_cid.clone(),
        signer: s.identity.pubkey,
        signed_at: signed_at.clone(),
    };
    let att = emem_fact::Attestation::build_and_sign_v1(
        vec![Fact::Derivative(fact)],
        vec![],
        s.manifests.registry_cid.clone(),
        s.manifests.schema_cid.clone(),
        &s.identity.signing,
        s.identity.epoch,
        signed_at,
        None,
    )
    .map_err(|e| upstream_error(format!("series attestation: {e}")))?;
    let cids = s
        .storage
        .put_attestation_detached(&att)
        .await
        .map_err(ApiError::from)?;
    let derivation_cid = cids
        .first()
        .map(|c| c.as_str().to_string())
        .ok_or_else(|| upstream_error("store returned no cid for the series".into()))?;
    let receipt = s.sign_receipt_field(
        "emem.field_series",
        vec![centre_cell.clone()],
        vec![FactCid::new(derivation_cid.clone())],
        false,
        started,
        FieldBinding {
            aoi_cid: aoi_id.clone(),
            derivation_cid: derivation_cid.clone(),
        },
    );
    let mut out = json!({
        "schema": "emem.field_series.v1",
        "algorithm_key": fn_key,
        "index": index.key,
        "estimand": record["estimand"],
        "window": record["window"],
        "columns": ["date", "median", "p10", "p25", "p75", "p90", "mean", "std", "clear_fraction", "n_clear"],
        "rows": record["rows"],
        "excluded": record["excluded"],
        "trend": record["trend"],
        "anomaly": record["anomaly"],
        "change_map": change_map,
        "blocks": {
            "per_side": blocks,
            "order": "row-major from the north-west block; each row's block_medians follows this order",
            "quads": quads,
            "rule": "a block's median counts when at least half of its in-area pixels are clear",
        },
        "selection": record["selection"],
        "polygon_cid": record["polygon_cid"],
        "fields": record["fields"],
        "cautions": cautions,
        "derivation_cid": derivation_cid,
        "token": format!("emem:fact:{centre_cell}:{derivation_cid}"),
        "reproducibility": "every scene id, asset and mask is pinned in the signed record (resolve the token for it); re-reading those scenes with the stated formula, mask, quantile rule and selection gives the same rows",
        "receipt": receipt,
        "cache": {
            "hit": false,
            "computed_at": emem_storage::server::iso8601_now(),
            "ttl_s": cache_ttl_secs(),
            "_means": "a repeat of this exact request inside ttl_s returns this same signed series; a scene acquired since computed_at appears after it expires",
        },
    });
    if let (true, Some(o)) = (landsat, out.as_object_mut()) {
        o.insert("sensor".into(), json!(sensor.key()));
    }
    if let (Some(o), Some(c)) = (out.as_object_mut(), record.get("canopy_loss")) {
        o.insert("canopy_loss".into(), c.clone());
    }
    if let (Some(o), Some(p)) = (out.as_object_mut(), record.get("pooled")) {
        o.insert("pooled".into(), p.clone());
    }
    cache_put(cache_key, out.clone());
    Ok(out)
}

/// Sentinel-1 indices: VV or VH backscatter in dB, or VH minus VV in dB.
const RADAR_INDICES: [&str; 3] = ["vv", "vh", "vh_vv"];
const RADAR_FN_KEY: &str = "s1_rtc_series@1";
/// A scene read Planetary Computer refused even after a fresh token: an
/// access failure, not a missing pass. Excluding it would look like a gap in
/// the data.
pub(crate) fn scene_read_is_refusal(err: &str) -> bool {
    emem_fetch::stac::is_sas_refusal(err)
        || err.contains("refused twice")
        || err.contains("status 429")
}

/// Speckle on a uniform area is gamma-distributed at 4.4 looks, and exceeds
/// 4.12 times its median once in 10,000 pixels (+6.15 dB). A pixel past that
/// is a point target (a roof, a pump house, a metal fence), not the field.
const BRIGHT_FACTOR: f64 = 4.12;

/// The point-target cut for one channel over some pixels, in linear power.
fn bright_cut(v: &[f64], px: impl Iterator<Item = usize>) -> f64 {
    let mut x: Vec<f64> = px
        .filter_map(|p| v.get(p).copied())
        .filter(|x| x.is_finite() && *x > 0.0)
        .collect();
    if x.is_empty() {
        return f64::INFINITY;
    }
    let k = x.len() / 2;
    let (_, m, _) = x.select_nth_unstable_by(k, |a, b| a.total_cmp(b));
    *m * BRIGHT_FACTOR
}

/// Sentinel-1 IW's noise-equivalent sigma0 is specified at -22 dB or
/// better. Below it a pixel is mostly instrument noise: "dark", not a level.
const NESZ_DB: f64 = -22.0;

/// Sentinel-1 catalogue items fetched per series, newest first.
const RADAR_CANDIDATE_LIMIT: usize = 400;

/// Between-scene scatter of a median of per-pixel dB over `n` pixels of a
/// uniform area, in dB: about 1 dB at 30 pixels. Per-pixel dB under 4.4-look
/// speckle has a std of 2.19 dB (10 / ln 10 times the root of the trigamma
/// function at 4.4); neighbouring pixels share speckle (20 m resolution on
/// 10 m spacing), so `n` pixels are about `n / 4` independent looks; and a
/// median's std is sqrt(pi / 2) times a mean's.
fn speckle_scatter_db(n: usize) -> f64 {
    (std::f64::consts::PI / 2.0).sqrt() * 2.19 / (n.max(1) as f64 / 4.0).sqrt()
}

/// One Sentinel-1 scene on the series lattice: both channels in linear
/// gamma-naught, and the index read from them.
struct RadarScene<'a> {
    index: &'a str,
    vv: &'a [f64],
    vh: &'a [f64],
}

impl RadarScene<'_> {
    /// A pixel's linear reading of the channels the index uses, and whether
    /// it is a point target: brighter than `cut` in a channel the index
    /// reads.
    fn pixel(&self, p: usize, cut: (f64, f64)) -> Option<(f64, f64, bool)> {
        let (uses_vv, uses_vh) = (self.index != "vh", self.index != "vv");
        let lin = |v: &[f64]| v.get(p).copied().filter(|x| x.is_finite() && *x > 0.0);
        let a = if uses_vv { lin(self.vv)? } else { 0.0 };
        let c = if uses_vh { lin(self.vh)? } else { 0.0 };
        Some((a, c, (uses_vv && a > cut.0) || (uses_vh && c > cut.1)))
    }

    /// The index at a pixel, in dB, from its linear VV and VH.
    fn db(&self, a: f64, c: f64) -> f32 {
        (10.0
            * match self.index {
                "vv" => a.log10(),
                "vh" => c.log10(),
                _ => (c / a).log10(),
            }) as f32
    }

    /// Both channels' point-target cuts against these pixels' median.
    fn cut(&self, px: impl Iterator<Item = usize> + Clone) -> (f64, f64) {
        (bright_cut(self.vv, px.clone()), bright_cut(self.vh, px))
    }

    /// Each map block's value: the median of per-pixel dB over the block's
    /// valid pixels, the same statistic as the scene's `median`. Point
    /// targets are cut against the block's own median power, as a field's
    /// are, so a block of roofs reads as roofs rather than as what is left
    /// between them. A block counts when at least half of its pixels hold a
    /// reading; a point target counts as read, as in `valid_fraction`.
    fn block_medians(&self, block_px: &[Vec<usize>]) -> Vec<Option<f64>> {
        block_px
            .iter()
            .map(|px| {
                let cut = self.cut(px.iter().copied());
                let mut read = 0usize;
                let mut v: Vec<f32> = Vec::with_capacity(px.len());
                for (a, c, bright) in px.iter().filter_map(|p| self.pixel(*p, cut)) {
                    read += 1;
                    if !bright {
                        v.push(self.db(a, c));
                    }
                }
                if v.is_empty() || read * 2 < px.len() {
                    return None;
                }
                v.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                Some(quantile(&v, 0.5))
            })
            .collect()
    }
}

/// A Sentinel-1 series over the area: one relative orbit, each scene's
/// gamma-naught backscatter (RTC, Planetary Computer) in dB, summarised over
/// the area's pixels like the optical series. One orbit because two tracks
/// see a field at two incidence angles, and a series that mixes them shows
/// the geometry change as a change in the field. Radar sees through the
/// monsoon cloud that empties a kharif optical series, which is why it is
/// here.
async fn radar_series(
    req: FieldSeriesReq,
    aoi: Aoi,
    zones: Vec<Zone>,
    index_key: String,
    s: &AppState,
    started: Instant,
) -> Result<JsonValue, ApiError> {
    let b = &aoi.bbox;
    let (sy, sm, sd) = parse_ymd(&req.start_date)
        .ok_or_else(|| bad_request(format!("start_date `{}` is not YYYY-MM-DD", req.start_date)))?;
    let (ey, em, ed) = parse_ymd(&req.end_date)
        .ok_or_else(|| bad_request(format!("end_date `{}` is not YYYY-MM-DD", req.end_date)))?;
    let (start_day, end_day) = (
        crate::days_from_civil(sy, sm, sd),
        crate::days_from_civil(ey, em, ed),
    );
    if start_day > end_day || end_day - start_day > MAX_WINDOW_DAYS {
        return Err(bad_request(format!(
            "the window must run forward and span at most {MAX_WINDOW_DAYS} days"
        )));
    }
    let max_scenes = req
        .max_scenes
        .unwrap_or(DEFAULT_SCENES)
        .clamp(3, MAX_SCENES);
    let buffer_m = req.inner_buffer_m.unwrap_or(0.0).clamp(0.0, 60.0);
    let min_support = req
        .min_support_px
        .unwrap_or(MIN_SUPPORT_PX)
        .clamp(4, MIN_SUPPORT_PX);
    let min_valid = req.min_clear_fraction.unwrap_or(0.4).clamp(0.05, 1.0);
    // The map, the change map and the anomaly are for an area answer. A
    // `fields` answer keeps the shape its readers parse, and its window is
    // the fields' joint box, which nobody asked to map.
    let map = zones.is_empty();
    let blocks = blocks_per_side(req.blocks);
    let cache_key = serde_json::to_string(&with_memory(json!({
        "radar": index_key, "bbox": [b.min_lat, b.min_lng, b.max_lat, b.max_lng], "rings": aoi.rings,
        "start": req.start_date, "end": req.end_date, "max_scenes": max_scenes, "orbit": req.orbit,
        "buffer_m": buffer_m, "min_support": min_support, "min_valid": min_valid, "blocks": blocks,
        "fields": zones.iter().map(|z| (&z.id, &z.polygon_cid)).collect::<Vec<_>>(),
    }), req.memory))
    .unwrap_or_default();
    if let Some(hit) = cache_hit(&cache_key) {
        return Ok(hit);
    }
    let gate = inflight_gate(&cache_key);
    let _held = gate.lock().await;
    if let Some(hit) = cache_hit(&cache_key) {
        return Ok(hit);
    }

    let cli = crate::s2_http_client();
    let (found, search_capped) = emem_fetch::stac::search_bbox_at(
        &cli,
        emem_fetch::stac::STAC_MPC_V1,
        "sentinel-1-rtc",
        [b.min_lng, b.min_lat, b.max_lng, b.max_lat],
        &format!("{}T00:00:00Z/{}T23:59:59Z", req.start_date, req.end_date),
        None,
        RADAR_CANDIDATE_LIMIT,
    )
    .await
    .map_err(|e| upstream_error(format!("sentinel-1 search: {e}")))?;
    let has_pols = |it: &&emem_fetch::stac::StacItem| {
        (it.assets.contains_key("vv") || it.assets.contains_key("VV"))
            && (it.assets.contains_key("vh") || it.assets.contains_key("VH"))
    };
    let usable: Vec<&emem_fetch::stac::StacItem> = found.iter().filter(has_pols).collect();
    let mut by_orbit: std::collections::BTreeMap<u64, usize> = Default::default();
    for it in &usable {
        if let Some(o) = it.relative_orbit {
            *by_orbit.entry(o).or_default() += 1;
        }
    }
    let orbit = match req.orbit {
        Some(o) => o,
        None => by_orbit
            .iter()
            .max_by(|a, b| a.1.cmp(b.1).then(b.0.cmp(a.0)))
            .map(|(o, _)| *o)
            .ok_or_else(|| {
                upstream_error("no Sentinel-1 RTC scene with VV and VH and a relative orbit covers this area in the window".into())
            })?,
    };
    // One scene per date on the orbit, oldest first.
    let mut on_orbit: Vec<&emem_fetch::stac::StacItem> = usable
        .into_iter()
        .filter(|it| it.relative_orbit == Some(orbit))
        .collect();
    on_orbit.sort_by(|a, b| a.datetime.cmp(&b.datetime));
    on_orbit.dedup_by(|a, b| a.datetime.get(..10) == b.datetime.get(..10));
    if on_orbit.is_empty() {
        return Err(bad_request(format!(
            "relative orbit {orbit} has no scene over this area in the window; orbits seen: {by_orbit:?}"
        )));
    }
    let mut chosen = spread(on_orbit.len(), max_scenes);
    // On one orbit every pass has the same geometry, so the partner is the
    // pass nearest in season, where the optical series takes the clearest.
    let same_season = if map {
        same_season_partners(&on_orbit, &chosen, |_, gap| gap as f64)
    } else {
        Vec::new()
    };
    for i in &same_season {
        if !chosen.contains(i) {
            chosen.push(*i);
        }
    }
    chosen.sort_unstable();
    let picked: Vec<&emem_fetch::stac::StacItem> = chosen.iter().map(|i| on_orbit[*i]).collect();
    let sas = emem_fetch::stac::mpc_sas_token(&cli, "sentinel-1-rtc")
        .await
        .map_err(|e| upstream_error(format!("planetary computer sas: {e}")))?;
    let signed = |raw: &str| format!("{raw}{}{sas}", if raw.contains('?') { '&' } else { '?' });
    let asset = |it: &emem_fetch::stac::StacItem, k: &str| {
        it.assets
            .get(k)
            .or_else(|| it.assets.get(&k.to_uppercase()))
            .cloned()
    };

    // The lattice, from the newest picked scene.
    let anchor = *picked
        .last()
        .ok_or_else(|| upstream_error("no scene picked".into()))?;
    let epsg = anchor
        .epsg
        .ok_or_else(|| upstream_error("scene has no proj:epsg".into()))?;
    let anchor_url = signed(&asset(anchor, "vv").unwrap_or_default());
    let prof = emem_fetch::cog::open_profile(&cli, &anchor_url)
        .await
        .map_err(|e| upstream_error(format!("open anchor COG: {e}")))?;
    let native_m = prof.pixel_scale.0.abs();
    let to_utm = |lat: f64, lng: f64| {
        emem_fetch::proj::latlng_to_utm_with_epsg(lat, lng, epsg)
            .ok_or_else(|| upstream_error(format!("epsg {epsg} is not a UTM code")))
    };
    let (centre_lat, centre_lng) = ((b.min_lat + b.max_lat) / 2.0, (b.min_lng + b.max_lng) / 2.0);
    let utm_c = to_utm(centre_lat, centre_lng)?;
    let utm_min = to_utm(b.min_lat, b.min_lng)?;
    let utm_max = to_utm(b.max_lat, b.max_lng)?;
    let win = read_window(b, &aoi.rings, &zones, epsg, native_m, |cx, cy, w, h| {
        let (cc, cr) = prof.world_to_pixel(cx, cy);
        prof.pixel_to_world(cc - (w as i64) / 2, cr - (h as i64) / 2)
    })?;
    // Every read below is centred on `utm_c`, so it is the window's centre.
    let utm_c = emem_fetch::proj::UtmCoord {
        easting: win.cx,
        northing: win.cy,
        ..utm_c
    };
    let (w, h, wx0, wy0) = (win.w, win.h, win.x0, win.y0);
    if w > MAX_SIDE_PX || h > MAX_SIDE_PX {
        return Err(bad_request(format!(
            "the area is {w}x{h} px at {native_m} m; the cap is {MAX_SIDE_PX} per side. Shrink it or split it."
        )));
    }
    let rings_utm: Vec<Vec<[f64; 2]>> = aoi
        .rings
        .iter()
        .map(|ring| {
            ring.iter()
                .filter_map(|[lng, lat]| {
                    emem_fetch::proj::latlng_to_utm_with_epsg(*lat, *lng, epsg)
                        .map(|u| [u.easting, u.northing])
                })
                .collect()
        })
        .collect();
    let (x0, x1) = (
        utm_min.easting.min(utm_max.easting),
        utm_min.easting.max(utm_max.easting),
    );
    let (y0, y1) = (
        utm_min.northing.min(utm_max.northing),
        utm_min.northing.max(utm_max.northing),
    );
    let edge_rings = if rings_utm.is_empty() {
        vec![vec![[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]
    } else {
        rings_utm.clone()
    };
    let mut inside = vec![false; (w * h) as usize];
    for r in 0..h {
        for c in 0..w {
            let (x, y) = (
                wx0 + (c as f64 + 0.5) * native_m,
                wy0 - (r as f64 + 0.5) * native_m,
            );
            let within = if rings_utm.is_empty() {
                x >= x0 && x <= x1 && y >= y0 && y <= y1
            } else {
                in_polygon(x, y, &rings_utm)
            };
            inside[(r * w + c) as usize] =
                within && (buffer_m <= 0.0 || distance_to_edge(x, y, &edge_rings) >= buffer_m);
        }
    }
    let n_inside = inside.iter().filter(|v| **v).count();
    if n_inside < min_support {
        return Err(too_few_pixels(n_inside, native_m, buffer_m, min_support));
    }
    let lattice = Lattice {
        epsg,
        x0: wx0,
        y0: wy0,
        step: native_m,
        w,
        h,
    };
    let (zone_px, fields_skipped) = zone_pixels(&zones, &lattice, buffer_m, min_support);
    let mut fields_acc = FieldsAcc::new(zones.len());
    fields_acc.memory = req.memory == Some(true);
    fields_acc.extra_cols = &[
        "mean",
        "se_db",
        "pixel_enl",
        "platform",
        "orbit",
        "orbit_state",
    ];
    let (quads, block_px) = if map {
        let mut px: Vec<Vec<usize>> = vec![Vec::new(); (blocks * blocks) as usize];
        for (p, _) in inside.iter().enumerate().filter(|(_, v)| **v) {
            let (r, c) = ((p / w as usize) as u32, (p % w as usize) as u32);
            px[block_index(r, c, w, h, blocks)].push(p);
        }
        (block_quads(&lattice, blocks), px)
    } else {
        (Vec::new(), Vec::new())
    };

    let mut rows: Vec<JsonValue> = Vec::new();
    let mut excluded: Vec<JsonValue> = Vec::new();
    let mut sources: Vec<JsonValue> = Vec::new();
    let (mut kept_days, mut kept_medians) = (Vec::new(), Vec::new());
    let (mut kept_blocks, mut kept_dates): (Vec<Vec<Option<f64>>>, Vec<JsonValue>) =
        (Vec::new(), Vec::new());
    let mut platforms: std::collections::BTreeSet<String> = Default::default();
    let mut dark_scenes = 0usize;
    for it in &picked {
        let date = it.datetime.get(..10).unwrap_or("").to_string();
        if it.epsg != Some(epsg) {
            excluded.push(json!({"date": date, "scene": it.id, "reason": format!("scene is in EPSG {:?}, the series lattice in {epsg}", it.epsg)}));
            continue;
        }
        // The token is taken per scene, not once for the run: a long series
        // outlives a token, and a refused token is refreshed once.
        let read = |k: &'static str| {
            let raw = asset(it, k);
            let cli = &cli;
            async move {
                let raw = raw.ok_or_else(|| format!("no {k} asset"))?;
                let raw = raw.as_str();
                emem_fetch::stac::with_mpc_sas(cli, "sentinel-1-rtc", |sas| async move {
                    let sep = if raw.contains('?') { '&' } else { '?' };
                    let url = format!("{raw}{sep}{sas}");
                    let p = emem_fetch::cog::open_profile(cli, &url)
                        .await
                        .map_err(|e| e.to_string())?;
                    emem_fetch::cog::sample_window(
                        cli,
                        &url,
                        &p,
                        utm_c.easting,
                        utm_c.northing,
                        w,
                        h,
                    )
                    .await
                    .map_err(|e| e.to_string())
                })
                .await
            }
        };
        let (vv, vh) = futures_util::future::join(read("vv"), read("vh")).await;
        let (vv, vh) = match (vv, vh) {
            (Ok(vv), Ok(vh)) => (vv, vh),
            (vv, vh) => {
                let errs: Vec<String> = [vv.err(), vh.err()].into_iter().flatten().collect();
                if let Some(e) = errs.iter().find(|e| scene_read_is_refusal(e)) {
                    return Err(upstream_error(format!(
                        "planetary computer refused the read of {} ({date}): {e}; \
                         the series stops here rather than skip the pass",
                        it.id
                    )));
                }
                excluded.push(json!({"date": date, "scene": it.id, "reason": "unreadable: a polarisation could not be read on this lattice"}));
                continue;
            }
        };
        let scene = RadarScene {
            index: &index_key,
            vv: &vv,
            vh: &vh,
        };
        let inside_px = || {
            inside
                .iter()
                .enumerate()
                .filter(|(_, v)| **v)
                .map(|(p, _)| p)
        };
        let cut_w = scene.cut(inside_px());
        if let Some((y, m, d)) = parse_ymd(&date) {
            let day = crate::days_from_civil(y, m, d);
            for (zi, px) in zone_px.iter().enumerate().filter(|(_, px)| !px.is_empty()) {
                // Each field against its own median: a bright field is not a
                // point target because its neighbours are darker.
                let cut = scene.cut(px.iter().copied());
                let mut zv: Vec<f32> = Vec::with_capacity(px.len());
                let (mut a1, mut a2, mut c1, mut c2) = (0.0, 0.0, 0.0, 0.0);
                for (a, c, _) in px
                    .iter()
                    .filter_map(|p| scene.pixel(*p, cut))
                    .filter(|(_, _, bright)| !bright)
                {
                    zv.push(scene.db(a, c));
                    (a1, a2, c1, c2) = (a1 + a, a2 + a * a, c1 + c, c2 + c * c);
                }
                let (m, se, enl) = power_stats(&index_key, zv.len(), (a1, a2), (c1, c2));
                let extra = [
                    m.map(round6).unwrap_or(JsonValue::Null),
                    se.map(round6).unwrap_or(JsonValue::Null),
                    enl.map(round6).unwrap_or(JsonValue::Null),
                    json!(it.platform.as_deref().map(str::to_ascii_lowercase)),
                    json!(orbit),
                    json!(it.orbit_state),
                ];
                fields_acc.add(
                    zi,
                    &zones[zi].id,
                    &date,
                    day,
                    &mut zv,
                    px.len(),
                    min_valid,
                    min_support,
                    &extra,
                );
            }
        }
        // Speckle is multiplicative, so the area's backscatter is the mean of
        // power, and its log is taken last: under 4.4-look speckle a mean of
        // decibels reads 0.51 dB low (2.5 dB at one look), and a median 0.34 dB
        // low. The ratio index is the ratio of the two means for the same reason.
        // A point target is cut first: one bright roof decides a mean of power.
        let mut vals: Vec<f32> = Vec::new();
        let (mut sa, mut sa2, mut sc, mut sc2, mut dark, mut bright) =
            (0.0f64, 0.0f64, 0.0f64, 0.0f64, 0usize, 0usize);
        for p in inside_px() {
            let Some((a, c, is_bright)) = scene.pixel(p, cut_w) else {
                continue;
            };
            if is_bright {
                bright += 1;
                continue;
            }
            vals.push(scene.db(a, c));
            sa += a;
            sa2 += a * a;
            sc += c;
            sc2 += c * c;
            // The darker channel decides what sits at the noise floor.
            let probe = if index_key == "vv" { a } else { c };
            if 10.0 * probe.log10() < NESZ_DB {
                dark += 1;
            }
        }
        let nl = vals.len();
        let valid_fraction = (nl + bright) as f64 / n_inside as f64;
        let nlf = nl.max(1) as f64;
        let (mean_db, se, pixel_enl) = power_stats(&index_key, nl, (sa, sa2), (sc, sc2));
        let below_nesz = dark as f64 / nlf;
        if vals.len() < min_support || valid_fraction < min_valid {
            excluded.push(json!({"date": date, "scene": it.id, "valid_fraction": round6(valid_fraction),
                "reason": format!("{} valid pixels of {n_inside}: under the floor of {min_support} pixels or the {min_valid} share", vals.len())}));
            continue;
        }
        vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let n = vals.len() as f64;
        let mean_of_db = vals.iter().map(|v| *v as f64).sum::<f64>() / n;
        let std = (vals
            .iter()
            .map(|v| (*v as f64 - mean_of_db).powi(2))
            .sum::<f64>()
            / (n - 1.0).max(1.0))
        .sqrt();
        let median = quantile(&vals, 0.5);
        if let Some(p) = &it.platform {
            platforms.insert(p.to_ascii_lowercase());
        }
        if below_nesz >= 0.5 {
            dark_scenes += 1;
        }
        let mut row = json!({
            "date": date, "scene": it.id, "platform": it.platform.as_deref().map(str::to_ascii_lowercase), "orbit": orbit, "orbit_state": it.orbit_state,
            "median": round6(median), "p10": round6(quantile(&vals, 0.1)), "p25": round6(quantile(&vals, 0.25)),
            "p75": round6(quantile(&vals, 0.75)), "p90": round6(quantile(&vals, 0.9)),
            "mean": mean_db.map(round6), "se_db": se.map(round6), "std": round6(std),
            "pixel_enl": pixel_enl.map(round6), "below_nesz_share": round6(below_nesz),
            "bright_rejected": bright,
            "n_valid": vals.len(), "valid_fraction": round6(valid_fraction),
        });
        let block_medians = if map {
            scene.block_medians(&block_px)
        } else {
            Vec::new()
        };
        if let (true, Some(o)) = (map, row.as_object_mut()) {
            o.insert(
                "block_medians".into(),
                json!(block_medians
                    .iter()
                    .map(|m| m.map(round6).unwrap_or(JsonValue::Null))
                    .collect::<Vec<_>>()),
            );
        }
        rows.push(row);
        if let Some((y, m, d)) = parse_ymd(&date) {
            kept_days.push(crate::days_from_civil(y, m, d));
            kept_medians.push(median);
            kept_blocks.push(block_medians);
            kept_dates.push(json!(date));
        }
        sources.push(
            json!({"scene": it.id, "date": date, "vv": asset(it, "vv"), "vh": asset(it, "vh")}),
        );
    }
    let trend = if rows.len() >= MIN_TREND_SCENES {
        let t: Vec<f64> = kept_days.iter().map(|d| *d as f64 / 365.25).collect();
        theil_sen_kendall(&t, &kept_medians).map(|(slope, _i, s_, z, p)| {
            let mut tr = json!({"method": "Theil-Sen slope of the per-scene median (dB per year); Kendall S, two-sided, its variance corrected for autocorrelation (Hamed and Rao 1998)",
                   "slope_per_year": round6(slope), "kendall_s": s_, "z": round6(z),
                   "n": rows.len(), "seasonal_cycle_removed": false});
            let tail = trend_p_fields(&t, p, hamed_rao_inflation(&t, &kept_medians, slope));
            for (k, v) in tail.as_object().into_iter().flatten() {
                tr[k] = v.clone();
            }
            tr
        })
    } else {
        None
    };
    let (unit, quantity, operator) = match index_key.as_str() {
        "vv" => ("dB", "VV backscatter of the area", "10 log10(gamma0_VV)"),
        "vh" => ("dB", "VH backscatter of the area", "10 log10(gamma0_VH)"),
        _ => (
            "dB",
            "VH minus VV of the area (the cross-polarisation ratio)",
            "10 log10(gamma0_VH) - 10 log10(gamma0_VV)",
        ),
    };
    let aoi_id = aoi_cid(b)?;
    let polygon_cid_v = if aoi.rings.is_empty() {
        JsonValue::Null
    } else {
        polygon_cid(&json!({"type": "Polygon", "coordinates": aoi.rings}))
            .map(JsonValue::String)
            .unwrap_or(JsonValue::Null)
    };
    let mut estimand = json!({
        "quantity": format!("{quantity}, per Sentinel-1 overpass on one relative orbit"),
        "operator": operator,
        "source": "Sentinel-1 RTC (radiometrically terrain corrected gamma-naught), Microsoft Planetary Computer sentinel-1-rtc",
        "support": format!("{native_m} m pixels whose centre lies {}inside the area ({n_inside} pixels); each scene read on its own grid, centred on the area, so pixels align within one pixel",
            if buffer_m > 0.0 { format!("at least {buffer_m} m ") } else { String::new() }),
        "statistic": "per scene, over valid pixels (positive, finite backscatter; the product's -32768 no-data is dropped): `mean` is 10 log10 of the mean linear power (for vh_vv, of the ratio of the two channel means), the field's multilooked backscatter; `median` and nearest-rank p10/p25/p75/p90 are of per-pixel dB, robust to a bright scatterer in the field, and read about 0.34 dB under `mean` on a uniform field (the median of 4.4-look speckle), a constant offset that leaves a trend unchanged; `std` is the sample std of per-pixel dB; `se_db` is the standard error of `mean` from the pixels' scatter; `pixel_enl` is mean^2/variance of linear power across the pixels; `below_nesz_share` is the share of pixels under the -22 dB noise floor; `bright_rejected` counts point targets left out of every statistic (a pixel above 4.12x the area's median power in a channel the index reads, which 4.4-look speckle exceeds once in 10,000 pixels; in `fields` the cut is each field's own median). `valid_fraction` counts the rejected pixels as read. The trend is on `median`.",
        "upstream_processing": "Planetary Computer sentinel-1-rtc: GRD calibrated to gamma-naught, thermal noise removed, terrain flattened and terrain corrected on a DEM, 10 m, linear power, about 4.4 looks a pixel. No speckle filter is applied here or upstream: averaging over the area's pixels is the multilook, and a filter would mix pixels across the field edge.",
        "unit": unit,
        "known_bias": "speckle: `se_db` understates the scatter by up to about 2x, because neighbouring pixels share speckle; values under the -22 dB noise floor (open water, smooth bare soil) read as dark, not as a level; the product carries no layover or shadow mask, so on a slope facing toward or away from the sensor a field can read bright (layover) or empty (shadow); rain or dew at the overpass raises VV over bare soil and canopy, and wind roughens open water; wet soil and standing water lower VV, and a closing canopy raises VH; the RTC pixels can sit 10 m or more from the Sentinel-2 position of the same ground, by relative orbit and place (10 to 23 m measured in December 2025 on the Ganga near Hapur, against Sentinel-2 river edges), and the shift can differ between surfaces in one scene (on the Narmada in October to November 2026, on one descending orbit, about 17 to 21 m east on the water and 5 to 9 m east on the land within 100 m of it), so a field's edge pixels can belong to its neighbour: an inner_buffer_m of 20 m or more keeps them out, and one orbit per series keeps the offset constant",
    });
    let block_rule = "per scene, a block's value is the median of per-pixel dB over its valid pixels, the statistic of `median`. Point targets are cut against the block's own median power, as a field's are in `fields`. A block counts when at least half of its in-area pixels hold a reading, a cut point target counting as read";
    let selection_rule = "scenes with VV and VH on one relative orbit (the caller's, or the one with the most scenes), one per date, then up to max_scenes evenly spaced in time keeping both ends";
    let window_days = end_day - start_day;
    let anomaly = if map {
        same_season_anomaly(&kept_days, &kept_medians).map(|(latest, base, n)| {
            json!({
                "method": format!("latest scene's median (of per-pixel dB) minus the median of earlier years' scene medians on the same relative orbit within {SEASON_HALF_WIDTH_DAYS} days of its day of year"),
                "unit": "dB",
                "orbit": orbit,
                "latest": round6(latest),
                "same_season_baseline": round6(base),
                "anomaly": round6(latest - base),
                "baseline_n": n,
            })
        })
    } else {
        None
    };
    if map {
        estimand["block_statistic"] = json!(block_rule);
    }
    let mut record = json!({
        "schema": "emem.field_series.v1", "fn_key": RADAR_FN_KEY,
        "aoi": {"bbox": {"min_lat": b.min_lat, "min_lng": b.min_lng, "max_lat": b.max_lat, "max_lng": b.max_lng},
                "polygon": if aoi.rings.is_empty() { JsonValue::Null } else { json!(aoi.rings) }},
        "aoi_cid": aoi_id, "polygon_cid": polygon_cid_v, "index": index_key, "estimand": estimand,
        "window": {"start": req.start_date, "end": req.end_date, "days": window_days},
        "selection": {
            "rule": selection_rule,
            "orbit": orbit, "orbits_seen": by_orbit, "max_scenes": max_scenes, "epsg": epsg,
            "min_valid_share": min_valid, "min_support_px": min_support, "inner_buffer_m": buffer_m,
        },
        "grid": {"width": w, "height": h, "native_m": native_m, "epsg": epsg, "x0": wx0, "y0": wy0},
        "rows": rows, "excluded": excluded, "trend": trend, "sources": sources,
        "fields": fields_acc.block(
            &zones,
            &zone_px,
            fields_skipped,
            ["n_valid", "valid_fraction"],
            "each field's pixels are the window pixels whose centre lies inside it (and inner_buffer_m inside its edge); a field's scene counts when it meets min_valid_share and min_support_px on its own pixels, whatever the window's share",
            false,
        ),
    });
    if map {
        record["anomaly"] = json!(anomaly);
        record["grid"]["blocks_per_side"] = json!(blocks);
        record["selection"]["rule"] = json!(format!(
            "{selection_rule}, plus for the newest the scene on that orbit nearest its day of year, within {SEASON_HALF_WIDTH_DAYS} days, in each of up to three earlier years"
        ));
        record["selection"]["same_season_added"] = json!(same_season.len());
    }
    let signed_at = emem_storage::server::iso8601_now();
    let centre_cell = emem_codec::geo::cell64_from_latlng(centre_lat, centre_lng);
    let fact = DerivativeFact {
        cell: centre_cell.clone(),
        band: "field.series".to_string(),
        tslot_window: [
            kept_days.first().copied().unwrap_or(start_day).max(0) as u64,
            kept_days.last().copied().unwrap_or(end_day).max(0) as u64,
        ],
        op: "index_series".to_string(),
        parents: vec![],
        value: json_to_cbor(&record),
        confidence: 1.0,
        derivation: Derivation {
            fn_key: RADAR_FN_KEY.to_string(),
            args: None,
        },
        schema_cid: s.manifests.schema_cid.clone(),
        signer: s.identity.pubkey,
        signed_at: signed_at.clone(),
    };
    let att = emem_fact::Attestation::build_and_sign_v1(
        vec![Fact::Derivative(fact)],
        vec![],
        s.manifests.registry_cid.clone(),
        s.manifests.schema_cid.clone(),
        &s.identity.signing,
        s.identity.epoch,
        signed_at,
        None,
    )
    .map_err(|e| upstream_error(format!("series attestation: {e}")))?;
    let cids = s
        .storage
        .put_attestation_detached(&att)
        .await
        .map_err(ApiError::from)?;
    let derivation_cid = cids
        .first()
        .map(|c| c.as_str().to_string())
        .ok_or_else(|| upstream_error("store returned no cid for the series".into()))?;
    let receipt = s.sign_receipt_field(
        "emem.field_series",
        vec![centre_cell.clone()],
        vec![FactCid::new(derivation_cid.clone())],
        false,
        started,
        FieldBinding {
            aoi_cid: aoi_id.clone(),
            derivation_cid: derivation_cid.clone(),
        },
    );
    let mut cautions: Vec<String> = Vec::new();
    if let Some(c) = scene_clamp_caution(req.max_scenes, max_scenes) {
        cautions.push(c);
    }
    if by_orbit.len() > 1 {
        cautions.push(format!("{} orbits cover this area; this series reads orbit {orbit} only. Pass `orbit` to read another, and never join two orbits in one line.", by_orbit.len()));
    }
    if n_inside < 30 {
        cautions.push(format!("{n_inside} pixels: speckle leaves about 1 dB of scatter between scenes at this size, so read a change under 2 dB as noise."));
    }
    if platforms.len() > 1 {
        cautions.push(format!("the series mixes {}. Units of one mission are cross-calibrated to agree within a few tenths of a dB, not exactly; check `platform` before reading a small step at a platform change.", platforms.into_iter().collect::<Vec<_>>().join(" and ")));
    }
    if dark_scenes > 0 {
        cautions.push(format!("{dark_scenes} scene(s) have half or more of the area under the -22 dB noise floor (`below_nesz_share`). There the value says the surface is dark (water, or smooth bare soil), not how dark."));
    }
    if map && anomaly.is_none() && !rows.is_empty() {
        cautions.push(if window_days >= 365 {
            format!(
                "no same-season anomaly: no scene on orbit {orbit} from an earlier year within {SEASON_HALF_WIDTH_DAYS} days of the latest one's day of year was read and kept{}. The latest value has no like-for-like baseline.",
                if search_capped {
                    format!(", and the scene search stopped at its {RADAR_CANDIDATE_LIMIT}-item cap, newest first, so the window's earlier part may be unread")
                } else {
                    String::new()
                }
            )
        } else {
            format!("no same-season anomaly: the window is {window_days} days, so it holds no earlier year. Start it at least a year before the end to get one.")
        });
    }
    let change_map = if map {
        block_change_map(&kept_days, &kept_blocks, &kept_dates, &quads, &mut cautions).map(
            |mut cm| {
                cm["orbit"] = json!(orbit);
                cm["unit"] = json!("dB");
                cm
            },
        )
    } else {
        None
    };
    if let Some(n) = block_px.iter().map(Vec::len).filter(|n| *n > 0).min() {
        let scatter = speckle_scatter_db(n);
        if 2.0 * scatter >= 1.0 {
            cautions.push(format!(
                "the smallest map block holds {n} pixels: speckle alone moves a block's median by about {scatter:.1} dB between scenes at that size, so read a block change under {:.1} dB as noise. `blocks.n_px` gives every block's count, and fewer `blocks` per side make larger blocks.",
                2.0 * scatter
            ));
        }
    }
    let mut out = json!({
        "schema": "emem.field_series.v1", "algorithm_key": RADAR_FN_KEY, "index": index_key,
        "estimand": record["estimand"], "window": record["window"],
        "columns": ["date", "platform", "orbit", "mean", "se_db", "median", "p10", "p25", "p75", "p90", "std", "pixel_enl", "below_nesz_share", "n_valid", "valid_fraction"],
        "rows": record["rows"], "excluded": record["excluded"], "trend": record["trend"],
        "selection": record["selection"], "polygon_cid": record["polygon_cid"], "fields": record["fields"], "cautions": cautions,
        "derivation_cid": derivation_cid, "token": format!("emem:fact:{centre_cell}:{derivation_cid}"),
        "reproducibility": "every scene id, asset, orbit and the pixel rule are pinned in the signed record; re-reading those scenes gives the same rows",
        "receipt": receipt,
        "cache": {"hit": false, "computed_at": emem_storage::server::iso8601_now(), "ttl_s": cache_ttl_secs()},
    });
    if map {
        out["anomaly"] = record["anomaly"].clone();
        out["change_map"] = json!(change_map);
        out["blocks"] = json!({
            "per_side": blocks,
            "order": "row-major from the north-west block; each row's block_medians follows this order",
            "quads": quads,
            "n_px": block_px.iter().map(Vec::len).collect::<Vec<_>>(),
            "rule": block_rule,
        });
    }
    cache_put(cache_key, out.clone());
    Ok(out)
}

type SeriesCache = std::sync::Mutex<std::collections::HashMap<String, (JsonValue, u64)>>;

fn series_cache() -> &'static SeriesCache {
    static CACHE: std::sync::OnceLock<SeriesCache> = std::sync::OnceLock::new();
    CACHE.get_or_init(Default::default)
}

/// `EMEM_FIELD_SERIES_CACHE_SECS`, default six hours: a Sentinel-2 revisit is
/// about five days, so a series six hours old misses at most one overpass.
fn cache_ttl_secs() -> u64 {
    std::env::var("EMEM_FIELD_SERIES_CACHE_SECS")
        .ok()
        .and_then(|v| v.parse::<u64>().ok())
        .unwrap_or(6 * 3600)
        .min(86_400)
}

const SERIES_CACHE_CAP: usize = 256;

fn cache_hit(key: &str) -> Option<JsonValue> {
    let mut hit = cache_get(key)?;
    if let Some(c) = hit.get_mut("cache").and_then(|c| c.as_object_mut()) {
        c.insert("hit".into(), json!(true));
    }
    Some(hit)
}

type Gates =
    std::sync::Mutex<std::collections::HashMap<String, std::sync::Arc<tokio::sync::Mutex<()>>>>;

/// The per-request lock. Entries nobody holds are dropped as new ones are
/// made, so the map stays the size of what is in flight.
fn inflight_gate(key: &str) -> std::sync::Arc<tokio::sync::Mutex<()>> {
    static GATES: std::sync::OnceLock<Gates> = std::sync::OnceLock::new();
    let gates = GATES.get_or_init(Default::default);
    let Ok(mut map) = gates.lock() else {
        return std::sync::Arc::new(tokio::sync::Mutex::new(()));
    };
    map.retain(|_, g| std::sync::Arc::strong_count(g) > 1);
    map.entry(key.to_string()).or_default().clone()
}

fn cache_get(key: &str) -> Option<JsonValue> {
    let now = crate::now_unix_ms();
    let mut map = series_cache().lock().ok()?;
    match map.get(key) {
        Some((v, exp)) if now < *exp => Some(v.clone()),
        Some(_) => {
            map.remove(key);
            None
        }
        None => None,
    }
}

fn cache_put(key: String, value: JsonValue) {
    let ttl_ms = cache_ttl_secs() * 1000;
    if ttl_ms == 0 || key.is_empty() {
        return;
    }
    let now = crate::now_unix_ms();
    if let Ok(mut map) = series_cache().lock() {
        map.retain(|_, (_, exp)| *exp > now);
        if map.len() >= SERIES_CACHE_CAP {
            if let Some(oldest) = map
                .iter()
                .min_by_key(|(_, (_, e))| *e)
                .map(|(k, _)| k.clone())
            {
                map.remove(&oldest);
            }
        }
        map.insert(key, (value, now + ttl_ms));
    }
}

/// The MCP answer: what a model charts and cites, inside the host's ~24 KB
/// result budget. The map frames (per-row block medians, block quads) and the
/// change map's GeoJSON are the bulk and are for a renderer, so they stay on
/// the REST response, and the change map is summarised. `_projection` names
/// every cut and where it is whole.
pub(crate) fn mcp_projection(mut v: JsonValue) -> JsonValue {
    // Several areas: each area as one series would be, without its rows,
    // which `chart_rows` already carries once for all of them. Six areas'
    // rows twice over would not fit a host's 24 KB tool result.
    if v["schema"] == json!("emem.field_series_areas.v1") {
        // Per area, what a chart and its caption need. The rest (receipt,
        // grid, estimand, selection rules) is one token resolve away and is
        // identical in kind for every area; at 6 KB an area, six would not
        // fit. Measured 2026-10-11: two areas 13.7 KB before, about 4 KB after.
        const KEEP: [&str; 10] = [
            "id",
            "ok",
            "token",
            "derivation_cid",
            "index",
            "window",
            "trend",
            "anomaly",
            "change_summary",
            "cautions",
        ];
        if let Some(areas) = v["areas"].as_array_mut() {
            for a in areas.iter_mut() {
                if a["ok"] == json!(true) {
                    let p = mcp_projection(std::mem::take(a));
                    *a = JsonValue::Object(
                        KEEP.iter()
                            .filter_map(|k| p.get(*k).map(|x| ((*k).to_string(), x.clone())))
                            .collect(),
                    );
                }
            }
        }
        if let Some(o) = v.as_object_mut() {
            o.insert(
                "_projection".into(),
                json!({
                    "omitted_per_area": ["rows (in chart_rows)", "receipt", "change_grid", "estimand", "selection", "cache"],
                    "whole_at": "POST /v1/field_series with the same arguments; or resolve each area's token for its signed record",
                }),
            );
        }
        for row in v["chart_rows"].as_array_mut().into_iter().flatten() {
            for k in ["median", "p10", "p90", "clear_fraction"] {
                if let Some(x) = row[k].as_f64() {
                    row[k] = json!((x * 1e4).round() / 1e4);
                }
            }
        }
        return v;
    }
    let Some(obj) = v.as_object_mut() else {
        return v;
    };
    let mut omitted: Vec<&str> = Vec::new();
    // Four decimals is a ten-thousandth of the index range, finer than a
    // Sentinel-2 reflectance step moves it; the signed record keeps six.
    let round4 = |v: &mut JsonValue| {
        if let Some(x) = v.as_f64().filter(|_| v.is_f64()) {
            *v = json!((x * 1e4).round() / 1e4);
        }
    };
    for key in ["rows", "excluded"] {
        if let Some(rows) = obj.get_mut(key).and_then(|r| r.as_array_mut()) {
            for row in rows {
                if let Some(r) = row.as_object_mut() {
                    r.remove("block_medians");
                    r.remove("scene");
                    r.remove("scene_cloud_cover");
                    r.values_mut().for_each(round4);
                }
            }
        }
    }
    omitted.push(
        "rows[].block_medians, rows[].scene, rows[].scene_cloud_cover (in the signed record)",
    );
    if let Some(pooled) = obj.get_mut("pooled").and_then(|p| p.as_object_mut()) {
        for key in ["rows", "excluded"] {
            for row in pooled
                .get_mut(key)
                .and_then(|r| r.as_array_mut())
                .into_iter()
                .flatten()
            {
                if let Some(r) = row.as_object_mut() {
                    r.remove("scene");
                    r.values_mut().for_each(round4);
                }
            }
        }
        omitted.push("pooled.rows[].scene (in the signed record)");
    }
    if obj.remove("blocks").is_some() {
        omitted.push("blocks");
    }
    if let Some(cm) = obj.remove("change_map").filter(|c| !c.is_null()) {
        let changes: Vec<f64> = cm["features"]
            .as_array()
            .map(|f| {
                f.iter()
                    .filter_map(|x| x["properties"]["change"].as_f64())
                    .collect()
            })
            .unwrap_or_default();
        let n = changes.len();
        let mut sorted = changes.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        // The map, compact: the block values in `blocks.order` and the
        // window's WGS-84 corners. A renderer draws the grid from these;
        // the per-block GeoJSON quads stay on the REST answer.
        let props = |key: &str| -> Vec<JsonValue> {
            cm["features"]
                .as_array()
                .map(|f| {
                    f.iter()
                        .map(|x| match x["properties"][key].as_f64() {
                            Some(v) => json!((v * 1e4).round() / 1e4),
                            None => JsonValue::Null,
                        })
                        .collect()
                })
                .unwrap_or_default()
        };
        let corners: Vec<[f64; 2]> = cm["features"]
            .as_array()
            .map(|f| {
                f.iter()
                    .filter_map(|x| x["geometry"]["coordinates"][0].as_array())
                    .flatten()
                    .filter_map(|p| Some([p[0].as_f64()?, p[1].as_f64()?]))
                    .collect()
            })
            .unwrap_or_default();
        let bounds = corners.iter().fold(None, |acc: Option<[f64; 4]>, [x, y]| {
            Some(match acc {
                None => [*x, *y, *x, *y],
                Some([a, b, c, d]) => [a.min(*x), b.min(*y), c.max(*x), d.max(*y)],
            })
        });
        let per_side = (props("change").len() as f64).sqrt().round() as usize;
        obj.insert(
            "change_grid".into(),
            json!({
                "per_side": per_side,
                "order": "row-major from the north-west block",
                "bounds_wgs84": bounds.map(|[a, b, c, d]| json!({"min_lng": a, "min_lat": b, "max_lng": c, "max_lat": d})),
                "from": props("first"), "to": props("last"), "change": props("change"),
            }),
        );
        let mut summary = json!({
            "from": cm["from"], "to": cm["to"], "pairing": cm["pairing"],
            "day_of_year_gap": cm["day_of_year_gap"],
            "blocks_compared": n,
            "median_change": if n > 0 { round6(sorted[n / 2]) } else { JsonValue::Null },
            "min_change": sorted.first().map(|x| round6(*x)),
            "max_change": sorted.last().map(|x| round6(*x)),
        });
        // A radar map is in dB on one orbit; the several-areas answer keeps
        // this summary and drops the estimand that would say so.
        for key in ["unit", "orbit"] {
            if let (Some(v), Some(o)) = (cm.get(key), summary.as_object_mut()) {
                o.insert(key.into(), v.clone());
            }
        }
        obj.insert("change_summary".into(), summary);
        omitted.push("change_map (summarised as change_summary)");
    }
    obj.insert(
        "_projection".into(),
        json!({
            "omitted": omitted,
            "whole_at": "POST /v1/field_series with the same arguments returns the map frames and the change map as GeoJSON; the signed record behind `token` holds every row's block medians and the grid origin",
        }),
    );
    v
}

pub async fn post_field_series(
    State(s): State<AppState>,
    EmemJson(req): EmemJson<FieldSeriesReq>,
) -> Result<Json<JsonValue>, ApiError> {
    // The router's 40 s timeout drops this handler's future, and a cold series
    // over a new area takes longer. Run inline, every retry was cancelled at 40 s
    // and started over, so the answer the cache keeps for a retry never existed
    // (2026-10-28: three retries of a new 1.4 km grid, all 504). As its own task
    // the read finishes after the 504; the retry waits at the in-flight gate and
    // reads the cache.
    let work = tokio::spawn(async move {
        if req.areas.is_some() {
            field_series_areas(req, &s).await
        } else {
            field_series(req, &s).await
        }
    });
    match work.await {
        Ok(out) => Ok(Json(out?)),
        Err(e) => Err(ApiError(
            axum::http::StatusCode::INTERNAL_SERVER_ERROR,
            ErrorBody {
                code: ErrorCode::Internal,
                message: format!("the series read ended without an answer: {e}"),
                details: None,
            },
        )),
    }
}

/// The same series for several areas, for a chart that compares them.
///
/// Each area runs the single-area path, so each is signed, cached and
/// deduplicated exactly as one call would be; a dashboard whose cards ask
/// for overlapping areas computes each once. Two run at a time: every area
/// is a scene read, and six at once would race the host's tool timeout for
/// nothing. An area that fails says why and does not fail the others.
async fn field_series_areas(req: FieldSeriesReq, s: &AppState) -> Result<JsonValue, ApiError> {
    use futures_util::StreamExt;
    if req.geometry.is_some() || req.bbox.is_some() {
        return Err(bad_request(
            "give `areas`, or one `geometry`/`bbox`, not both".into(),
        ));
    }
    if req.pool == Some(true) {
        return Err(bad_request(POOL_NEEDS_FIELDS.into()));
    }
    let raw = as_object_value(req.areas.as_ref().unwrap_or(&JsonValue::Null), "areas")?;
    let areas: Vec<FieldSeriesArea> = serde_json::from_value(raw)
        .map_err(|e| bad_request(format!("`areas` is a list of {{id, geometry | bbox}}: {e}")))?;
    if areas.is_empty() || areas.len() > MAX_AREAS {
        return Err(bad_request(format!(
            "`areas` takes 1 to {MAX_AREAS} areas; this call gave {}",
            areas.len()
        )));
    }
    let mut ids: Vec<String> = Vec::with_capacity(areas.len());
    for (i, a) in areas.iter().enumerate() {
        let id = a.id.clone().unwrap_or_else(|| format!("area-{}", i + 1));
        if ids.contains(&id) {
            return Err(bad_request(format!("area id `{id}` is given twice")));
        }
        ids.push(id);
    }
    let index = req.index.clone().unwrap_or_else(|| "ndvi".into());
    let sensor = pick_sensor(
        req.sensor.as_deref(),
        index_alias(&index.to_ascii_lowercase()),
    )?;
    let results: Vec<(String, Result<JsonValue, ApiError>)> =
        futures_util::stream::iter(areas.into_iter().zip(ids))
            .map(|(a, id)| {
                let one = FieldSeriesReq {
                    bbox: a.bbox,
                    geometry: a.geometry,
                    index: Some(index.clone()),
                    start_date: req.start_date.clone(),
                    end_date: req.end_date.clone(),
                    max_scenes: req.max_scenes,
                    min_clear_fraction: req.min_clear_fraction,
                    blocks: req.blocks,
                    mask_policy: req.mask_policy.clone(),
                    inner_buffer_m: req.inner_buffer_m,
                    min_support_px: req.min_support_px,
                    orbit: req.orbit,
                    sensor: req.sensor.clone(),
                    qa_reject_bits: req.qa_reject_bits.clone(),
                    areas: None,
                    fields: None,
                    memory: None,
                    pool: None,
                    canopy_loss: None,
                };
                async move { (id, Box::pin(field_series(one, s)).await) }
            })
            .buffered(2)
            .collect()
            .await;

    let mut chart_rows: Vec<JsonValue> = Vec::new();
    let mut out: Vec<JsonValue> = Vec::with_capacity(results.len());
    for (id, r) in results {
        match r {
            Ok(mut v) => {
                for row in v["rows"].as_array().into_iter().flatten() {
                    let mut c = json!({
                        "date": row["date"], "area": id,
                        "median": row["median"], "p10": row["p10"], "p90": row["p90"],
                        "clear_fraction": row["clear_fraction"], "quality": row["quality"],
                    });
                    // Radar has no sky to be clear; its rows carry the share of valid pixels.
                    if let (Some(o), Some(vf)) = (c.as_object_mut(), row.get("valid_fraction")) {
                        o.insert("valid_fraction".into(), vf.clone());
                    }
                    chart_rows.push(c);
                }
                if let Some(o) = v.as_object_mut() {
                    o.insert("id".into(), json!(id));
                    o.insert("ok".into(), json!(true));
                }
                out.push(v);
            }
            Err(e) => {
                out.push(json!({"id": id, "ok": false, "error": e.1.message, "code": e.1.code}))
            }
        }
    }
    chart_rows.sort_by(|a, b| {
        let k = |r: &JsonValue| {
            (
                r["date"].as_str().unwrap_or("").to_string(),
                r["area"].as_str().unwrap_or("").to_string(),
            )
        };
        k(a).cmp(&k(b))
    });
    let ok = out.iter().filter(|a| a["ok"] == json!(true)).count();
    let mut answer = json!({
        "schema": "emem.field_series_areas.v1",
        "index": index,
        "start_date": req.start_date,
        "end_date": req.end_date,
        "areas_ok": ok,
        "areas": out,
        "chart_rows": chart_rows,
        "_means": "one signed series per area (each with its own token and receipt), and chart_rows: every area's scenes in one long table (date, area, median, p10, p90, clear_fraction, quality), sorted by date. Areas are read on their own scene dates, so a date can have rows for some areas and not others; draw one line per area rather than joining on date.",
    });
    if let (Some(_), Some(o)) = (&req.sensor, answer.as_object_mut()) {
        o.insert("sensor".into(), json!(sensor.key()));
    }
    Ok(answer)
}

#[cfg(test)]
mod tests {

    #[test]
    fn an_access_refusal_stops_the_series_but_a_bad_scene_does_not() {
        assert!(scene_read_is_refusal(
            "transport: status 403 Forbidden for range 0-9 on u"
        ));
        assert!(scene_read_is_refusal(
            "transport: status 429 Too Many Requests for range 0-9 on u"
        ));
        assert!(!scene_read_is_refusal("not a TIFF: bad magic 0x0"));
    }

    use super::*;

    /// A real series at the density the lab read flags its clearing. Thinned
    /// to an evenly spaced 12 scenes, it has no date with enough passes around
    /// it, and the answer must say it judged nothing rather than "no loss".
    #[test]
    fn canopy_loss_says_when_it_judged_nothing() {
        let fx: JsonValue =
            serde_json::from_str(include_str!("testdata/canopy_loss_parity.json")).unwrap();
        let case = fx["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|c| c["site"] == "apiacas-mato-grosso" && c["cell"] == "r01c00")
            .unwrap();
        let days: Vec<i64> = case["days"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_i64().unwrap())
            .collect();
        let vals: Vec<f64> = case["values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_f64().unwrap())
            .collect();
        let (lo, hi) = (
            crate::days_from_civil(2024, 1, 1),
            crate::days_from_civil(2026, 3, 31),
        );
        let full = canopy_loss_of(&days, &vals, lo, hi);
        assert_eq!(full["loss"], true);
        assert_eq!(full["date"], "2024-08-21");
        assert_eq!(full["dates_judged"], 24);
        let (d, v): (Vec<i64>, Vec<f64>) = spread(days.len(), 12)
            .into_iter()
            .map(|i| (days[i], vals[i]))
            .unzip();
        let thin = canopy_loss_of(&d, &v, lo, hi);
        assert_eq!(thin["loss"], JsonValue::Null);
        assert_eq!(thin["dates_judged"], 0);
        assert!(thin["why"]
            .as_str()
            .is_some_and(|s| s.contains("max_scenes")));
    }

    /// A bare area reads what it asks for; fields share one budget, so the
    /// largest field call signs no more than it did under the old cap of 24.
    #[test]
    fn fields_share_one_scene_budget() {
        assert_eq!(scenes_within_field_budget(96, 0), 96);
        assert_eq!(scenes_within_field_budget(96, 80), 96);
        assert_eq!(scenes_within_field_budget(96, 125), 96);
        assert_eq!(scenes_within_field_budget(96, 200), 60);
        assert_eq!(scenes_within_field_budget(96, MAX_FIELDS), 24);
        assert_eq!(scenes_within_field_budget(16, MAX_FIELDS), 16);
        assert!(
            scenes_within_field_budget(MAX_SCENES, MAX_FIELDS) * MAX_FIELDS <= MAX_FIELD_SCENES
        );
        assert_eq!(
            scenes_within_field_budget(3, 10_000),
            3,
            "a series never drops below 3"
        );
    }

    /// The refusals happen before any scene is read, so they cost nothing
    /// and say exactly what was wrong.
    #[tokio::test]
    async fn several_areas_are_checked_before_any_scene_is_read() {
        let s = crate::tests::test_app_state();
        let ask = |body: JsonValue| {
            let req: FieldSeriesReq = serde_json::from_value(body).unwrap();
            let s = s.clone();
            async move { field_series_areas(req, &s).await }
        };
        let bbox = json!({"min_lat": 1, "min_lng": 2, "max_lat": 1.01, "max_lng": 2.01});
        let w = |extra: JsonValue| {
            let mut b = json!({"start_date": "2025-01-01", "end_date": "2025-06-01"});
            b.as_object_mut()
                .unwrap()
                .extend(extra.as_object().unwrap().clone());
            b
        };
        let both = ask(w(json!({"bbox": bbox, "areas": [{"bbox": bbox}]}))).await;
        assert!(both.unwrap_err().1.message.contains("not both"));
        let seven: Vec<JsonValue> = (0..7)
            .map(|i| json!({"id": format!("f{i}"), "bbox": bbox}))
            .collect();
        let too_many = ask(w(json!({"areas": seven}))).await;
        assert!(too_many.unwrap_err().1.message.contains("1 to 6"));
        let twice = ask(w(
            json!({"areas": [{"id": "a", "bbox": bbox}, {"id": "a", "bbox": bbox}]}),
        ))
        .await;
        assert!(twice.unwrap_err().1.message.contains("given twice"));
        let as_text = ask(w(json!({"areas": "not a list"}))).await;
        assert!(as_text.is_err());
    }

    #[test]
    fn fields_parse_with_ids_cids_and_one_box() {
        let sq = |x: f64| json!({"type": "Polygon", "coordinates": [[[x, 30.0], [x + 0.001, 30.0], [x + 0.001, 30.001], [x, 30.001], [x, 30.0]]]});
        let zones =
            parse_fields(&json!([{"id": "a", "geometry": sq(75.0)}, {"geometry": sq(75.01)}]))
                .unwrap();
        assert_eq!(zones[1].id, "field-2");
        assert_eq!(zones[0].polygon_cid, polygon_cid(&sq(75.0)));
        let b = zones_bbox(&zones).unwrap();
        assert!(b.min_lng == 75.0 && (b.max_lng - 75.011).abs() < 1e-12);
        assert!(parse_fields(
            &json!([{"id": "a", "geometry": sq(75.0)}, {"id": "a", "geometry": sq(75.01)}])
        )
        .is_err());
        assert!(parse_fields(&json!([])).is_err());
        let many: Vec<JsonValue> = (0..=MAX_FIELDS)
            .map(|_| json!({"geometry": sq(75.0)}))
            .collect();
        assert!(parse_fields(&JsonValue::Array(many)).is_err());
    }

    /// Sentinel-2 tile 43RGM's 10 m grid, for window tests.
    fn s2_43rgm() -> emem_fetch::cog::CogProfile {
        emem_fetch::cog::CogProfile {
            width: 10980,
            height: 10980,
            bits_per_sample: 16,
            sample_format: 1,
            compression: 8,
            predictor: 1,
            tile_w: 1024,
            tile_h: 1024,
            tile_cols: 11,
            tile_rows: 11,
            samples_per_pixel: 1,
            planar_config: 1,
            tile_offsets: Vec::new(),
            tile_byte_counts: Vec::new(),
            pixel_scale: (10.0, 10.0),
            tiepoint: (0.0, 0.0, 699_960.0, 3_200_040.0),
            epsg: Some(32643),
            nodata: Some("0".into()),
            pixel_is_point: false,
        }
    }

    /// Two 44 m squares near Dhaulana, 2.7 degrees east of zone 43's central
    /// meridian, read together with `fields` (geo.qa's test of 2026-11-05).
    /// Each holds 25 pixel centres on the 10 m grid. The window sized from the
    /// box's (min, min) and (max, max) corners ended at x 760775, west of D2
    /// (x 760772 to 760818): D2 was skipped as "0 pixel centres" and D3 read
    /// 10 of its 25. Every field must be read whole.
    #[test]
    fn the_fields_window_holds_every_field() {
        let sq = |a: [f64; 2], c: [f64; 2]| json!({"type": "Polygon", "coordinates": [[a, [c[0], a[1]], c, [a[0], c[1]], a]]});
        let zones = parse_fields(&json!([
            {"id": "D2", "geometry": sq([77.66675, 28.605193], [77.6672, 28.605589])},
            {"id": "D3", "geometry": sq([77.649277, 28.621774], [77.649727, 28.62217])},
        ]))
        .unwrap();
        let b = zones_bbox(&zones).unwrap();
        let prof = s2_43rgm();
        let win = read_window(&b, &[], &zones, 32643, 10.0, |cx, cy, w, h| {
            window_corner(&prof, cx, cy, w, h)
        })
        .unwrap();
        let g = Lattice {
            epsg: 32643,
            x0: win.x0,
            y0: win.y0,
            step: 10.0,
            w: win.w,
            h: win.h,
        };
        let (px, skipped) = zone_pixels(&zones, &g, 0.0, 4);
        assert!(skipped.is_empty(), "{skipped:?}");
        assert_eq!(px.iter().map(Vec::len).collect::<Vec<_>>(), vec![25, 25]);

        // A window that cannot hold a field reads none of it, and says why.
        let narrow = Lattice { w: 2, h: 2, ..g };
        let (npx, nskipped) = zone_pixels(&zones, &narrow, 0.0, 4);
        assert_eq!(nskipped.len(), 2, "{nskipped:?}");
        assert!(nskipped[0]["reason"]
            .as_str()
            .unwrap()
            .contains("past the read window"));
        assert!(npx.iter().all(Vec::is_empty));
    }

    /// An area the old window already held keeps that window exactly, so its
    /// answer, grid and receipt are what they were.
    #[test]
    fn a_window_that_held_its_area_is_unchanged() {
        let sq = |a: [f64; 2], c: [f64; 2]| json!({"type": "Polygon", "coordinates": [[a, [c[0], a[1]], c, [a[0], c[1]], a]]});
        let zones = parse_fields(&json!([
            {"id": "D1", "geometry": sq([77.633828, 28.658161], [77.634278, 28.658557])},
        ]))
        .unwrap();
        let b = zones_bbox(&zones).unwrap();
        let prof = s2_43rgm();
        let corner = |cx: f64, cy: f64, w: u32, h: u32| window_corner(&prof, cx, cy, w, h);
        let win = read_window(&b, &[], &zones, 32643, 10.0, corner).unwrap();
        let utm = |lat: f64, lng: f64| {
            emem_fetch::proj::latlng_to_utm_with_epsg(lat, lng, 32643).unwrap()
        };
        let c = utm((b.min_lat + b.max_lat) / 2.0, (b.min_lng + b.max_lng) / 2.0);
        let (lo, hi) = (utm(b.min_lat, b.min_lng), utm(b.max_lat, b.max_lng));
        let (w, h) = (
            ((hi.easting - lo.easting).abs() / 10.0).ceil() as u32,
            ((hi.northing - lo.northing).abs() / 10.0).ceil() as u32,
        );
        let (x0, y0) = corner(c.easting, c.northing, w, h);
        let old = ReadWindow {
            cx: c.easting,
            cy: c.northing,
            w,
            h,
            x0,
            y0,
        };
        // D1 alone read 25 of 25 before the fix: its window must not move,
        // whether or not the old window also held the slivers of the extent
        // that hold no pixel centre.
        assert_eq!(win, old);
        let g = Lattice {
            epsg: 32643,
            x0: win.x0,
            y0: win.y0,
            step: 10.0,
            w: win.w,
            h: win.h,
        };
        let (px, skipped) = zone_pixels(&zones, &g, 0.0, 4);
        assert!(skipped.is_empty(), "{skipped:?}");
        assert_eq!(px[0].len(), 25);
    }

    /// A field whose outline pokes past the window edge, with no pixel centre
    /// past it, is read whole; one with a pixel centre past it is skipped.
    #[test]
    fn the_field_guard_counts_pixel_centres() {
        let epsg = 32643;
        let ll = |x: f64, y: f64| {
            let (lat, lng) = emem_fetch::proj::utm_to_latlng_with_epsg(x, y, epsg).unwrap();
            [lng, lat]
        };
        // A 3 x 3 pixel window, corner (500000, 3400000), 10 m pixels.
        let g = Lattice {
            epsg,
            x0: 500_000.0,
            y0: 3_400_000.0,
            step: 10.0,
            w: 3,
            h: 3,
        };
        let zone = |x1: f64| {
            let ring = vec![
                ll(500_000.5, 3_399_970.5),
                ll(x1, 3_399_970.5),
                ll(x1, 3_399_999.5),
                ll(500_000.5, 3_399_999.5),
                ll(500_000.5, 3_399_970.5),
            ];
            Zone {
                id: "f".into(),
                rings: vec![ring],
                polygon_cid: None,
            }
        };
        // East edge at x 500030.4: past the window (500030), no centre past it.
        let (px, skipped) = zone_pixels(&[zone(500_030.4)], &g, 0.0, 4);
        assert!(skipped.is_empty(), "{skipped:?}");
        assert_eq!(px[0].len(), 9);
        // East edge at x 500036: the centre at x 500035 is past the window.
        let (px, skipped) = zone_pixels(&[zone(500_036.0)], &g, 0.0, 4);
        assert_eq!(skipped.len(), 1, "{skipped:?}");
        assert!(px[0].is_empty());
    }

    /// The keep rule counts pixel centres, not geometry: a window that misses
    /// a sliver with no centre in it holds every pixel; one that misses a
    /// centre does not.
    #[test]
    fn the_keep_rule_counts_pixel_centres() {
        // One 30 m square on a 10 m grid through (0, 100): centres at 5, 15, 25.
        let sq = vec![vec![
            [0.5, 70.5],
            [29.5, 70.5],
            [29.5, 99.5],
            [0.5, 99.5],
            [0.5, 70.5],
        ]];
        let polygons = vec![sq];
        let win = |x0: f64, w: u32| ReadWindow {
            cx: 0.0,
            cy: 0.0,
            w,
            h: 3,
            x0,
            y0: 100.0,
        };
        let boxed = (0.0, 0.0, 0.0, 0.0);
        assert!(holds_every_pixel(
            &win(0.0, 3),
            10.0,
            (0.0, 100.0),
            &polygons,
            boxed
        ));
        // Shifted one pixel east: the centre at x 5 is outside the window.
        assert!(!holds_every_pixel(
            &win(10.0, 3),
            10.0,
            (0.0, 100.0),
            &polygons,
            boxed
        ));
        // A bare box: its first and last centres decide.
        let b = (0.5, 29.5, 70.5, 99.5);
        assert!(holds_every_pixel(&win(0.0, 3), 10.0, (0.0, 100.0), &[], b));
        assert!(!holds_every_pixel(&win(0.0, 2), 10.0, (0.0, 100.0), &[], b));
    }

    /// The covering window holds its extent at every pixel phase of its centre.
    #[test]
    fn the_covering_window_holds_its_extent_at_every_phase() {
        let step = 10.0;
        for k in 0..20 {
            let shift = k as f64 * 0.5;
            let ext = (
                1000.0 + shift,
                1437.0 + shift,
                5000.0 - shift,
                5291.0 - shift,
            );
            let (cx, cy) = ((ext.0 + ext.1) / 2.0, (ext.2 + ext.3) / 2.0);
            // As the reader does: snap the centre to a pixel, step w / 2 back.
            let corner = |w: u32, h: u32| {
                let (c, r) = ((cx / step).floor() as i64, (-cy / step).floor() as i64);
                (
                    (c - (w as i64) / 2) as f64 * step,
                    -((r - (h as i64) / 2) as f64) * step,
                )
            };
            let (w, h, x0, y0) = covering_window(ext, step, corner).unwrap();
            assert!(holds(x0, y0, w, h, step, ext), "shift {shift}: {w}x{h}");
            assert!(w <= 48 && h <= 34, "a few pixels of slack at most: {w}x{h}");
        }
        // A corner that can never hold the extent is refused, not read in part.
        assert!(covering_window((0.0, 100.0, 0.0, 100.0), step, |_, _| (50.0, 50.0)).is_err());
    }

    #[test]
    fn too_few_pixels_names_only_what_can_change() {
        let at_floor = too_few_pixels(1, 10.0, 0.0, 4).1.message.clone();
        assert!(!at_floor.contains("min_support_px"), "{at_floor}");
        assert!(!at_floor.contains("inner_buffer_m"), "{at_floor}");
        let above = too_few_pixels(5, 10.0, 15.0, 9).1.message.clone();
        assert!(
            above.contains("min_support_px") && above.contains("inner_buffer_m"),
            "{above}"
        );
    }

    #[test]
    fn evi_reads_reflectance_and_drops_bright_targets() {
        let evi = INDICES.iter().find(|i| i.key == "evi").unwrap();
        // Dense canopy: NIR 0.40, red 0.04, blue 0.02 reflectance.
        let v = evi.at(4000.0, 400.0, Some(200.0)).unwrap();
        let want = 2.5 * (0.40 - 0.04) / (0.40 + 6.0 * 0.04 - 7.5 * 0.02 + 1.0);
        assert!((v - want).abs() < 1e-6, "{v} vs {want}");
        assert_eq!(evi.at(4000.0, 400.0, None), None);
        assert_eq!(evi.at(4000.0, 400.0, Some(0.0)), None);
        // Blue far above red: the denominator nears zero and EVI leaves -1..1.
        assert_eq!(evi.at(3000.0, 100.0, Some(2200.0)), None);
        let ndvi = INDICES.iter().find(|i| i.key == "ndvi").unwrap();
        assert_eq!(ndvi.at(3000.0, 1000.0, None), Some(0.5));
    }

    #[test]
    fn the_red_edge_indices_read_their_formulas_and_drop_what_means_nothing() {
        let get = |k: &str| INDICES.iter().find(|i| i.key == index_alias(k)).unwrap();
        // A green canopy: B04 0.04, B05 0.10, B06 0.25, B07 0.35, B8A 0.40.
        let (b04, b05, b06, b07, b8a) = (400.0, 1000.0, 2500.0, 3500.0, 4000.0);
        let ndre = get("ndre").at(b8a, b05, None).unwrap();
        assert!((ndre - 0.6).abs() < 1e-6, "{ndre}");
        let cire = get("ci_re").at(b07, b05, None).unwrap();
        assert!((cire - 2.5).abs() < 1e-6, "{cire}");
        let mtci = get("mtci").at(b06, b05, Some(b04)).unwrap();
        assert!((mtci - 2.5).abs() < 1e-6, "{mtci}");
        // MTCI needs B04, and a red edge that rises above red.
        assert_eq!(get("mtci").at(b06, b05, None), None);
        assert_eq!(get("mtci").at(b06, 420.0, Some(b04)), None);
        // A ratio far past any canopy is a mask miss, not a reading.
        assert_eq!(get("cire").at(9000.0, 300.0, None), None);
        // Each reads on the 20 m lattice; MTCI averages B04 onto it.
        for k in ["ndre", "cire", "mtci"] {
            assert_eq!(s2_native_m(s2_lattice_band(get(k))), 20.0, "{k}");
        }
        assert!(get("cire").unit().contains("at most 20"));
        assert!(get("mtci").unit().contains("-15..15"));
        assert!(get("ndre").unit().contains("-1..1"));
        // Only the normalised differences are offered as two-band specs.
        assert!(s2_index_spec("ndre").is_some());
        assert!(s2_index_spec("cire").is_none());
        assert!(s2_index_spec("mtci").is_none());
    }

    /// The Sentinel-2 band each index reads, and the OLI band in its place.
    fn landsat_band_for(s2: &str) -> &'static str {
        match s2 {
            "s2.B02" => "blue",
            "s2.B03" => "green",
            "s2.B04" => "red",
            "s2.B08" | "s2.B8A" => "nir08",
            "s2.B11" => "swir16",
            "s2.B12" => "swir22",
            other => panic!("no OLI band for {other}"),
        }
    }

    #[test]
    fn ndsi_reads_b03_onto_b11s_twenty_metre_pixels() {
        let ndsi = INDICES
            .iter()
            .find(|i| i.key == index_alias("mndwi"))
            .unwrap();
        assert_eq!(ndsi.key, "ndsi");
        assert_eq!(s2_lattice_band(ndsi), "s2.B11");
        for i in &INDICES {
            if i.key != "ndsi" {
                assert_eq!(s2_lattice_band(i), i.a, "{} keeps its lattice", i.key);
            }
        }
        // Snow: bright green, dark shortwave infrared.
        assert!(ndsi.at(6000.0, 800.0, None).unwrap() > 0.7);
        assert!(ndsi.at(900.0, 2500.0, None).unwrap() < 0.0);
    }

    #[test]
    fn a_fine_band_is_averaged_block_by_block() {
        let nan = f32::NAN;
        #[rustfmt::skip]
        let fine = [
            1.0, 3.0, 10.0, 10.0,
            5.0, 7.0, 10.0, nan,
            nan, nan, 2.0, 2.0,
            nan, nan, 2.0, 4.0,
        ];
        let out = coarsen(&fine, 2, 2, 2);
        assert_eq!(out[0], 4.0);
        assert_eq!(out[1], 10.0);
        assert!(out[2].is_nan());
        assert_eq!(out[3], 2.5);
    }

    #[test]
    fn landsat_indices_are_the_sentinel2_ones_on_the_corresponding_bands() {
        // OLI has no red-edge band, so the red-edge indices have no Landsat
        // form; every other index has one.
        let red_edge = ["s2.B05", "s2.B06", "s2.B07"];
        let on_oli = |i: &&Index| {
            [Some(i.a), Some(i.b), i.c]
                .into_iter()
                .flatten()
                .all(|b| !red_edge.contains(&b))
        };
        assert_eq!(LANDSAT_INDICES.len(), INDICES.iter().filter(on_oli).count());
        assert_eq!(INDICES.len() - LANDSAT_INDICES.len(), 3);
        for s2 in INDICES.iter().filter(on_oli) {
            let l = LANDSAT_INDICES.iter().find(|l| l.key == s2.key).unwrap();
            assert_eq!(l.a, landsat_band_for(s2.a), "{}", s2.key);
            assert_eq!(l.b, landsat_band_for(s2.b), "{}", s2.key);
            assert_eq!(l.c, s2.c.map(landsat_band_for), "{}", s2.key);
            assert_eq!(l.reference, s2.reference);
            for band in [Some(l.a), Some(l.b), l.c].into_iter().flatten() {
                let (_, name) = LANDSAT_BANDS.iter().find(|(k, _)| *k == band).unwrap();
                assert!(l.formula.contains(name), "{} names {name}", l.key);
            }
            assert!(l.formula.contains("surface reflectance"), "{}", l.key);
        }
        let nbr = LANDSAT_INDICES.iter().find(|i| i.key == "nbr").unwrap();
        assert_eq!((nbr.a, nbr.b), ("nir08", "swir22"), "NBR is B5 against B7");
        let ndmi = LANDSAT_INDICES.iter().find(|i| i.key == "ndmi").unwrap();
        assert_eq!(
            (ndmi.a, ndmi.b),
            ("nir08", "swir16"),
            "NDMI is B5 against B6"
        );
        let ndvi = LANDSAT_INDICES.iter().find(|i| i.key == "ndvi").unwrap();
        assert_eq!((ndvi.a, ndvi.b), ("nir08", "red"), "NDVI is B5 against B4");
    }

    /// A clear land pixel's QA_PIXEL: bit 6 (clear) and the low-confidence
    /// level (01) in each two-bit field from bit 8 up.
    const QA_CLEAR: f64 = ((1 << 6) | (1 << 8) | (1 << 10) | (1 << 12) | (1 << 14)) as f64;

    #[test]
    fn landsat_reflectance_takes_the_collection_2_scale_and_offset() {
        let (_, mask) = landsat_reject_bits(None).unwrap();
        let px = |dn: f64| landsat_pixel(dn, QA_CLEAR, LANDSAT_SR_SCALE, LANDSAT_SR_OFFSET, mask);
        // 20000 x 0.0000275 - 0.2 = 0.35
        assert!((px(20_000.0) - 3500.0).abs() < 1e-2, "{}", px(20_000.0));
        assert!(px(0.0).is_nan(), "DN 0 is fill");
        // The USGS valid range, DN 7273..=43636, is reflectance (0, 1].
        assert!(px(7272.0).is_nan() && px(7273.0) > 0.0);
        assert!(px(43_636.0) <= 1e4 && px(43_637.0).is_nan());
        assert!(landsat_pixel(20_000.0, f64::NAN, 2.75e-5, -0.2, mask).is_nan());

        // The offset is why the index reads reflectance: on raw DNs this
        // canopy's NDVI would read 0.41 instead of 0.78.
        let ndvi = LANDSAT_INDICES.iter().find(|i| i.key == "ndvi").unwrap();
        let (nir, red) = (21_818.0, 9_091.0);
        let v = ndvi.at(px(nir), px(red), None).unwrap() as f64;
        let (rn, rr) = (nir * 2.75e-5 - 0.2, red * 2.75e-5 - 0.2);
        assert!((v - (rn - rr) / (rn + rr)).abs() < 1e-5, "{v}");
        assert!((v - (nir - red) / (nir + red)).abs() > 0.3);
        let nbr = LANDSAT_INDICES.iter().find(|i| i.key == "nbr").unwrap();
        let burned = nbr.at(px(14_545.0), px(18_182.0), None).unwrap();
        assert!(burned < 0.0, "SWIR2 above NIR is a burn: {burned}");
        let evi = LANDSAT_INDICES.iter().find(|i| i.key == "evi").unwrap();
        let (n, r, b) = (0.40, 0.04, 0.02);
        let dn = |refl: f64| (refl + 0.2) / 2.75e-5;
        let e = evi.at(px(dn(n)), px(dn(r)), Some(px(dn(b)))).unwrap() as f64;
        let want = 2.5 * (n - r) / (n + 6.0 * r - 7.5 * b + 1.0);
        assert!((e - want).abs() < 1e-4, "{e} vs {want}");
    }

    #[test]
    fn an_item_that_states_its_scale_is_read_at_it() {
        let item = |assets: JsonValue| -> emem_fetch::stac::StacItem {
            serde_json::from_value(json!({"id": "LC09_L2SP_148039_20240211_02_T1",
                "datetime": "2024-02-11T05:31:06Z", "collection": "landsat-c2-l2",
                "assets": {"red": "https://example.invalid/SR_B4.TIF"},
                "asset_scale_offset": assets}))
            .unwrap()
        };
        assert_eq!(
            landsat_scaling(&item(json!({"red": [2.75e-5, -0.2]})), "red"),
            (2.75e-5, -0.2, "raster:bands")
        );
        assert_eq!(
            landsat_scaling(&item(json!({"red": [1e-4, 0.0]})), "red"),
            (1e-4, 0.0, "raster:bands")
        );
        assert_eq!(
            landsat_scaling(&item(json!({})), "red"),
            (LANDSAT_SR_SCALE, LANDSAT_SR_OFFSET, "collection-2 constant")
        );
        assert_eq!(
            landsat_scaling(&item(json!({"red": [0.0, -0.2]})), "red").2,
            "collection-2 constant",
            "a zero scale is not a scale"
        );
    }

    #[test]
    fn qa_pixel_rejects_fill_cloud_and_shadow_and_keeps_snow_unless_asked() {
        let (bits, mask) = landsat_reject_bits(None).unwrap();
        assert_eq!(bits, vec![0, 1, 2, 3, 4]);
        assert_eq!(mask, 0b1_1111);
        let with = |bit: u32| QA_CLEAR + f64::from(1u32 << bit);
        let px = |qa: f64, mask: u16| landsat_pixel(20_000.0, qa, 2.75e-5, -0.2, mask);
        assert!(!px(QA_CLEAR, mask).is_nan());
        for bit in 0..=4 {
            assert!(px(with(bit), mask).is_nan(), "bit {bit} is rejected");
        }
        assert!(!px(with(5), mask).is_nan(), "snow is surface by default");
        assert!(!px(with(7), mask).is_nan(), "water is kept by default");
        let (snow_bits, snow_mask) = landsat_reject_bits(Some(&[5, 3])).unwrap();
        assert_eq!(snow_bits, vec![0, 3, 5], "fill is always rejected");
        assert!(px(with(5), snow_mask).is_nan());
        assert!(!px(with(4), snow_mask).is_nan(), "only the bits named");
        assert!(landsat_reject_bits(Some(&[6])).is_err(), "bit 6 is `clear`");
        assert!(
            landsat_reject_bits(Some(&[8])).is_err(),
            "bits 8-15 are levels"
        );
    }

    #[test]
    fn landsat_keeps_8_and_9_tier_1_and_counts_what_it_leaves_out() {
        let item = |id: &str, platform: Option<&str>| -> emem_fetch::stac::StacItem {
            serde_json::from_value(json!({"id": id, "datetime": "2020-01-01T05:00:00Z",
                "collection": "landsat-c2-l2", "assets": {}, "platform": platform}))
            .unwrap()
        };
        let (kept, left_out) = landsat_keep(vec![
            item("LC09_L2SP_148039_20240211_02_T1", Some("landsat-9")),
            item("LC08_L2SP_148039_20240203_02_T2", Some("landsat-8")),
            item("LE07_L2SP_148039_20200105_02_T1", Some("landsat-7")),
            item("LT05_L2SP_148039_20100105_02_T1", Some("landsat-5")),
            item("LC08_L2SP_148039_20200113_02_T1", None),
        ]);
        let ids: Vec<&str> = kept.iter().map(|i| i.id.as_str()).collect();
        assert_eq!(
            ids,
            [
                "LC09_L2SP_148039_20240211_02_T1",
                "LC08_L2SP_148039_20200113_02_T1"
            ]
        );
        assert_eq!(
            left_out,
            json!({"landsat_7": 1, "tier_2": 1, "other_platforms": 1})
        );
    }

    #[test]
    fn the_sensor_is_named_or_follows_the_index() {
        let pick = |s: Option<&str>, i: &str| pick_sensor(s, i).ok();
        assert_eq!(pick(None, "ndvi"), Some(Sensor::Sentinel2));
        assert_eq!(pick(None, "vh"), Some(Sensor::Sentinel1));
        assert_eq!(pick(Some(""), "ndvi"), Some(Sensor::Sentinel2));
        assert_eq!(pick(Some(" Landsat "), "nbr"), Some(Sensor::Landsat));
        assert_eq!(pick(Some("landsat-c2-l2"), "ndmi"), Some(Sensor::Landsat));
        assert_eq!(pick(Some("sentinel-2"), "ndvi"), Some(Sensor::Sentinel2));
        assert_eq!(pick(Some("sentinel-1"), "vv"), Some(Sensor::Sentinel1));
        assert_eq!(pick(Some("landsat"), "vv"), None, "radar is not Landsat");
        assert_eq!(pick(Some("sentinel-1"), "ndvi"), None);
        assert_eq!(pick(Some("modis"), "ndvi"), None);
        let keys = [Sensor::Sentinel2, Sensor::Landsat, Sensor::Sentinel1].map(Sensor::fn_key);
        assert_eq!(keys, [FN_KEY, "landsat_index_series@1", RADAR_FN_KEY]);
    }

    #[test]
    fn seasonal_memory_recovers_a_known_season() {
        let start = crate::days_from_civil(2019, 1, 1);
        let days: Vec<i64> = (0..150).map(|i| start + i * 12).collect();
        let tc = days.iter().map(|d| *d as f64).sum::<f64>() / days.len() as f64;
        let peak = 2.0 * std::f64::consts::PI * 199.0 / 365.25;
        let vals: Vec<f64> = days
            .iter()
            .map(|d| {
                let a = 2.0 * std::f64::consts::PI * (day_of_year(*d).1 as f64 - 1.0) / 365.25;
                0.6 + 0.01 * (*d as f64 - tc) / 365.25 + 0.1 * (a - peak).cos()
            })
            .collect();
        let m = seasonal_memory(&days, &vals).expect("a five-year record fits");
        assert!((m["mean"].as_f64().unwrap() - 0.6).abs() < 1e-3, "{m}");
        assert!(
            (m["drift_per_year"].as_f64().unwrap() - 0.01).abs() < 1e-3,
            "{m}"
        );
        let h = &m["harmonics"];
        assert!(
            (h[0]["amplitude"].as_f64().unwrap() - 0.1).abs() < 2e-3,
            "{m}"
        );
        assert!(
            (h[0]["peak_day_of_year"].as_f64().unwrap() - 200.0).abs() <= 2.0,
            "{m}"
        );
        assert!(h[1]["amplitude"].as_f64().unwrap() < 2e-3, "{m}");
        assert!(m["resid_scale"].as_f64().unwrap() < 2e-3, "{m}");
    }

    #[test]
    fn the_residual_scale_is_centred_on_the_residuals_median() {
        // A fit pulled down by dips leaves most residuals at +0.1: they are
        // tight about their own median, though not about zero.
        let r = [0.0, 0.0, 0.1, 0.1, 0.1];
        assert_eq!(median_abs_deviation(&r), 0.0);
        assert!((median_of(r.iter().map(|x: &f64| x.abs()).collect()) - 0.1).abs() < 1e-12);
        assert_eq!(median_abs_deviation(&[1.0, 2.0, 3.0, 4.0, 100.0]), 1.0);
    }

    #[test]
    fn seasonal_memory_needs_eight_scenes_over_half_a_year() {
        let start = crate::days_from_civil(2024, 1, 1);
        let short: Vec<i64> = (0..7).map(|i| start + i * 30).collect();
        assert!(seasonal_memory(&short, &[0.5; 7]).is_none());
        let narrow: Vec<i64> = (0..12).map(|i| start + i * 10).collect();
        assert!(seasonal_memory(&narrow, &[0.5; 12]).is_none());
    }

    #[test]
    fn a_landsat_series_is_cached_apart_from_a_sentinel2_one() {
        let parts = json!({"bbox": [30.9, 75.7, 30.95, 75.75], "index": "ndvi",
            "start": "2014-01-01", "end": "2016-12-31"});
        let s2 = optical_cache_key(Sensor::Sentinel2, parts.clone());
        let l = optical_cache_key(Sensor::Landsat, parts.clone());
        assert_ne!(s2, l);
        assert_eq!(l, optical_cache_key(Sensor::Landsat, parts));
        assert!(l.contains("\"sensor\":\"landsat\""), "{l}");
    }

    /// Each sensor's mask list is refused on the other, and a radar index
    /// on Landsat, before any catalogue is asked.
    #[tokio::test]
    async fn a_mask_or_index_meant_for_one_sensor_is_refused_on_another() {
        let s = crate::tests::test_app_state();
        let ask = |extra: JsonValue| {
            let mut body = json!({"bbox": {"min_lat": 30.9, "min_lng": 75.7, "max_lat": 30.91, "max_lng": 75.71},
                "start_date": "2015-01-01", "end_date": "2015-12-31"});
            body.as_object_mut()
                .unwrap()
                .extend(extra.as_object().unwrap().clone());
            let req: FieldSeriesReq = serde_json::from_value(body).unwrap();
            let s = s.clone();
            async move { field_series(req, &s).await }
        };
        let e = ask(json!({"sensor": "landsat", "mask_policy": [0, 3, 8, 9]}))
            .await
            .unwrap_err();
        assert!(e.1.message.contains("qa_reject_bits"), "{}", e.1.message);
        let e = ask(json!({"qa_reject_bits": [3]})).await.unwrap_err();
        assert!(e.1.message.contains("sensor landsat"), "{}", e.1.message);
        let e = ask(json!({"sensor": "landsat", "qa_reject_bits": [9]}))
            .await
            .unwrap_err();
        assert!(e.1.message.contains("bit 9"), "{}", e.1.message);
        let e = ask(json!({"sensor": "landsat", "index": "vv"}))
            .await
            .unwrap_err();
        assert!(e.1.message.contains("radar"), "{}", e.1.message);
    }

    /// Landsat Collection 2 is PixelIsPoint: its tiepoint names the centre
    /// of the corner pixel. The lattice's middle pixel must hold the area's
    /// centre on either kind of raster.
    #[test]
    fn the_window_corner_is_a_corner_on_a_point_raster_too() {
        let prof = |point: bool| emem_fetch::cog::CogProfile {
            width: 7651,
            height: 7781,
            bits_per_sample: 16,
            sample_format: 1,
            compression: 8,
            predictor: 1,
            tile_w: 256,
            tile_h: 256,
            tile_cols: 30,
            tile_rows: 31,
            samples_per_pixel: 1,
            planar_config: 1,
            tile_offsets: Vec::new(),
            tile_byte_counts: Vec::new(),
            pixel_scale: (30.0, 30.0),
            tiepoint: (0.0, 0.0, 399_900.0, 3_468_900.0),
            epsg: Some(32643),
            nodata: Some("0".into()),
            pixel_is_point: point,
        };
        // 0.4 of a pixel west and north of a pixel centre: a corner taken as
        // the centre would put this point in the neighbouring pixel.
        let (cx, cy) = (399_900.0 + 2988.0, 3_468_900.0 - 5988.0);
        for point in [true, false] {
            let (x0, y0) = window_corner(&prof(point), cx, cy, 10, 10);
            let (px0, py0) = (x0 + 5.0 * 30.0, y0 - 5.0 * 30.0);
            assert!(
                (px0..px0 + 30.0).contains(&cx) && (py0 - 30.0..py0).contains(&cy),
                "point={point}: pixel (5, 5) spans x {px0}.., y ..{py0}, centre ({cx}, {cy})"
            );
        }
        assert_eq!(
            window_corner(&prof(true), cx, cy, 10, 10),
            (402_735.0, 3_463_065.0)
        );
    }

    #[test]
    fn a_point_target_is_cut_against_the_area_median() {
        let mut v = vec![0.1; 99];
        v.push(10.0);
        let cut = bright_cut(&v, 0..v.len());
        assert!((cut - 0.1 * BRIGHT_FACTOR).abs() < 1e-12);
        assert!(v[99] > cut && v[0] < cut);
        assert_eq!(bright_cut(&[f64::NAN, -32768.0], 0..2), f64::INFINITY);
    }

    #[test]
    fn a_fog_dip_is_flagged_and_a_harvest_is_not() {
        // Hapur, 2025-26, the field_series medians: 18 January reads 0.10
        // between 0.48 and 0.76; the April drop is a harvest, low on both sides.
        let days = [0i64, 8, 20, 28, 33, 53, 58, 63, 90, 110, 113, 118];
        let vals = [
            0.55, 0.58, 0.43, 0.48, 0.10, 0.76, 0.84, 0.79, 0.69, 0.26, 0.27, 0.22,
        ];
        let d = scene_dips(&days, &vals);
        assert!(d[4].is_some(), "the fog scene is flagged");
        assert_eq!(d.iter().filter(|x| x.is_some()).count(), 1, "{d:?}");
        assert!(d[0].is_none() && d[11].is_none());
        // Neighbours too far apart leave room for a real change.
        assert!(scene_dips(&[0, 20, 40], &[0.7, 0.1, 0.7])[1].is_none());
        assert!(scene_dips(&[0, 10, 20], &[0.7, 0.1, 0.7])[1].is_some());
    }

    #[test]
    fn a_clamped_scene_count_says_so() {
        assert!(scene_clamp_caution(None, DEFAULT_SCENES).is_none());
        assert!(scene_clamp_caution(Some(24), 24).is_none());
        let c = scene_clamp_caution(Some(200), MAX_SCENES).unwrap();
        assert!(c.contains("max_scenes 200") && c.contains("96"), "{c}");
        assert!(scene_clamp_caution(Some(1), 3)
            .unwrap()
            .contains("max_scenes 1"));
    }

    #[test]
    fn power_stats_read_the_mean_of_power_and_its_spread() {
        // Four pixels of linear power 0.01, 0.02, 0.03, 0.04 in VV.
        let v = [0.01f64, 0.02, 0.03, 0.04];
        let (s, s2) = (v.iter().sum::<f64>(), v.iter().map(|x| x * x).sum::<f64>());
        let (m, se, enl) = power_stats("vv", 4, (s, s2), (0.0, 0.0));
        assert!((m.unwrap() - 10.0 * 0.025f64.log10()).abs() < 1e-9);
        // Population variance 1.25e-4, so ENL = 0.025^2 / 1.25e-4 = 5.
        assert!((enl.unwrap() - 5.0).abs() < 1e-9);
        // Sample std 0.012910; SE in dB = 10/ln10 * 0.012910 / (0.025 * 2).
        let want = 10.0 / std::f64::consts::LN_10 * (1.25e-4f64 * 4.0 / 3.0).sqrt() / (0.025 * 2.0);
        assert!((se.unwrap() - want).abs() < 1e-9);
        // The ratio index is the ratio of the channel means.
        let (r, _, _) = power_stats("vh_vv", 4, (s, s2), (s / 4.0, s2 / 16.0));
        assert!((r.unwrap() - 10.0 * 0.25f64.log10()).abs() < 1e-9);
        // A uniform field has no spread to read a look count from.
        // 0.25 and 0.25: exact in binary, so the variance is exactly zero.
        assert_eq!(power_stats("vv", 2, (0.5, 0.125), (0.0, 0.0)).2, None);
    }

    #[test]
    fn a_radar_field_row_carries_its_power_mean_and_orbit() {
        let mut acc = FieldsAcc::new(1);
        acc.extra_cols = &[
            "mean",
            "se_db",
            "pixel_enl",
            "platform",
            "orbit",
            "orbit_state",
        ];
        let mut vals: Vec<f32> = (0..40).map(|i| -12.0 + (i % 5) as f32 * 0.1).collect();
        let extra = [
            json!(-11.8),
            json!(0.12),
            json!(4.4),
            json!("sentinel-1a"),
            json!(63),
            json!("descending"),
        ];
        acc.add(0, "f1", "2026-02-15", 20499, &mut vals, 40, 0.5, 30, &extra);
        let (_, _, row) = &acc.rows[0];
        let row = row.as_array().unwrap();
        assert_eq!(row.len(), 7 + 6);
        assert_eq!(row[7], json!(-11.8));
        assert_eq!(row[11], json!(63));
        assert_eq!(row[12], json!("descending"));
    }

    #[test]
    fn radar_indices_do_not_shadow_an_optical_index() {
        for k in RADAR_INDICES {
            assert_eq!(index_alias(k), k);
            assert!(INDICES.iter().all(|i| i.key != k));
        }
    }

    #[test]
    fn the_mcp_answer_for_several_areas_keeps_chart_rows_once() {
        let area = |id: &str| {
            json!({"id": id, "ok": true, "token": format!("emem:fact:{id}"),
            "rows": [{"date": "2026-01-01", "median": 0.512345, "block_medians": [0.4]}]})
        };
        let v = json!({
            "schema": "emem.field_series_areas.v1",
            "areas": [area("a"), area("b"), {"id": "c", "ok": false, "error": "no scene"}],
            "chart_rows": [{"date": "2026-01-01", "area": "a", "median": 0.512345}],
        });
        let p = mcp_projection(v);
        assert!(
            p["areas"][0].get("rows").is_none(),
            "rows travel once, in chart_rows"
        );
        assert_eq!(p["areas"][1]["token"], json!("emem:fact:b"));
        assert_eq!(p["areas"][2]["error"], json!("no scene"));
        assert_eq!(p["chart_rows"][0]["median"], json!(0.5123));
    }

    #[test]
    fn a_polygon_keeps_its_id_across_float_spellings_and_loses_it_when_moved() {
        let a = json!({"type": "Polygon", "coordinates": [[[75.739, 30.9505], [75.7403, 30.9505], [75.7403, 30.9495], [75.739, 30.9505]]]});
        let same = json!({"type": "Polygon", "coordinates": [[[75.73900000001, 30.9505], [75.7403, 30.95050000002], [75.7403, 30.9495], [75.739, 30.9505]]]});
        let moved = json!({"type": "Polygon", "coordinates": [[[75.7391, 30.9505], [75.7403, 30.9505], [75.7403, 30.9495], [75.7391, 30.9505]]]});
        let id = polygon_cid(&a).unwrap();
        assert_eq!(id.len(), 52);
        assert_eq!(polygon_cid(&same).unwrap(), id);
        assert_ne!(polygon_cid(&moved).unwrap(), id);
        assert!(polygon_cid(&json!({"type": "Point", "coordinates": [1, 2]})).is_none());
    }

    #[test]
    fn the_inner_buffer_measures_to_the_nearest_edge() {
        let square = vec![vec![
            [0.0, 0.0],
            [100.0, 0.0],
            [100.0, 100.0],
            [0.0, 100.0],
            [0.0, 0.0],
        ]];
        assert!((distance_to_edge(50.0, 50.0, &square) - 50.0).abs() < 1e-9);
        assert!((distance_to_edge(3.0, 40.0, &square) - 3.0).abs() < 1e-9);
        assert!((distance_to_edge(50.0, 98.0, &square) - 2.0).abs() < 1e-9);
        assert_eq!(index_alias("lswi"), "ndmi");
        assert_eq!(index_alias("ndvi"), "ndvi");
        let ndmi = INDICES.iter().find(|i| i.key == "ndmi").unwrap();
        assert_eq!(
            (ndmi.a, ndmi.b),
            ("s2.B8A", "s2.B11"),
            "both bands on the 20 m grid"
        );
    }

    #[test]
    fn nearest_rank_quantiles_are_values_a_pixel_had() {
        let v: Vec<f32> = (1..=10).map(|i| i as f32 / 10.0).collect();
        assert_eq!(quantile(&v, 0.5), v[4] as f64);
        assert_eq!(quantile(&v, 0.1), v[0] as f64);
        assert_eq!(quantile(&v, 0.9), v[8] as f64);
        assert_eq!(quantile(&v, 1.0), v[9] as f64);
        assert!(quantile(&[], 0.5).is_nan());
    }

    #[test]
    fn autocorrelated_noise_widens_the_trend_test() {
        let t: Vec<f64> = (0..60).map(|i| i as f64 / 24.0).collect();
        // a slow wave with no trend: neighbouring scenes agree, as they do
        let y: Vec<f64> = (0..60).map(|i| (i as f64 / 6.0).sin()).collect();
        assert!(hamed_rao_inflation(&t, &y, 0.0) > 2.0);
        let white: Vec<f64> = (0..60)
            .map(|i| ((i * 7919 % 61) as f64 / 61.0) - 0.5)
            .collect();
        assert!(hamed_rao_inflation(&t, &white, 0.0) < 1.5);
    }

    #[test]
    fn a_partial_year_withholds_the_p_value() {
        let sixteen_months: Vec<f64> = (0..40).map(|i| i as f64 * 1.333 / 39.0).collect();
        assert!(partial_year_share(&sixteen_months).0 > MAX_PARTIAL_YEAR_SHARE);
        assert!(trend_p_fields(&sixteen_months, 0.01, 1.0)["p_value"].is_null());
        let three_years: Vec<f64> = (0..90).map(|i| i as f64 * 3.0 / 89.0).collect();
        assert!(trend_p_fields(&three_years, 0.01, 1.0)["p_value"].is_number());
    }

    #[test]
    fn q_values_follow_benjamini_hochberg() {
        let q = bh_q_values(&[Some(0.01), None, Some(0.04), Some(0.03), Some(0.5)]);
        assert_eq!(q[1], None);
        assert!((q[0].unwrap() - 0.04).abs() < 1e-12);
        // 0.03 and 0.04 both step up to 0.04 x 4 / 3
        assert!((q[2].unwrap() - 0.16 / 3.0).abs() < 1e-12);
        assert!((q[3].unwrap() - 0.16 / 3.0).abs() < 1e-12);
        assert!((q[4].unwrap() - 0.5).abs() < 1e-12);
    }

    #[test]
    fn theil_sen_recovers_a_line_through_an_outlier() {
        let t: Vec<f64> = (0..10).map(|i| i as f64).collect();
        let mut y: Vec<f64> = t.iter().map(|x| 0.2 + 0.05 * x).collect();
        y[7] = 5.0;
        let (slope, icpt, s, _z, p) = theil_sen_kendall(&t, &y).unwrap();
        assert!((slope - 0.05).abs() < 1e-12, "{slope}");
        assert!((icpt - 0.2).abs() < 1e-12, "{icpt}");
        assert_eq!(s, 45 - 2 * 2, "the outlier reverses two of the 45 pairs");
        assert!(p < 0.001, "{p}");
        let flat = theil_sen_kendall(&t, &[0.3; 10]).unwrap();
        assert_eq!((flat.0, flat.2), (0.0, 0));
        assert!((flat.4 - 1.0).abs() < 1e-6);
    }

    #[test]
    fn erfc_matches_known_values() {
        assert!((erfc(0.0) - 1.0).abs() < 2e-7);
        assert!((erfc(1.0) - 0.157_299_207).abs() < 2e-7);
        assert!((erfc(-1.0) - 1.842_700_793).abs() < 2e-7);
    }

    /// A host with a stale schema sends the polygon as a string of JSON.
    #[test]
    fn a_stringified_polygon_or_bbox_still_parses() {
        let poly = r#"{"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1],[0,1],[0,0]]]}"#;
        let req: FieldSeriesReq = serde_json::from_value(json!({
            "geometry": poly, "start_date": "2025-01-01", "end_date": "2025-06-01"
        }))
        .unwrap();
        let aoi = parse_aoi(&req).unwrap();
        assert_eq!(aoi.rings[0].len(), 5);
        let req: FieldSeriesReq = serde_json::from_value(json!({
            "bbox": r#"{"min_lat":1,"min_lng":2,"max_lat":3,"max_lng":4}"#,
            "start_date": "2025-01-01", "end_date": "2025-06-01"
        }))
        .unwrap();
        assert_eq!(parse_aoi(&req).unwrap().bbox.max_lng, 4.0);
        // An array is [w, s, e, n], as the other field routes read it.
        let req: FieldSeriesReq = serde_json::from_value(json!({
            "bbox": [77.5915, 12.9735, 77.5945, 12.9765],
            "start_date": "2025-01-01", "end_date": "2025-06-01"
        }))
        .unwrap();
        let b = parse_aoi(&req).unwrap().bbox;
        assert_eq!(
            (b.min_lng, b.min_lat, b.max_lng, b.max_lat),
            (77.5915, 12.9735, 77.5945, 12.9765)
        );
        let req: FieldSeriesReq = serde_json::from_value(json!({
            "bbox": [77.59, 12.97, 77.6], "start_date": "2025-01-01", "end_date": "2025-06-01"
        }))
        .unwrap();
        assert!(parse_aoi(&req).is_err(), "three numbers is not a bbox");
    }

    /// A series that starts months after its window says so, and says why when the
    /// catalogue cap was the reason; a series covering its window says nothing.
    #[test]
    fn a_series_that_misses_the_start_of_its_window_says_so() {
        let late = coverage_caution("2025-08-25", Some("2026-02-24"), true).expect("caution");
        assert!(
            late.contains("2026-02-24") && late.contains("183 days"),
            "{late}"
        );
        assert!(
            late.contains(&format!("{CANDIDATE_LIMIT}-item cap")),
            "{late}"
        );
        let no_cap = coverage_caution("2025-08-25", Some("2026-02-24"), false).expect("caution");
        assert!(!no_cap.contains("cap"), "{no_cap}");
        assert_eq!(
            coverage_caution("2025-08-25", Some("2025-09-10"), true),
            None
        );
        assert_eq!(coverage_caution("2025-08-25", None, true), None);
        let req: FieldSeriesReq = serde_json::from_value(json!({
            "geometry": "not json", "start_date": "2025-01-01", "end_date": "2025-06-01"
        }))
        .unwrap();
        assert!(parse_aoi(&req).is_err());
    }

    #[test]
    fn a_hole_is_outside_the_polygon() {
        let outer = vec![
            [0.0, 0.0],
            [10.0, 0.0],
            [10.0, 10.0],
            [0.0, 10.0],
            [0.0, 0.0],
        ];
        let hole = vec![[4.0, 4.0], [6.0, 4.0], [6.0, 6.0], [4.0, 6.0], [4.0, 4.0]];
        let rings = vec![outer, hole];
        assert!(in_polygon(1.0, 1.0, &rings));
        assert!(!in_polygon(5.0, 5.0, &rings));
        assert!(!in_polygon(11.0, 5.0, &rings));
        assert!(in_polygon(5.0, 5.0, &[]));
    }

    #[test]
    fn the_spread_keeps_both_ends_and_spaces_the_rest() {
        assert_eq!(spread(5, 10), vec![0, 1, 2, 3, 4]);
        assert_eq!(spread(100, 3), vec![0, 50, 99]);
        let s = spread(40, 16);
        assert_eq!((s[0], *s.last().unwrap(), s.len()), (0, 39, 16));
    }

    #[test]
    fn the_mcp_answer_keeps_the_chart_and_names_what_it_cut() {
        let full = json!({
            "rows": [{"date": "2026-01-01", "median": 0.5, "block_medians": [0.4, 0.6]}],
            "blocks": {"quads": [[[1, 2]]]},
            "change_map": {"from": "2025-01-03", "to": "2026-01-01", "pairing": "same_season",
                "day_of_year_gap": 2, "features": [
                    {"properties": {"change": 0.1}}, {"properties": {"change": -0.3}},
                    {"properties": {"change": null}}]},
            "token": "emem:fact:c:d",
        });
        let p = mcp_projection(full);
        assert!(p["rows"][0].get("block_medians").is_none());
        assert_eq!(p["rows"][0]["median"], json!(0.5));
        assert!(p.get("blocks").is_none() && p.get("change_map").is_none());
        assert_eq!(p["change_summary"]["blocks_compared"], json!(2));
        assert_eq!(p["change_summary"]["min_change"], json!(-0.3));
        assert_eq!(p["change_summary"]["pairing"], json!("same_season"));
        assert!(p["change_summary"].get("unit").is_none());
        assert_eq!(p["change_grid"]["change"], json!([0.1, -0.3, null]));
        assert_eq!(p["token"], json!("emem:fact:c:d"));
        assert_eq!(p["_projection"]["omitted"].as_array().unwrap().len(), 3);
        let q = mcp_projection(
            json!({"rows": [{"median": 0.123456, "n_clear": 9595, "scene": "S2A_x"}]}),
        );
        assert_eq!(q["rows"][0]["median"], json!(0.1235));
        assert_eq!(q["rows"][0]["n_clear"], json!(9595));
        assert!(q["rows"][0].get("scene").is_none());
    }

    #[tokio::test]
    async fn the_same_request_shares_one_gate_and_others_do_not() {
        let a = inflight_gate("gate-a");
        let a2 = inflight_gate("gate-a");
        let b = inflight_gate("gate-b");
        assert!(std::sync::Arc::ptr_eq(&a, &a2));
        assert!(!std::sync::Arc::ptr_eq(&a, &b));
        let held = a.lock().await;
        assert!(a2.try_lock().is_err(), "a second caller waits on the first");
        drop(held);
        assert!(a2.try_lock().is_ok());
    }

    #[test]
    fn a_cached_series_is_served_until_it_expires() {
        cache_put(
            "k-test".into(),
            json!({"rows": [1], "cache": {"hit": false}}),
        );
        assert_eq!(cache_get("k-test").unwrap()["rows"], json!([1]));
        assert!(cache_get("k-absent").is_none());
    }

    #[test]
    fn a_december_scene_is_not_last_years_january() {
        let jan15 = crate::days_from_civil(2026, 1, 15);
        assert!(!earlier_same_season(
            crate::days_from_civil(2025, 12, 20),
            jan15
        ));
        assert!(earlier_same_season(
            crate::days_from_civil(2025, 1, 10),
            jan15
        ));
        assert!(earlier_same_season(
            crate::days_from_civil(2024, 12, 28),
            jan15
        ));
        assert!(!earlier_same_season(
            crate::days_from_civil(2025, 7, 15),
            jan15
        ));
        let days = [
            crate::days_from_civil(2025, 1, 12),
            crate::days_from_civil(2025, 12, 20),
            jan15,
        ];
        let (_, base, n) = same_season_anomaly(&days, &[0.5, 0.9, 0.6]).unwrap();
        assert_eq!(n, 1);
        assert!((base - 0.5).abs() < 1e-12);
    }

    #[test]
    fn day_of_year_distance_wraps_the_new_year() {
        assert_eq!(doy_gap(360, 5), 10);
        assert_eq!(doy_gap(100, 130), 30);
    }

    fn day(ymd: &str) -> i64 {
        let (y, m, d) = parse_ymd(ymd).unwrap();
        crate::days_from_civil(y, m, d)
    }

    #[test]
    fn a_radar_block_is_the_median_db_of_its_own_valid_pixels() {
        let n = f64::NAN;
        let mut vv: Vec<f64> = Vec::new();
        // Block 0: nine fields at -20 dB and a roof.
        vv.extend([0.01; 9]);
        vv.push(1.0);
        // Block 1: all bright, so against its own median nothing is a roof.
        vv.extend([1.0; 10]);
        // Block 2: four readings of ten pixels, under half.
        vv.extend([n, n, n, n, n, n, 0.01, 0.01, 0.01, 0.01]);
        // Block 3: half read only because the cut roof counts as read.
        vv.extend([n, n, n, 0.01, 0.01, 1.0]);
        let block_px: Vec<Vec<usize>> = vec![
            (0..10).collect(),
            (10..20).collect(),
            (20..30).collect(),
            (30..36).collect(),
            vec![],
        ];
        let vh = vec![0.001; vv.len()];
        let scene = RadarScene {
            index: "vv",
            vv: &vv,
            vh: &vh,
        };
        let b = scene.block_medians(&block_px);
        let near = |x: Option<f64>, want: f64| x.is_some_and(|x| (x - want).abs() < 1e-5);
        assert!(near(b[0], -20.0), "{b:?}");
        assert!(near(b[1], 0.0), "{b:?}");
        assert_eq!(b[2], None);
        assert!(near(b[3], -20.0), "{b:?}");
        assert_eq!(b[4], None, "an empty block has no value");
        let ratio = RadarScene {
            index: "vh_vv",
            vv: &[0.1; 5],
            vh: &[0.01; 5],
        };
        assert!(near(
            ratio.block_medians(&[(0..5).collect::<Vec<usize>>()])[0],
            -10.0
        ));
    }

    #[test]
    fn speckle_scatter_is_about_one_db_at_thirty_pixels_and_halves_at_four_times() {
        assert!((speckle_scatter_db(30) - 1.0).abs() < 0.05);
        assert!((2.0 * speckle_scatter_db(120) - speckle_scatter_db(30)).abs() < 1e-12);
        assert!(speckle_scatter_db(0).is_finite());
    }

    #[test]
    fn blocks_cover_the_lattice_in_row_major_order() {
        let (w, h, blocks) = (10u32, 7u32, 3u32);
        let mut count = vec![0usize; 9];
        for r in 0..h {
            for c in 0..w {
                count[block_index(r, c, w, h, blocks)] += 1;
            }
        }
        assert!(count.iter().all(|n| *n > 0), "{count:?}");
        assert_eq!(count.iter().sum::<usize>(), 70);
        assert_eq!(block_index(0, w - 1, w, h, blocks), 2);
        assert_eq!(block_index(h - 1, 0, w, h, blocks), 6);
        assert_eq!(blocks_per_side(None), 6);
        assert_eq!(blocks_per_side(Some(20)), 8);
        let g = Lattice {
            epsg: 32643,
            x0: 500_000.0,
            y0: 3_400_000.0,
            step: 10.0,
            w,
            h,
        };
        let quads = block_quads(&g, blocks);
        assert_eq!(quads.len(), 9);
        let ring = quads[0][0].as_array().unwrap();
        assert_eq!(ring.len(), 5);
        assert_eq!(ring[0], ring[4], "each quad is a closed ring");
        let (la, lo) =
            emem_fetch::proj::utm_to_latlng_with_epsg(500_000.0, 3_400_000.0, 32643).unwrap();
        assert_eq!(
            ring[0],
            json!([round6(lo), round6(la)]),
            "block 0 starts at the north-west corner"
        );
    }

    #[test]
    fn the_same_season_anomaly_reads_earlier_years_only() {
        let days = [
            day("2024-07-10"),
            day("2024-12-01"),
            day("2025-07-20"),
            day("2026-06-30"),
            day("2026-07-15"),
        ];
        let vals = [-12.0, -5.0, -11.0, -9.0, -15.0];
        let (latest, base, n) = same_season_anomaly(&days, &vals).unwrap();
        assert_eq!(
            (latest, base, n),
            (-15.0, -11.5, 2),
            "December and the same year stay out"
        );
        assert_eq!(same_season_anomaly(&days[3..], &vals[3..]), None);
        assert_eq!(same_season_anomaly(&[], &[]), None);
    }

    #[test]
    fn the_change_map_pairs_the_same_season_or_says_it_could_not() {
        let quads = vec![json!([[[0, 0]]]), json!([[[1, 1]]])];
        let days = [day("2025-07-20"), day("2026-01-10"), day("2026-07-15")];
        let dates: Vec<JsonValue> = ["2025-07-20", "2026-01-10", "2026-07-15"]
            .iter()
            .map(|d| json!(d))
            .collect();
        let blocks = vec![
            vec![Some(-12.0), None],
            vec![Some(0.0), Some(0.0)],
            vec![Some(-15.0), Some(-8.0)],
        ];
        let mut cautions = Vec::new();
        let cm = block_change_map(&days, &blocks, &dates, &quads, &mut cautions).unwrap();
        assert_eq!(cm["pairing"], json!("same_season"));
        assert_eq!(
            (cm["from"].clone(), cm["to"].clone()),
            (json!("2025-07-20"), json!("2026-07-15"))
        );
        assert_eq!(cm["features"][0]["properties"]["change"], json!(-3.0));
        assert_eq!(cm["features"][1]["properties"]["change"], JsonValue::Null);
        assert_eq!(cm["features"][1]["geometry"]["coordinates"], quads[1]);
        assert!(cautions.is_empty(), "{cautions:?}");
        let fallback =
            block_change_map(&days[1..], &blocks[1..], &dates[1..], &quads, &mut cautions).unwrap();
        assert_eq!(fallback["pairing"], json!("first_to_last"));
        assert!(
            cautions.len() == 1 && cautions[0].contains("days of year apart"),
            "{cautions:?}"
        );
        assert!(
            block_change_map(&days[2..], &blocks[2..], &dates[2..], &quads, &mut cautions)
                .is_none()
        );
    }

    /// Every pass on one orbit has the same geometry, so the radar partner is
    /// the one nearest in season; ranked by cloud, which radar does not
    /// have, the first pass in each year would win instead.
    #[test]
    fn a_radar_partner_is_the_pass_nearest_in_season() {
        let item = |d: &str| -> emem_fetch::stac::StacItem {
            serde_json::from_value(
                json!({"id": format!("S1A_{d}"), "datetime": format!("{d}T00:40:00Z"),
                "assets": {}, "collection": "sentinel-1-rtc"}),
            )
            .unwrap()
        };
        let items: Vec<emem_fetch::stac::StacItem> = [
            "2022-07-15",
            "2024-06-18",
            "2024-07-20",
            "2025-06-20",
            "2025-07-10",
            "2025-08-30",
            "2026-06-01",
            "2026-07-15",
        ]
        .iter()
        .map(|d| item(d))
        .collect();
        let refs: Vec<&emem_fetch::stac::StacItem> = items.iter().collect();
        let nearest = same_season_partners(&refs, &[0, 7], |_, gap| gap as f64);
        assert_eq!(nearest, vec![2, 4]);
        let by_cloud =
            same_season_partners(&refs, &[0, 7], |it, _| it.cloud_cover.unwrap_or(100.0));
        assert_eq!(by_cloud, vec![1, 3]);
    }

    #[test]
    fn the_mcp_answer_for_radar_keeps_the_unit_and_orbit_of_its_change() {
        let radar = json!({
            "index": "vv",
            "rows": [{"date": "2026-07-15", "median": -12.345678, "block_medians": [-12.0, null], "scene": "S1A_x"}],
            "blocks": {"per_side": 2, "quads": [], "n_px": [40, 0]},
            "change_map": {"from": "2025-07-20", "to": "2026-07-15", "pairing": "same_season",
                "day_of_year_gap": 5, "orbit": 63, "unit": "dB",
                "features": [{"properties": {"first": -10.0, "last": -12.5, "change": -2.5}}]},
            "anomaly": {"anomaly": -3.5, "unit": "dB"},
        });
        let p = mcp_projection(radar);
        assert!(p.get("blocks").is_none() && p.get("change_map").is_none());
        assert!(p["rows"][0].get("block_medians").is_none());
        assert_eq!(p["rows"][0]["median"], json!(-12.3457));
        assert_eq!(p["change_summary"]["unit"], json!("dB"));
        assert_eq!(p["change_summary"]["orbit"], json!(63));
        assert_eq!(p["change_summary"]["median_change"], json!(-2.5));
        assert_eq!(p["change_grid"]["change"], json!([-2.5]));
        assert_eq!(p["anomaly"]["anomaly"], json!(-3.5));
    }

    /// Squares on a 10 m lattice with its north-west corner at (500000,
    /// 3400000) in UTM 43N, as `fields` would send them: lat/lng rings.
    fn square_zone(id: &str, x0: f64, x1: f64, y0: f64, y1: f64) -> Zone {
        let ll = |x: f64, y: f64| {
            let (lat, lng) = emem_fetch::proj::utm_to_latlng_with_epsg(x, y, 32643).unwrap();
            [lng, lat]
        };
        let (n, s) = (3_400_000.0 - y0, 3_400_000.0 - y1);
        Zone {
            id: id.into(),
            rings: vec![vec![
                ll(500_000.0 + x0, s),
                ll(500_000.0 + x1, s),
                ll(500_000.0 + x1, n),
                ll(500_000.0 + x0, n),
                ll(500_000.0 + x0, s),
            ]],
            polygon_cid: None,
        }
    }

    fn lattice(w: u32, h: u32) -> Lattice {
        Lattice {
            epsg: 32643,
            x0: 500_000.0,
            y0: 3_400_000.0,
            step: 10.0,
            w,
            h,
        }
    }

    /// Two 6 x 6 fields that share a 3 x 6 strip hold 54 distinct pixels,
    /// not 72: the strip's 18 pixels count once.
    #[test]
    fn the_pooled_union_counts_an_overlap_once() {
        let zones = [
            square_zone("a", 0.0, 60.0, 0.0, 60.0),
            square_zone("b", 30.0, 90.0, 0.0, 60.0),
        ];
        let (zone_px, skipped) = zone_pixels(&zones, &lattice(10, 10), 0.0, 4);
        assert!(skipped.is_empty(), "{skipped:?}");
        assert_eq!((zone_px[0].len(), zone_px[1].len()), (36, 36));
        let shared = zone_px[0].iter().filter(|p| zone_px[1].contains(p)).count();
        assert_eq!(shared, 18);
        let pooled = Pooled::new(&zone_px);
        assert_eq!(pooled.px.len(), 36 + 36 - shared);
        assert_eq!(pooled.fields, 2);
        // A field under the support floor is skipped and adds no pixels.
        let (zone_px, skipped) = zone_pixels(&zones, &lattice(10, 10), 0.0, 40);
        assert_eq!(skipped.len(), 2);
        assert!(Pooled::new(&zone_px).px.is_empty());
    }

    /// Field a holds 64 pixels at 0.8 and field b 16 at 0.2. The median of
    /// the two field medians is 0.5; the pooled median is 0.8, because four
    /// of every five pixels are a's, and the mean is 0.68.
    #[test]
    fn the_pooled_row_weighs_each_pixel_once_so_a_larger_field_weighs_more() {
        let zones = [
            square_zone("a", 0.0, 80.0, 0.0, 80.0),
            square_zone("b", 80.0, 120.0, 0.0, 40.0),
        ];
        let g = lattice(12, 8);
        let (zone_px, skipped) = zone_pixels(&zones, &g, 0.0, 4);
        assert!(skipped.is_empty(), "{skipped:?}");
        assert_eq!((zone_px[0].len(), zone_px[1].len()), (64, 16));
        let value = |p: usize| if zone_px[0].contains(&p) { 0.8f32 } else { 0.2 };
        let mut pooled = Pooled::new(&zone_px);
        let mut vals: Vec<f32> = pooled.px.iter().map(|p| value(*p)).collect();
        pooled.add("2026-06-01", "S2B_X", 0, &mut vals, 0.4, 30);
        let row = &pooled.rows[0];
        assert_eq!(row["median"], json!(0.8));
        assert_eq!(row["p10"], json!(0.2));
        assert_eq!(row["p25"], json!(0.8));
        assert_eq!(row["mean"], json!(0.68));
        assert_eq!(row["n_clear"], json!(80));
        assert_eq!(row["clear_fraction"], json!(1.0));
        // Half the union under cloud: kept at a 0.4 floor, excluded at 0.6.
        let mut half: Vec<f32> = vals[..40].to_vec();
        pooled.add("2026-06-06", "S2A_Y", 5, &mut half, 0.6, 30);
        assert_eq!(pooled.rows.len(), 1);
        assert_eq!(pooled.excluded[0]["clear_fraction"], json!(0.5));
    }

    /// The pooled rows go into the signed value under `pooled`, with
    /// `area: "pooled"` and the estimand that names the union, and come back
    /// unchanged through the CBOR the fact is signed as. The film gate reads
    /// `pooled.rows[].date` and the statistic named in the claim.
    #[test]
    fn the_signed_record_carries_the_pooled_rows() {
        let zones = [
            square_zone("a", 0.0, 60.0, 0.0, 60.0),
            square_zone("b", 30.0, 90.0, 0.0, 60.0),
        ];
        let (zone_px, _) = zone_pixels(&zones, &lattice(10, 10), 0.0, 4);
        let mut pooled = Pooled::new(&zone_px);
        for (i, date) in ["2026-06-01", "2026-06-06", "2026-06-11"]
            .iter()
            .enumerate()
        {
            let mut vals = vec![0.3 + 0.1 * i as f32; pooled.px.len()];
            pooled.add(date, "S2B_X", i as i64 * 5, &mut vals, 0.4, 30);
        }
        let block = pooled.block("ndsi", "Sentinel-2 overpass", 10.0, 0.0, 0.4, 30);
        let record = with_pooled(
            json!({"schema": "emem.field_series.v1", "rows": []}),
            Some(block),
        );
        let signed: JsonValue =
            serde_json::to_value(crate::change_attribution::json_to_cbor(&record)).unwrap();
        assert_eq!(signed, record);
        let p = &signed["pooled"];
        assert_eq!(p["area"], json!("pooled"));
        assert_eq!(p["n_px"], json!(54));
        assert!(p["estimand"]["support"]
            .as_str()
            .unwrap()
            .starts_with("pixel-weighted over the union of the fields"));
        let dates: Vec<&str> = p["rows"]
            .as_array()
            .unwrap()
            .iter()
            .map(|r| r["date"].as_str().unwrap())
            .collect();
        assert_eq!(dates, ["2026-06-01", "2026-06-06", "2026-06-11"]);
        assert_eq!(p["rows"][2]["median"], json!(0.5));
        // No pool asked: the record is unchanged.
        let plain = json!({"schema": "emem.field_series.v1"});
        assert_eq!(with_pooled(plain.clone(), None), plain);
        // The MCP answer keeps the pooled rows, rounded, without scene ids.
        let p = mcp_projection(json!({"rows": [], "pooled": record["pooled"]}));
        assert!(p["pooled"]["rows"][0].get("scene").is_none());
        assert_eq!(p["pooled"]["rows"][0]["median"], json!(0.3));
    }
}
