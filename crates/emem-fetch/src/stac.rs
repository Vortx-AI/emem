//! Minimal STAC POST-search client for AWS Open Data scene discovery.
//!
//! emem materializers don't keep a long-lived index of every Sentinel scene;
//! they ask the public Element84 STAC API at request time for the latest
//! cloud-acceptable item that intersects the cell, then range-read its COG
//! assets. The STAC response carries the URLs and the per-asset CRS code,
//! which is exactly what `crate::cog` and `crate::proj` need.
//!
//! Endpoint: <https://earth-search.aws.element84.com/v1/search> — anonymous,
//! no API key, public AWS Open Data backed.

use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

/// Element84 AWS Open Data STAC — anonymous, no API key. Sentinel-2 L2A,
/// Sentinel-1 GRD, Cop-DEM, Landsat, NAIP.
pub const STAC_ELEMENT84_V1: &str = "https://earth-search.aws.element84.com/v1/search";

/// Microsoft Planetary Computer STAC — anonymous search; asset URLs are
/// Azure Blob URLs that need a free anonymous SAS token (see
/// `mpc_sas_token`). Used for `sentinel-1-rtc` (the only free RTC-format
/// Sentinel-1 catalog with proper UTM-projected COG tiles).
pub const STAC_MPC_V1: &str = "https://planetarycomputer.microsoft.com/api/stac/v1/search";

/// One STAC item: scene metadata + per-band asset URLs.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StacItem {
    /// Item id, e.g. `S2C_30UXC_20260425_0_L2A`.
    pub id: String,
    /// `eo:cloud_cover` percent (Sentinel-2 only).
    pub cloud_cover: Option<f64>,
    /// ISO 8601 capture time.
    pub datetime: String,
    /// EPSG of the assets in this item.
    pub epsg: Option<u32>,
    /// Per-band asset URL: `assets[name].href`.
    pub assets: std::collections::BTreeMap<String, String>,
    /// Raw collection name (`sentinel-2-l2a`, `sentinel-1-grd`, …).
    pub collection: String,
    /// `s2:processing_baseline` verbatim, e.g. `"05.11"`. Sentinel-2 only,
    /// and `None` when the catalogue does not publish the property (early
    /// L2A items predate it). The baseline decides how a raw ESA DN maps to
    /// reflectance: from baseline 04.00 (2022-01-25) onward ESA encodes
    /// L2A reflectance with a `BOA_ADD_OFFSET` of -1000 DN, so
    /// `reflectance = (DN - 1000) * 1e-4` against a catalogue that serves
    /// ESA's DNs unaltered. Element84 removes that offset before publishing
    /// (see [`s2_dn_is_harmonised`]), except on its first baseline 04.00
    /// items ([`element84_dn_offset`]). Parsed and carried so a future provider
    /// swap has the fact available to branch on rather than having to
    /// guess; nothing is defaulted, because a wrong default here biases
    /// every index silently.
    #[serde(default)]
    pub processing_baseline: Option<String>,
    /// `s2:snow_ice_percentage`: the share of the granule its own scene
    /// classifier called snow or ice (Sentinel-2 only). Sen2Cor can call a
    /// snow pixel cloud while it finds snow elsewhere in the scene, so this
    /// says when a cloud call at one pixel is worth a spectral snow test.
    #[serde(default)]
    pub snow_ice_percentage: Option<f64>,
    /// Sun azimuth at the scene centre, degrees clockwise from north, as the
    /// granule recorded it (`view:sun_azimuth`). Not an ephemeris: this is the
    /// value the acquisition carries, so a shadow read out of these pixels and
    /// the geometry that cast it come from the same bytes. `direct_sensor`.
    ///
    /// Shadows are the reason this is parsed. A 1 m canopy at a 40 degree sun
    /// casts 1.2 m and is invisible at 10 m; a 24 m tree casts 29 m, which is
    /// three pixels and plainly there. An agent holding the image and not the
    /// geometry can see the dark stripe and cannot say whether it is the tree
    /// it just measured, so the check that would falsify a height estimate is
    /// the one it cannot run.
    #[serde(default)]
    pub sun_azimuth: Option<f64>,
    /// Sun elevation above the horizon in degrees (`view:sun_elevation`).
    /// Shadow length on flat ground is `height / tan(elevation)`, cast toward
    /// `sun_azimuth + 180`.
    #[serde(default)]
    pub sun_elevation: Option<f64>,
    /// Viewing azimuth in degrees clockwise from north (`view:azimuth`).
    #[serde(default)]
    pub view_azimuth: Option<f64>,
    /// Angle between the sensor and the local vertical, degrees
    /// (`view:incidence_angle`). Sentinel-2 reaches about 10 degrees off nadir
    /// at the swath edge, which leans a 24 m tree some 4 m away from its trunk
    /// in the image. A tall object measured against its own footprint without
    /// this term is out by that much, and the error is systematic across a
    /// granule rather than noise.
    #[serde(default)]
    pub view_incidence: Option<f64>,
    /// Outer rings of the item's `geometry` (Polygon or MultiPolygon), as
    /// `[lng, lat]`. Sentinel-2 catalogues publish the valid-data footprint
    /// here, which is what a point `intersects` search tests on the server;
    /// holding it lets one area search answer many point questions without
    /// asking again. Empty when the item carried no polygon.
    #[serde(default)]
    pub footprint: Vec<Vec<[f64; 2]>>,
    /// `sat:relative_orbit` (Sentinel-1): the track a scene was acquired on.
    /// Two tracks see a field from different angles, so a radar series that
    /// mixes them shows the geometry change as if the field had changed.
    #[serde(default)]
    pub relative_orbit: Option<u64>,
    /// `sat:orbit_state`, `ascending` or `descending` (Sentinel-1).
    #[serde(default)]
    pub orbit_state: Option<String>,
    /// STAC `platform`, e.g. `sentinel-1a` or `sentinel-1c`. Two units of one
    /// mission are calibrated to agree, not to be identical.
    #[serde(default)]
    pub platform: Option<String>,
    /// Per asset, the `raster:bands[0]` scale and offset the catalogue
    /// states (`value = DN * scale + offset`; the raster extension's
    /// defaults, 1 and 0, fill a missing one). Only assets that state
    /// either are present. Landsat Collection 2 Level-2 states them on every
    /// surface-reflectance asset, and the index must use them: a
    /// normalised difference is not invariant to an offset.
    #[serde(default)]
    pub asset_scale_offset: std::collections::BTreeMap<String, (f64, f64)>,
}

impl StacItem {
    /// Does this item's footprint contain the point? `None` when the item
    /// carried no footprint, so the answer is unknown rather than "no".
    pub fn footprint_contains(&self, lng: f64, lat: f64) -> Option<bool> {
        if self.footprint.is_empty() {
            return None;
        }
        Some(
            self.footprint
                .iter()
                .any(|ring| ring_contains(ring, lng, lat)),
        )
    }
}

/// Even-odd ray cast. Holes are not subtracted: Sentinel-2 footprints have
/// none, and a caller that needs exactness still has the per-pixel SCL.
fn ring_contains(ring: &[[f64; 2]], lng: f64, lat: f64) -> bool {
    let mut inside = false;
    let mut j = ring.len().wrapping_sub(1);
    for i in 0..ring.len() {
        let [xi, yi] = ring[i];
        let [xj, yj] = ring[j];
        if (yi > lat) != (yj > lat) && lng < (xj - xi) * (lat - yi) / (yj - yi) + xi {
            inside = !inside;
        }
        j = i;
    }
    inside
}

fn parse_footprint(geometry: Option<&Value>) -> Vec<Vec<[f64; 2]>> {
    let Some(g) = geometry else {
        return Vec::new();
    };
    let ring = |r: &Value| -> Option<Vec<[f64; 2]>> {
        r.as_array()?
            .iter()
            .map(|p| Some([p.get(0)?.as_f64()?, p.get(1)?.as_f64()?]))
            .collect()
    };
    let coords = g.get("coordinates");
    match g.get("type").and_then(|t| t.as_str()) {
        Some("Polygon") => coords
            .and_then(|c| c.get(0))
            .and_then(ring)
            .into_iter()
            .collect(),
        Some("MultiPolygon") => coords
            .and_then(|c| c.as_array())
            .map(|polys| {
                polys
                    .iter()
                    .filter_map(|p| p.get(0).and_then(ring))
                    .collect()
            })
            .unwrap_or_default(),
        _ => Vec::new(),
    }
}

/// The ESA processing baseline from which Sentinel-2 L2A reflectance
/// carries a `BOA_ADD_OFFSET` of -1000 DN. Baselines are published as
/// zero-padded `"MM.mm"` strings, which compare correctly as strings.
/// Source: ESA's 2022-01-25 baseline 04.00 product notice.
pub const S2_BOA_OFFSET_BASELINE: &str = "04.00";

/// The `BOA_ADD_OFFSET` ESA applies from [`S2_BOA_OFFSET_BASELINE`] onward,
/// in DN. A catalogue that serves ESA's DNs verbatim needs this ADDED to the
/// DN before the 1e-4 scale; a harmonised catalogue has already done it.
pub const S2_BOA_ADD_OFFSET_DN: f64 = -1000.0;

/// Does `search_url` serve Sentinel-2 L2A DNs with ESA's `BOA_ADD_OFFSET`
/// already folded in?
///
/// Element84's AWS Open Data mirror harmonises the L2A DN range across the
/// baseline 04.00 boundary: it publishes `DN_esa - 1000` for post-baseline
/// scenes so that a single `DN * 1e-4` reads correctly for almost every scene
/// in the archive. Its first baseline 04.00 items are the exception; ask
/// [`element84_dn_offset`] per item, never this function alone. Microsoft Planetary Computer publishes ESA's DNs unaltered,
/// so the same `DN * 1e-4` over an MPC scene overstates reflectance by 0.1
/// in every band.
///
/// That difference cancels in no band-ratio index. NDVI is invariant to a
/// common *scale* on NIR and red but not to a common *offset*: adding `k` to
/// both bands changes `(NIR-RED)/(NIR+RED)` to
/// `(NIR-RED)/(NIR+RED+2k)`, which pulls the ratio toward zero. A +1000 DN
/// offset on both bands biases NDVI toward zero by roughly a third at
/// typical canopy reflectance. The bias is smooth, plausible-looking, and
/// invisible without a reference, which is why the value path asserts the
/// provider instead of trusting it.
pub fn s2_dn_is_harmonised(search_url: &str) -> bool {
    search_url == STAC_ELEMENT84_V1
}

/// Element84 harmonised its baseline 04.00 items from acquisitions of
/// 2022-02-28 on. The first ones, acquired from 2022-01-25, were converted
/// earlier and still carry ESA's offset, although their metadata
/// (`earthsearch:boa_offset_applied: false`, `raster:bands` offset -0.1, the
/// COG headers) reads exactly as a harmonised item's does. Items ESA later
/// reprocessed (baseline 05.00 on, converted years after) are harmonised.
/// Found by reading one acquisition at one pixel from both catalogues:
/// Element84 minus Planetary Computer is about 0 for 04.00 items of
/// 2022-01-29 to 2022-02-27 and about -1000 from 2022-02-28, at five places.
pub const ELEMENT84_HARMONISED_FROM: &str = "2022-02-28";

/// The first day of baseline 04.00, before which no scene carries the offset.
pub const S2_BOA_OFFSET_FROM: &str = "2022-01-25";

/// The DN offset of one Element84 item, from its acquisition `datetime`
/// (RFC 3339) and baseline. `None` where it cannot be known: a 04.00 item of
/// 2022-02-27 or 2022-02-28, the hours in which the conversion changed, and
/// an item of the early period that states no baseline.
pub fn element84_dn_offset(processing_baseline: Option<&str>, datetime: &str) -> Option<f64> {
    let day = datetime.get(..10)?;
    if !(S2_BOA_OFFSET_FROM..=ELEMENT84_HARMONISED_FROM).contains(&day) {
        return Some(0.0);
    }
    let baseline = processing_baseline?;
    if !(S2_BOA_OFFSET_BASELINE.."05.00").contains(&baseline) {
        return Some(0.0);
    }
    if day >= "2022-02-27" {
        return None;
    }
    Some(S2_BOA_ADD_OFFSET_DN)
}

/// Does an item on this baseline carry ESA's `BOA_ADD_OFFSET`? `None`
/// (baseline not published) returns `None`: the honest answer is "unknown",
/// not "no". Callers reading a harmonised catalogue do not need to ask.
pub fn s2_baseline_has_boa_offset(processing_baseline: Option<&str>) -> Option<bool> {
    let b = processing_baseline?;
    Some(b >= S2_BOA_OFFSET_BASELINE)
}

/// Request a single best item from the STAC API at the given (lng, lat)
/// point. `datetime` is an RFC 3339 interval like
/// `"2026-01-01T00:00:00Z/2026-04-27T00:00:00Z"`. Using `intersects: Point`
/// instead of `bbox` ensures we get a tile that *actually contains* the
/// requested coordinate — a bbox query can match neighbouring tiles that
/// only overlap the bbox, leaving the sample point outside the raster.
pub async fn search_one(
    client: &Client,
    collection: &str,
    lng: f64,
    lat: f64,
    datetime: &str,
    max_cloud: Option<f64>,
) -> Result<Option<StacItem>, String> {
    search_one_at(
        client,
        STAC_ELEMENT84_V1,
        collection,
        lng,
        lat,
        datetime,
        max_cloud,
    )
    .await
}

/// Like [`search_one`] but parameterised on the STAC host URL so callers
/// can route between Element84 (anonymous AWS Open Data) and Microsoft
/// Planetary Computer (anonymous, asset URLs need SAS — see
/// [`mpc_sas_token`]).
///
/// Identical searches in flight at once share one request. Every band of
/// one materializer family searches for the same scene: one `/v1/ask` about
/// Trafalgar Square sent 24 identical Sentinel-1 searches inside 30 ms,
/// 2,304 a day from the perception probe alone. Nothing is kept once the
/// search answers, so a later search still sees a newer scene.
pub async fn search_one_at(
    client: &Client,
    search_url: &str,
    collection: &str,
    lng: f64,
    lat: f64,
    datetime: &str,
    max_cloud: Option<f64>,
) -> Result<Option<StacItem>, String> {
    let key = format!(
        "{search_url}|{collection}|{}|{}|{datetime}|{:?}",
        lng.to_bits(),
        lat.to_bits(),
        max_cloud.map(f64::to_bits)
    );
    let cell: SharedSearch = {
        let mut m = SEARCHES_IN_FLIGHT.lock().unwrap_or_else(|e| e.into_inner());
        let e = m.entry(key.clone()).or_default();
        e.1 += 1;
        e.0.clone()
    };
    // Leaves the entry on every exit, a dropped caller included; the last
    // waiter out, or the first after the answer, removes it.
    let _leave = LeaveSearch {
        key,
        cell: cell.clone(),
    };
    cell.get_or_init(|| {
        search_one_uncached(
            client, search_url, collection, lng, lat, datetime, max_cloud,
        )
    })
    .await
    .clone()
}

type SharedSearch = std::sync::Arc<tokio::sync::OnceCell<Result<Option<StacItem>, String>>>;

/// Searches in flight, by key, with how many callers wait on each.
static SEARCHES_IN_FLIGHT: std::sync::LazyLock<Mutex<HashMap<String, (SharedSearch, usize)>>> =
    std::sync::LazyLock::new(Default::default);

struct LeaveSearch {
    key: String,
    cell: SharedSearch,
}

impl Drop for LeaveSearch {
    fn drop(&mut self) {
        let mut m = SEARCHES_IN_FLIGHT.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(e) = m.get_mut(&self.key) {
            if std::sync::Arc::ptr_eq(&e.0, &self.cell) {
                e.1 = e.1.saturating_sub(1);
                if e.1 == 0 || e.0.initialized() {
                    m.remove(&self.key);
                }
            }
        }
    }
}

async fn search_one_uncached(
    client: &Client,
    search_url: &str,
    collection: &str,
    lng: f64,
    lat: f64,
    datetime: &str,
    max_cloud: Option<f64>,
) -> Result<Option<StacItem>, String> {
    let _stage =
        crate::latency::StageTimer::new("stac.search", format!("{collection} @ {lng:.3},{lat:.3}"));
    let body = json!({
        "intersects": {"type": "Point", "coordinates": [lng, lat]},
        "collections": [collection],
        "datetime": datetime,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    });
    Ok(
        search_paged(client, search_url, collection, body, 1, max_cloud)
            .await?
            .0
            .into_iter()
            .next(),
    )
}

/// The `eo:cloud_cover` query a search sends for `max_cloud`, or `None` for
/// no threshold (none given, or not a finite number).
///
/// Planetary Computer drops the fraction of a threshold: on 2026-11-15
/// `lt 2.9` kept only scenes under 2 %, and `lte 2.9` let a 2.92 % scene
/// through. A whole number compares exactly there and on Element84, so the
/// search asks for the whole percent at or above `max_cloud`, and
/// [`under_cloud`] drops the items at or over `max_cloud` itself.
fn cloud_query(max_cloud: Option<f64>) -> Option<Value> {
    let c = max_cloud.filter(|c| c.is_finite())?;
    Some(json!({"eo:cloud_cover": {"lt": c.ceil()}}))
}

/// Whether `item` passes `max_cloud`: its scene cloud cover is under it.
/// With no threshold every item passes; with one, an item that states no
/// cloud cover does not, as the catalogue's own query treats it.
fn under_cloud(item: &StacItem, max_cloud: Option<f64>) -> bool {
    match max_cloud.filter(|c| c.is_finite()) {
        None => true,
        Some(c) => item.cloud_cover.is_some_and(|cc| cc < c),
    }
}

/// The items of one search page that pass `max_cloud`.
fn page_items(page: &Value, collection: &str, max_cloud: Option<f64>) -> Vec<StacItem> {
    page.get("features")
        .and_then(|f| f.as_array())
        .map(|a| {
            a.iter()
                .map(|f| parse_stac_feature(f, collection))
                .filter(|it| under_cloud(it, max_cloud))
                .collect()
        })
        .unwrap_or_default()
}

/// Hosts that answered "rate limited", and until when this process leaves
/// them alone. Asking again inside the window only lengthens the ban and
/// spends the caller's budget on a certain refusal.
static STAC_COOLDOWN: Mutex<Vec<(String, Instant)>> = Mutex::new(Vec::new());

/// How long to leave a host alone after it rate-limits us, when it does not
/// say (`Retry-After`).
const STAC_COOLDOWN_DEFAULT: Duration = Duration::from_secs(60);

fn stac_cooling(host: &str) -> Option<Duration> {
    let now = Instant::now();
    let mut g = STAC_COOLDOWN.lock().unwrap_or_else(|e| e.into_inner());
    g.retain(|(_, until)| *until > now);
    g.iter()
        .find(|(h, _)| h == host)
        .map(|(_, until)| *until - now)
}

fn stac_cool_down(host: &str, for_: Duration) {
    let mut g = STAC_COOLDOWN.lock().unwrap_or_else(|e| e.into_inner());
    g.retain(|(h, _)| h != host);
    g.push((host.to_string(), Instant::now() + for_));
}

/// Is this refusal a rate limit? 429 always; Planetary Computer answers its
/// limit with a 403 whose body says so.
fn is_rate_limit(status: u16, body: &str) -> bool {
    status == 429 || (status == 403 && body.to_ascii_lowercase().contains("rate limit"))
}

/// POST one STAC search. A refusal keeps the upstream's own words (the
/// first 160 bytes of its body) in the error, and a rate limit puts the host
/// on cooldown so the next caller fails fast instead of asking again.
pub(crate) async fn post_search(
    client: &Client,
    search_url: &str,
    body: &Value,
) -> Result<Value, String> {
    stac_request(client, search_url, Some(body)).await
}

/// One STAC search request: POST with `body`, or GET when `body` is None
/// (a `next` link may be either).
async fn stac_request(client: &Client, url: &str, body: Option<&Value>) -> Result<Value, String> {
    let search_url = url.split('?').next().unwrap_or(url);
    if let Some(left) = stac_cooling(search_url) {
        return Err(format!(
            "stac cooling down {}s after a rate limit from this host",
            left.as_secs().max(1)
        ));
    }
    let req = match body {
        Some(b) => client
            .post(url)
            .header("content-type", "application/json")
            .json(b),
        None => client.get(url),
    };
    let resp = req
        .header("user-agent", emem_core::outbound::user_agent())
        .send()
        .await
        .map_err(|e| format!("stac http: {e}"))?;
    let status = resp.status();
    if !status.is_success() {
        let retry_after = resp
            .headers()
            .get("retry-after")
            .and_then(|v| v.to_str().ok())
            .and_then(|v| v.trim().parse::<u64>().ok())
            .map(|s| Duration::from_secs(s.clamp(1, 900)));
        let text = resp.text().await.unwrap_or_default();
        let said: String = text.chars().take(160).collect();
        if is_rate_limit(status.as_u16(), &text) {
            stac_cool_down(search_url, retry_after.unwrap_or(STAC_COOLDOWN_DEFAULT));
        }
        return Err(format!("stac status {status}: {}", said.trim()));
    }
    resp.json().await.map_err(|e| format!("stac json: {e}"))
}

/// Parse one STAC `feature` object into a [`StacItem`]. Shared by
/// [`search_one_at`] (first feature) and [`search_many_at`] (every feature).
fn parse_stac_feature(f: &Value, collection: &str) -> StacItem {
    let id = f
        .get("id")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let props = f.get("properties").cloned().unwrap_or(Value::Null);
    let cloud_cover = props.get("eo:cloud_cover").and_then(|v| v.as_f64());
    let datetime_str = props
        .get("datetime")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    // Projection extension v1 names the CRS `proj:epsg` (32643); v2 names it
    // `proj:code` ("EPSG:32643"). Planetary Computer moved Sentinel-1 RTC to
    // v2 by 25 Nov 2026, and every radar read failed with no EPSG.
    let epsg = props
        .get("proj:epsg")
        .and_then(|v| v.as_u64())
        .map(|n| n as u32)
        .or_else(|| {
            props
                .get("proj:code")
                .and_then(|v| v.as_str())
                .and_then(|c| c.strip_prefix("EPSG:"))
                .and_then(|n| n.parse::<u32>().ok())
        });
    // Absent on non-Sentinel-2 collections and on early L2A items. Left as
    // `None` rather than defaulted: see `StacItem::processing_baseline`.
    let processing_baseline = props
        .get("s2:processing_baseline")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let snow_ice_percentage = props.get("s2:snow_ice_percentage").and_then(|v| v.as_f64());
    // Illumination and viewing geometry, absent on collections that do not
    // publish it and on any catalogue that names the properties differently.
    // `None` rather than a default for the same reason as the baseline: a
    // wrong sun angle silently relocates every shadow in the scene.
    let sun_azimuth = props.get("view:sun_azimuth").and_then(|v| v.as_f64());
    let sun_elevation = props.get("view:sun_elevation").and_then(|v| v.as_f64());
    let view_azimuth = props.get("view:azimuth").and_then(|v| v.as_f64());
    let view_incidence = props.get("view:incidence_angle").and_then(|v| v.as_f64());
    let relative_orbit = props.get("sat:relative_orbit").and_then(|v| v.as_u64());
    let orbit_state = props
        .get("sat:orbit_state")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let platform = props
        .get("platform")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let mut assets = std::collections::BTreeMap::new();
    let mut asset_scale_offset = std::collections::BTreeMap::new();
    if let Some(a) = f.get("assets").and_then(|a| a.as_object()) {
        for (k, v) in a {
            if let Some(href) = v.get("href").and_then(|h| h.as_str()) {
                assets.insert(k.clone(), href.to_string());
            }
            let band = v.get("raster:bands").and_then(|b| b.get(0));
            let scale = band.and_then(|b| b.get("scale")).and_then(|x| x.as_f64());
            let offset = band.and_then(|b| b.get("offset")).and_then(|x| x.as_f64());
            if scale.is_some() || offset.is_some() {
                asset_scale_offset.insert(k.clone(), (scale.unwrap_or(1.0), offset.unwrap_or(0.0)));
            }
        }
    }
    StacItem {
        id,
        cloud_cover,
        datetime: datetime_str,
        epsg,
        assets,
        collection: collection.to_string(),
        processing_baseline,
        snow_ice_percentage,
        sun_azimuth,
        sun_elevation,
        view_azimuth,
        view_incidence,
        footprint: parse_footprint(f.get("geometry")),
        relative_orbit,
        orbit_state,
        platform,
        asset_scale_offset,
    }
}

/// Like [`search_one_at`] but returns up to `limit` items (newest first)
/// that intersect the point. Used by the Sentinel-2 materializer to gather
/// multiple candidate scenes so a single cloudy latest pixel does not force
/// a false Absence — the materializer can fall through to the next-newest
/// scene whose per-pixel SCL is clear. Same anonymous STAC POST; only the
/// `limit` and the return arity differ.
// The argument list mirrors the STAC search parameters one-for-one
// (host, collection, point, datetime, cloud, limit); collapsing them into a
// struct would obscure the call sites for no real gain.
#[allow(clippy::too_many_arguments)]
pub async fn search_many_at(
    client: &Client,
    search_url: &str,
    collection: &str,
    lng: f64,
    lat: f64,
    datetime: &str,
    max_cloud: Option<f64>,
    limit: usize,
) -> Result<Vec<StacItem>, String> {
    let body = json!({
        "intersects": {"type": "Point", "coordinates": [lng, lat]},
        "collections": [collection],
        "datetime": datetime,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    });
    Ok(
        search_paged(client, search_url, collection, body, limit, max_cloud)
            .await?
            .0,
    )
}

/// Items a STAC search returns under `max_cloud`, following its `next`
/// links (STAC API item search paging: a link's `method`, `body` and
/// `merge`) until the answer is whole or `max_items` items pass. `true`
/// means the catalogue said there was nothing more, not that a page
/// happened to come back short.
async fn search_paged(
    client: &Client,
    search_url: &str,
    collection: &str,
    mut body: Value,
    max_items: usize,
    max_cloud: Option<f64>,
) -> Result<(Vec<StacItem>, bool), String> {
    if let Some(q) = cloud_query(max_cloud) {
        body["query"] = q;
    }
    // A fractional threshold is searched with the whole percent above it,
    // so some items of a page can fail it: ask for a fuller page. A server
    // may cap the page below this; the next link carries on.
    let fractional = max_cloud.is_some_and(|c| c.is_finite() && c.fract() != 0.0);
    let page = if fractional {
        max_items.max(20)
    } else {
        max_items
    };
    body["limit"] = json!(page.clamp(1, 250));
    let mut url = search_url.to_string();
    let mut req_body = Some(body);
    let mut items: Vec<StacItem> = Vec::new();
    loop {
        let v = stac_request(client, &url, req_body.as_ref()).await?;
        items.extend(page_items(&v, collection, max_cloud));
        let next = v.get("links").and_then(|l| l.as_array()).and_then(|l| {
            l.iter()
                .find(|x| x.get("rel").and_then(|r| r.as_str()) == Some("next"))
        });
        let Some(next) = next else {
            let whole = items.len() <= max_items;
            items.truncate(max_items);
            return Ok((items, whole));
        };
        if items.len() >= max_items {
            items.truncate(max_items);
            return Ok((items, false));
        }
        let Some(href) = next.get("href").and_then(|h| h.as_str()) else {
            return Ok((items, false));
        };
        url = href.to_string();
        let post = next
            .get("method")
            .and_then(|m| m.as_str())
            .is_some_and(|m| m.eq_ignore_ascii_case("POST"));
        req_body = if !post {
            None
        } else {
            let link_body = next.get("body").cloned().unwrap_or(json!({}));
            let merge = next.get("merge").and_then(|m| m.as_bool()).unwrap_or(false);
            match (merge, req_body.take()) {
                (true, Some(mut prev)) => {
                    if let (Some(p), Some(l)) = (prev.as_object_mut(), link_body.as_object()) {
                        for (k, v) in l {
                            p.insert(k.clone(), v.clone());
                        }
                    }
                    Some(prev)
                }
                (false, prev) if link_body.as_object().is_some_and(|o| o.is_empty()) => prev,
                _ => Some(link_body),
            }
        };
    }
}

/// Items of `collection` whose footprint intersects `bbox`
/// (`[min_lng, min_lat, max_lng, max_lat]`), newest first, plus whether the
/// page is the whole answer. One area search stands in for a point search per
/// cell; `complete == false` means the page filled `limit`, so a point's
/// newest items may lie beyond it and the caller must ask for that point.
#[allow(clippy::too_many_arguments)]
pub async fn search_bbox_at(
    client: &Client,
    search_url: &str,
    collection: &str,
    bbox: [f64; 4],
    datetime: &str,
    max_cloud: Option<f64>,
    limit: usize,
) -> Result<(Vec<StacItem>, bool), String> {
    let _stage = crate::latency::StageTimer::new(
        "stac.search_bbox",
        format!(
            "{collection} @ {:.3},{:.3}..{:.3},{:.3}",
            bbox[0], bbox[1], bbox[2], bbox[3]
        ),
    );
    let body = json!({
        "bbox": bbox,
        "collections": [collection],
        "datetime": datetime,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    });
    search_paged(client, search_url, collection, body, limit, max_cloud).await
}

/// Process-wide cache of MPC SAS tokens, keyed by collection. Microsoft
/// Planetary Computer issues anonymous read-only SAS tokens for any
/// public-data collection. The token's authoritative expiry is the
/// `msft:expiry` field of the sign response (mirrored in the SAS `se=`
/// param). Observed lifetimes are ~45 min, not the hour they once were,
/// and MPC has changed them before — so we key the cache off that
/// timestamp per token rather than assuming a fixed lifetime. A hardcoded
/// "assume 60 min, refresh at 50" TTL served the token for the 5 min
/// between its real 45-min expiry and our 50-min refresh, during which
/// Azure rejects every signed URL with `403 AuthenticationFailed`
/// ("Signature not valid in the specified time frame"). See issue #8.
struct CachedSas {
    token: String,
    fetched_at: Instant,
    /// How long *this* token is safe to serve from cache: its remaining
    /// lifetime at fetch time minus [`SAS_REFRESH_MARGIN`], clamped to
    /// `[SAS_MIN_TTL, SAS_MAX_TTL]`. Derived per token from `msft:expiry`,
    /// never a constant.
    valid_for: Duration,
}
/// One token per collection: Sentinel-1 and Sentinel-2 reads interleave,
/// and a single slot made each switch a sign call to the host that
/// rate-limits this box.
static SAS_CACHE: Mutex<Vec<(String, CachedSas)>> = Mutex::new(Vec::new());

/// Refresh a cached SAS token this long before its true expiry, so a
/// long materialize call never races the expiry and we never hand Azure a
/// signature that has expired (or is about to) mid-fetch.
const SAS_REFRESH_MARGIN: Duration = Duration::from_secs(5 * 60);
/// Never cache a token for less than this. Guards against a refetch storm
/// if MPC ever returns a token already within [`SAS_REFRESH_MARGIN`] of
/// its expiry — the token is still valid for this floor, so serving it
/// briefly is safe and cheaper than hammering the sign endpoint.
const SAS_MIN_TTL: Duration = Duration::from_secs(60);
/// Never cache a token for longer than this, even if `msft:expiry` claims
/// a far-future expiry (clock skew, or a schema surprise). Over-caching is
/// the failure mode we're fixing, so we bound it; a legitimately longer
/// token just costs one extra sign call per hour, well inside rate limits.
const SAS_MAX_TTL: Duration = Duration::from_secs(55 * 60);
/// Conservative fallback TTL, used only when `msft:expiry` is missing or
/// unparseable. Short enough to stay well inside any historical MPC token
/// lifetime, so an upstream schema change degrades to "refresh often",
/// never "serve expired".
const SAS_FALLBACK_TTL: Duration = Duration::from_secs(30 * 60);

/// Fetch (or return cached) anonymous SAS token for an MPC collection.
/// Sign Azure asset URLs as `<href>?<token>` — token is the entire query
/// string starting with `sv=...`.
///
/// Retry policy: MPC's SAS endpoint is a small free service that returns
/// 429 Too Many Requests when many cells in a polygon recall race to
/// refresh the same collection's token. The cache (`SAS_CACHE`) is the
/// first line of defence — once one caller wins and stores a fresh
/// token, every other caller hits the cache. But on a cold cache or at
/// the per-token refresh boundary, the lock is process-wide non-async
/// so concurrent tasks can all bypass the cache and stampede the
/// upstream. This retry loop absorbs the resulting 429 burst with an
/// exponential backoff (200 ms → 400 ms → 800 ms → 1.6 s, capped at 5
/// attempts) and honours the server-supplied `Retry-After` header when
/// present (delegating both seconds-form and HTTP-date-form parsing to
/// the upstream's hint). 5xx responses follow the same backoff. The
/// 07:40 UTC outage on 2026-05-25 was a textbook fan-out 429 burst —
/// 11 simultaneous failures, no retry, all dropped — which this loop
/// is designed to prevent.
pub async fn mpc_sas_token(client: &Client, collection: &str) -> Result<String, String> {
    if let Ok(guard) = SAS_CACHE.lock() {
        if let Some((_, cached)) = guard.iter().find(|(c, _)| c == collection) {
            if cached.fetched_at.elapsed() < cached.valid_for {
                return Ok(cached.token.clone());
            }
        }
    }
    let url = format!("https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}");
    const MAX_ATTEMPTS: u32 = 5;
    const BASE_BACKOFF_MS: u64 = 200;
    let mut last_err = String::from("mpc sas: unreached");
    for attempt in 1..=MAX_ATTEMPTS {
        let resp = match client
            .get(&url)
            .header("user-agent", emem_core::outbound::user_agent())
            .send()
            .await
        {
            Ok(r) => r,
            Err(e) => {
                last_err = format!("mpc sas http (attempt {attempt}/{MAX_ATTEMPTS}): {e}");
                if attempt < MAX_ATTEMPTS {
                    let wait = Duration::from_millis(BASE_BACKOFF_MS * (1u64 << (attempt - 1)));
                    tokio::time::sleep(wait).await;
                    continue;
                }
                return Err(last_err);
            }
        };
        let status = resp.status();
        if status.is_success() {
            let v: Value = resp
                .json()
                .await
                .map_err(|e| format!("mpc sas json: {e}"))?;
            let token = v
                .get("token")
                .and_then(|t| t.as_str())
                .ok_or_else(|| "mpc sas response missing `token` field".to_string())?
                .to_string();
            // Key the cache off the token's real expiry, not a fixed
            // lifetime. `msft:expiry` is RFC 3339 UTC; if it's absent or
            // unparseable we fall back to a short conservative TTL so we
            // degrade to "refresh often", never "serve expired".
            let valid_for = v
                .get("msft:expiry")
                .and_then(|e| e.as_str())
                .and_then(parse_rfc3339_utc_to_unix)
                .and_then(|expiry_unix| {
                    let now_unix =
                        SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs() as i64;
                    let remaining = expiry_unix - now_unix;
                    (remaining > 0).then(|| Duration::from_secs(remaining as u64))
                })
                .map(|remaining| {
                    remaining
                        .saturating_sub(SAS_REFRESH_MARGIN)
                        .clamp(SAS_MIN_TTL, SAS_MAX_TTL)
                })
                .unwrap_or(SAS_FALLBACK_TTL);
            if let Ok(mut guard) = SAS_CACHE.lock() {
                guard.retain(|(c, _)| c != collection);
                guard.push((
                    collection.to_string(),
                    CachedSas {
                        token: token.clone(),
                        fetched_at: Instant::now(),
                        valid_for,
                    },
                ));
            }
            return Ok(token);
        }
        // Retryable on 429 / 5xx; 4xx other than 429 is a permanent
        // error (bad collection, deprecated endpoint) and must not
        // burn the budget.
        let retryable = status.as_u16() == 429 || status.is_server_error();
        let retry_after_secs = if status.as_u16() == 429 {
            parse_retry_after_header(&resp)
        } else {
            None
        };
        last_err = format!(
            "mpc sas status {} (attempt {attempt}/{MAX_ATTEMPTS})",
            status
        );
        if !retryable || attempt == MAX_ATTEMPTS {
            return Err(last_err);
        }
        // Prefer the server's Retry-After value when present; otherwise
        // exponential backoff. Cap at 30 s so a maliciously-large
        // Retry-After doesn't wedge the request beyond the materializer
        // timeout budget.
        let backoff_ms = BASE_BACKOFF_MS * (1u64 << (attempt - 1));
        let wait_ms = retry_after_secs
            .map(|s| s.saturating_mul(1000).min(30_000))
            .unwrap_or(backoff_ms);
        tokio::time::sleep(Duration::from_millis(wait_ms)).await;
    }
    Err(last_err)
}

/// Drop the cached token for `collection` if it is still `token`. Azure can
/// refuse a token before the expiry it was issued with (revocation, clock
/// skew); without this the refused token was served until its cache
/// lifetime ran out and every read in between failed.
pub fn mpc_sas_forget(collection: &str, token: &str) {
    if let Ok(mut guard) = SAS_CACHE.lock() {
        guard.retain(|(c, cached)| !(c == collection && cached.token == token));
    }
}

/// Did a blob read fail because Azure refused the SAS token? The COG reader
/// reports a refused range as `status 403 Forbidden for range ...`.
pub fn is_sas_refusal(err: &str) -> bool {
    err.contains("status 403") || err.contains("status 401")
}

/// Run `read` with the collection's SAS token. When Azure refuses that
/// token, forget it, fetch a fresh one and run `read` once more. A second
/// refusal is returned as an error that says so: the caller must not treat
/// it as an empty read.
pub async fn with_mpc_sas<T, F, Fut>(
    client: &Client,
    collection: &str,
    read: F,
) -> Result<T, String>
where
    F: Fn(String) -> Fut,
    Fut: std::future::Future<Output = Result<T, String>>,
{
    let token = mpc_sas_token(client, collection).await?;
    match read(token.clone()).await {
        Err(e) if is_sas_refusal(&e) => {
            mpc_sas_forget(collection, &token);
            let fresh = mpc_sas_token(client, collection).await?;
            read(fresh).await.map_err(|e2| {
                format!("mpc sas refused twice for {collection} (token refreshed once): {e2}")
            })
        }
        other => other,
    }
}

/// Parse an HTTP `Retry-After` header value. Supports the integer-seconds
/// form (RFC 9110 §10.2.3 delta-seconds); the HTTP-date form is silently
/// ignored (returns `None`) so the caller falls back to exponential
/// backoff. We deliberately don't pull `httpdate` for the parse — the
/// MPC endpoint always emits seconds in observed traffic, and an unparsed
/// HTTP-date just degrades to the same backoff we'd use without a hint.
fn parse_retry_after_header(resp: &reqwest::Response) -> Option<u64> {
    resp.headers()
        .get(reqwest::header::RETRY_AFTER)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.trim().parse::<u64>().ok())
}

/// Parse an RFC 3339 / ISO 8601 **UTC** timestamp
/// (`YYYY-MM-DDThh:mm:ss[.frac][Z]`) to Unix epoch seconds. This is the
/// exact shape of MPC's `msft:expiry` (e.g. `2026-07-05T14:37:25Z`).
///
/// Fractional seconds and a trailing `Z`/`z` are tolerated. Any explicit
/// numeric offset (`+hh:mm` / `-hh:mm`) or malformed field yields `None`,
/// so the caller falls back to a conservative TTL rather than silently
/// mis-reading a zoned timestamp as UTC. Parsed by hand to keep `chrono`
/// out of the fetch crate — same rationale as `firms::days_from_civil`.
fn parse_rfc3339_utc_to_unix(s: &str) -> Option<i64> {
    let (date, rest) = s.trim().split_once(['T', 't'])?;

    let mut dp = date.split('-');
    let y: i32 = dp.next()?.parse().ok()?;
    let mo: u32 = dp.next()?.parse().ok()?;
    let d: u32 = dp.next()?.parse().ok()?;
    if dp.next().is_some() || !(1..=12).contains(&mo) || !(1..=31).contains(&d) {
        return None;
    }

    // Strip an optional trailing UTC designator, then reject any remaining
    // sign: a bare `hh:mm:ss[.frac]` time never contains `+`/`-`, so their
    // presence means a non-UTC offset we refuse to guess at.
    let time = rest.strip_suffix(['Z', 'z']).unwrap_or(rest);
    if time.contains('+') || time.contains('-') {
        return None;
    }
    // Drop fractional seconds if present.
    let time = time.split('.').next().unwrap_or(time);

    let mut tp = time.split(':');
    let h: u32 = tp.next()?.parse().ok()?;
    let mi: u32 = tp.next()?.parse().ok()?;
    // Seconds are optional in RFC 3339's `partial-time`; default to 0.
    let se: u32 = tp.next().unwrap_or("0").parse().ok()?;
    if tp.next().is_some() || h > 23 || mi > 59 || se > 60 {
        return None; // se == 60 tolerates a leap second
    }

    Some(days_from_civil(y, mo, d) * 86_400 + h as i64 * 3600 + mi as i64 * 60 + se as i64)
}

/// Days since the Unix epoch (1970-01-01) for a proleptic-Gregorian date,
/// via Howard Hinnant's `days_from_civil`. Duplicated from `firms.rs` /
/// `opera_dist.rs` by design — the crate keeps this tiny helper local to
/// each user rather than pulling in `chrono` for one date conversion.
fn days_from_civil(y: i32, m: u32, d: u32) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y / 400 } else { (y - 399) / 400 };
    let yoe = (y - era * 400) as u32;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    (era as i64) * 146_097 + (doe as i64) - 719_468
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A token Azure refuses must leave the cache, and the read must not be
    /// retried with the same refused token.
    #[tokio::test]
    async fn a_refused_sas_token_is_forgotten_not_served_again() {
        let coll = "emem-test-refused-sas";
        SAS_CACHE.lock().unwrap().push((
            coll.to_string(),
            CachedSas {
                token: "se=old".into(),
                fetched_at: Instant::now(),
                valid_for: Duration::from_secs(3600),
            },
        ));
        let seen = std::sync::Mutex::new(Vec::<String>::new());
        let cli = Client::new();
        let r: Result<(), String> = with_mpc_sas(&cli, coll, |tok| {
            seen.lock().unwrap().push(tok);
            async { Err("status 403 Forbidden for range 0-1 on x".to_string()) }
        })
        .await;
        assert!(r.is_err());
        let seen = seen.lock().unwrap().clone();
        assert_eq!(seen.first().map(String::as_str), Some("se=old"));
        assert!(seen.iter().skip(1).all(|t| t != "se=old"), "{seen:?}");
        let cached = SAS_CACHE.lock().unwrap();
        assert!(
            !cached.iter().any(|(c, s)| c == coll && s.token == "se=old"),
            "refused token still cached"
        );
    }

    #[test]
    fn only_auth_refusals_count_as_sas_refusals() {
        assert!(is_sas_refusal("status 403 Forbidden for range 0-9 on u"));
        assert!(!is_sas_refusal("status 404 Not Found for range 0-9 on u"));
        assert!(!is_sas_refusal("HTTP 503 after 2s"));
    }

    #[test]
    fn the_crs_is_read_from_either_projection_extension() {
        let v1 = serde_json::json!({"id": "a", "properties": {"datetime": "2026-02-23T13:04:11Z", "proj:epsg": 32643}, "assets": {}});
        let v2 = serde_json::json!({"id": "b", "properties": {"datetime": "2026-02-23T13:04:11Z", "proj:code": "EPSG:32643"}, "assets": {}});
        let other = serde_json::json!({"id": "c", "properties": {"datetime": "2026-02-23T13:04:11Z", "proj:code": "IAU_2015:30100"}, "assets": {}});
        assert_eq!(parse_stac_feature(&v1, "sentinel-1-rtc").epsg, Some(32643));
        assert_eq!(parse_stac_feature(&v2, "sentinel-1-rtc").epsg, Some(32643));
        assert_eq!(parse_stac_feature(&other, "sentinel-1-rtc").epsg, None);
    }

    /// A two-page catalogue: the pager follows the POST `next` link with its
    /// body (merge false, as Element84 sends it), returns both pages, and
    /// reports the answer whole only when no `next` link is left.
    #[tokio::test]
    async fn paging_follows_next_links_until_the_catalogue_says_done() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}/search", listener.local_addr().unwrap());
        let next_url = base.clone();
        tokio::spawn(async move {
            for page in 0..2 {
                let (mut sock, _) = listener.accept().await.unwrap();
                let mut buf = vec![0u8; 8192];
                let n = sock.read(&mut buf).await.unwrap();
                let req = String::from_utf8_lossy(&buf[..n]).to_string();
                let feat = |id: &str| json!({"id": id, "properties": {"datetime": "2026-09-01T00:00:00Z"}});
                let body = if page == 0 {
                    assert!(!req.contains("\"next\":\"p2\""));
                    json!({"features": [feat("a"), feat("b")],
                           "links": [{"rel": "next", "method": "POST", "href": next_url, "merge": false,
                                      "body": {"collections": ["c"], "limit": 2, "next": "p2"}}]})
                } else {
                    assert!(
                        req.contains("\"next\":\"p2\""),
                        "second page must send the link body"
                    );
                    json!({"features": [feat("c")], "links": []})
                };
                let text = body.to_string();
                let resp = format!(
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{text}",
                    text.len()
                );
                sock.write_all(resp.as_bytes()).await.unwrap();
            }
        });
        let cli = Client::new();
        let (items, whole) =
            search_paged(&cli, &base, "c", json!({"collections": ["c"]}), 100, None)
                .await
                .unwrap();
        let ids: Vec<&str> = items.iter().map(|i| i.id.as_str()).collect();
        assert_eq!(ids, ["a", "b", "c"]);
        assert!(whole);
    }

    fn with_cloud(cc: Option<f64>) -> StacItem {
        let mut props = json!({"datetime": "2026-09-01T00:00:00Z"});
        if let Some(c) = cc {
            props["eo:cloud_cover"] = json!(c);
        }
        parse_stac_feature(&json!({"id": "x", "properties": props}), "sentinel-2-l2a")
    }

    /// A threshold is sent as the whole percent at or above it, because
    /// Planetary Computer drops a fraction (`lt 2.9` kept only scenes under
    /// 2 %), and each item is held to the threshold itself.
    #[test]
    fn a_cloud_threshold_behaves_as_asked() {
        let q = |c: f64| cloud_query(Some(c)).unwrap()["eo:cloud_cover"]["lt"].clone();
        assert_eq!(q(3.0), json!(3.0));
        assert_eq!(q(2.9), json!(3.0));
        assert_eq!(q(20.0), json!(20.0));
        assert_eq!(cloud_query(None), None);
        assert_eq!(cloud_query(Some(f64::NAN)), None);
        // A 2.9 % scene passes max_cloud=3; a 3.4 % scene does not.
        assert!(under_cloud(&with_cloud(Some(2.9)), Some(3.0)));
        assert!(!under_cloud(&with_cloud(Some(3.4)), Some(3.0)));
        assert!(
            !under_cloud(&with_cloud(Some(3.0)), Some(3.0)),
            "under, not at"
        );
        // max_cloud=2.9 is searched as `lt 3`; a 2.92 % scene comes back
        // and is dropped here.
        assert!(!under_cloud(&with_cloud(Some(2.92)), Some(2.9)));
        assert!(under_cloud(&with_cloud(Some(2.2)), Some(2.9)));
        assert!(!under_cloud(&with_cloud(None), Some(3.0)));
        assert!(under_cloud(&with_cloud(None), None));
    }

    /// End to end against a stand-in catalogue that answers the whole
    /// percent: max_cloud=3 keeps the 2.9 % scene and not the 3.4 % one;
    /// max_cloud=2.9 asks `lt 3` with a fuller page and returns the newest
    /// scene under 2.9 %, past a newer 2.95 % one.
    #[tokio::test]
    async fn a_search_holds_items_to_the_threshold_it_was_given() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}/search", listener.local_addr().unwrap());
        let (seen_tx, mut seen_rx) = tokio::sync::mpsc::unbounded_channel::<String>();
        tokio::spawn(async move {
            for page in 0..2 {
                let (mut sock, _) = listener.accept().await.unwrap();
                let mut buf = vec![0u8; 8192];
                let n = sock.read(&mut buf).await.unwrap();
                let req = String::from_utf8_lossy(&buf[..n]).to_string();
                let _ = seen_tx.send(req);
                let feat = |id: &str, cc: f64| json!({"id": id, "properties": {"datetime": "2026-09-01T00:00:00Z", "eo:cloud_cover": cc}});
                let body = if page == 0 {
                    json!({"features": [feat("s29", 2.9), feat("s34", 3.4)], "links": []})
                } else {
                    json!({"features": [feat("s295", 2.95), feat("s29", 2.9), feat("s22", 2.2)], "links": []})
                };
                let text = body.to_string();
                let resp = format!(
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{text}",
                    text.len()
                );
                sock.write_all(resp.as_bytes()).await.unwrap();
            }
        });
        let cli = Client::new();
        let w = "2026-09-01T00:00:00Z/2026-09-30T00:00:00Z";
        let items = search_many_at(&cli, &base, "c", 1.0, 2.0, w, Some(3.0), 10)
            .await
            .unwrap();
        let ids: Vec<&str> = items.iter().map(|i| i.id.as_str()).collect();
        assert_eq!(ids, ["s29"]);
        let req = seen_rx.recv().await.unwrap();
        assert!(req.contains(r#""eo:cloud_cover":{"lt":3.0}"#), "{req}");
        let one = search_one_at(&cli, &base, "c", 1.0, 2.0, w, Some(2.9))
            .await
            .unwrap()
            .unwrap();
        assert_eq!(one.id, "s22");
        let req = seen_rx.recv().await.unwrap();
        assert!(req.contains(r#""eo:cloud_cover":{"lt":3.0}"#), "{req}");
        assert!(req.contains(r#""limit":20"#), "{req}");
    }

    /// Eight identical searches at once reach the catalogue once and all get
    /// its answer; the next search after they finish asks again.
    #[tokio::test]
    async fn identical_searches_in_flight_share_one_request() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}/search", listener.local_addr().unwrap());
        let hits = std::sync::Arc::new(AtomicUsize::new(0));
        let seen = hits.clone();
        tokio::spawn(async move {
            loop {
                let (mut sock, _) = listener.accept().await.unwrap();
                let seen = seen.clone();
                tokio::spawn(async move {
                    let mut buf = vec![0u8; 8192];
                    let _ = sock.read(&mut buf).await;
                    seen.fetch_add(1, Ordering::SeqCst);
                    tokio::time::sleep(Duration::from_millis(300)).await;
                    let text = json!({"features": [{"id": "s1", "properties": {"datetime": "2026-10-20T06:00:00Z"}}]}).to_string();
                    let resp = format!(
                        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{text}",
                        text.len()
                    );
                    let _ = sock.write_all(resp.as_bytes()).await;
                });
            }
        });
        let cli = Client::new();
        let window = "2026-10-12T00:00:00Z/2026-10-27T00:00:00Z";
        let all =
            futures_util::future::join_all((0..8).map(|_| {
                search_one_at(&cli, &base, "sentinel-1-rtc", -0.128, 51.508, window, None)
            }))
            .await;
        for got in &all {
            assert_eq!(got.as_ref().unwrap().as_ref().unwrap().id, "s1");
        }
        assert_eq!(
            hits.load(Ordering::SeqCst),
            1,
            "one request for eight searches"
        );
        search_one_at(&cli, &base, "sentinel-1-rtc", -0.128, 51.508, window, None)
            .await
            .unwrap();
        assert_eq!(
            hits.load(Ordering::SeqCst),
            2,
            "a finished search is not kept"
        );
    }

    /// A caller dropped before the answer leaves no entry behind: the key
    /// carries a window built from now, so nothing would ever reuse it.
    #[tokio::test]
    async fn a_dropped_search_leaves_nothing_in_flight() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}/search", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            let mut held = Vec::new();
            for conn in listener.incoming().flatten() {
                held.push(conn);
            }
        });
        let cli = Client::new();
        let window = "2026-10-12T00:00:00Z/2026-10-27T00:00:00Z";
        let gave_up = tokio::time::timeout(
            Duration::from_millis(300),
            search_one_at(&cli, &base, "sentinel-1-rtc", -0.128, 51.508, window, None),
        )
        .await;
        assert!(gave_up.is_err(), "the catalogue never answers");
        let left = SEARCHES_IN_FLIGHT
            .lock()
            .unwrap()
            .keys()
            .filter(|k| k.starts_with(&base))
            .count();
        assert_eq!(left, 0, "the dropped search's entry is gone");
    }

    #[test]
    fn a_rate_limit_is_recognised_in_either_dialect() {
        assert!(is_rate_limit(429, ""));
        assert!(is_rate_limit(
            403,
            "You have exceeded a rate limit. Contact planetarycomputer@microsoft.com"
        ));
        assert!(!is_rate_limit(403, "Forbidden"));
        stac_cool_down("https://stac.invalid/search", Duration::from_secs(30));
        assert!(stac_cooling("https://stac.invalid/search").is_some());
        assert!(stac_cooling("https://other.invalid/search").is_none());
    }

    #[test]
    fn a_footprint_answers_the_point_question_a_search_would() {
        let feat = json!({
            "id": "S2B_43PGQ_20260920_0_L2A",
            "geometry": {"type": "Polygon", "coordinates": [[
                [77.0, 12.0], [78.0, 12.0], [78.0, 13.0], [77.4, 13.0], [77.0, 12.0]
            ]]},
            "properties": {"datetime": "2026-09-20T05:20:00Z"},
            "assets": {}
        });
        let it = parse_stac_feature(&feat, "sentinel-2-l2a");
        assert_eq!(it.footprint_contains(77.6, 12.97), Some(true));
        // Inside the bbox, outside the swath edge: a bbox filter would say yes.
        assert_eq!(it.footprint_contains(77.05, 12.9), Some(false));
        let multi = json!({"id": "x", "geometry": {"type": "MultiPolygon", "coordinates": [
            [[[179.0, 0.0], [180.0, 0.0], [180.0, 1.0], [179.0, 1.0], [179.0, 0.0]]],
            [[[-180.0, 0.0], [-179.0, 0.0], [-179.0, 1.0], [-180.0, 1.0], [-180.0, 0.0]]]
        ]}, "properties": {}});
        let m = parse_stac_feature(&multi, "sentinel-2-l2a");
        assert_eq!(m.footprint_contains(-179.5, 0.5), Some(true));
        let bare = parse_stac_feature(&json!({"id": "y", "properties": {}}), "c");
        assert_eq!(bare.footprint_contains(0.0, 0.0), None);
    }

    #[test]
    fn parses_the_s2_processing_baseline_property() {
        // Property shape as Element84 publishes it on a sentinel-2-l2a item.
        let feat = json!({
            "id": "S2C_30UXC_20260425_0_L2A",
            "properties": {
                "datetime": "2026-04-25T11:16:19Z",
                "eo:cloud_cover": 3.1,
                "proj:epsg": 32630,
                "s2:processing_baseline": "05.11"
            },
            "assets": {"red": {"href": "https://example.invalid/B04.tif"}}
        });
        let item = parse_stac_feature(&feat, "sentinel-2-l2a");
        assert_eq!(item.processing_baseline.as_deref(), Some("05.11"));
        assert_eq!(
            s2_baseline_has_boa_offset(item.processing_baseline.as_deref()),
            Some(true)
        );
        assert_eq!(item.snow_ice_percentage, None);
    }

    #[test]
    fn parses_the_s2_snow_ice_percentage_property() {
        // Planetary Computer's item for the London scene of 2022-12-14.
        let feat = json!({
            "id": "S2B_MSIL2A_20221214T110349_R094_T30UYC_20221214T210520",
            "properties": {
                "datetime": "2022-12-14T11:03:49.024000Z",
                "eo:cloud_cover": 35.308054,
                "s2:snow_ice_percentage": 26.963732
            },
            "assets": {}
        });
        let item = parse_stac_feature(&feat, "sentinel-2-l2a");
        assert_eq!(item.snow_ice_percentage, Some(26.963732));
    }

    #[test]
    fn missing_processing_baseline_stays_unknown_not_defaulted() {
        // Collections other than Sentinel-2 (and early L2A items) omit the
        // property. It must read back as "unknown", never as a guessed
        // baseline: a wrong guess silently biases every index.
        let feat = json!({
            "id": "S1A_IW_GRDH_20260425",
            "properties": {"datetime": "2026-04-25T11:16:19Z", "proj:epsg": 32630},
            "assets": {}
        });
        let item = parse_stac_feature(&feat, "sentinel-1-rtc");
        assert_eq!(item.processing_baseline, None);
        assert_eq!(s2_baseline_has_boa_offset(None), None);
    }

    #[test]
    fn the_scene_carries_the_sun_that_lit_it() {
        // Values as Element84 publishes them on a sentinel-2-l2a item over
        // Gujarat on 2026-09-13, read off the live catalogue.
        let feat = json!({
            "id": "S2C_42QZK_20260913_0_L2A",
            "properties": {
                "datetime": "2026-09-13T05:52:56.755000Z",
                "eo:cloud_cover": 3.1,
                "proj:epsg": 32642,
                "view:sun_azimuth": 133.236_439_892_155,
                "view:sun_elevation": 64.486_849_236_483_69,
                "view:azimuth": 122.890_585_028_847_7,
                "view:incidence_angle": 3.545_566_870_643_658_5
            },
            "assets": {"red": {"href": "https://example.invalid/B04.tif"}}
        });
        let item = parse_stac_feature(&feat, "sentinel-2-l2a");
        assert_eq!(item.sun_azimuth, Some(133.236_439_892_155));
        assert_eq!(item.sun_elevation, Some(64.486_849_236_483_69));
        assert_eq!(item.view_azimuth, Some(122.890_585_028_847_7));
        assert_eq!(item.view_incidence, Some(3.545_566_870_643_658_5));

        // What the geometry buys: a 24 m tree at this sun casts 11.4 m, which
        // is one Sentinel-2 pixel of shadow. The same tree at a 20 degree
        // winter sun casts 66 m. A check that assumes one of those and reads
        // the other is not a check.
        let len = |h: f64, elev_deg: f64| h / elev_deg.to_radians().tan();
        let summer = len(24.0, item.sun_elevation.unwrap());
        assert!(
            (11.0..12.0).contains(&summer),
            "shadow at a 64 degree sun: {summer:.1} m"
        );
        assert!(len(24.0, 20.0) > 60.0);
    }

    /// Planetary Computer's landsat-c2-l2 items, as served on 2026-10-29:
    /// every surface-reflectance asset states its scale and offset, and the
    /// QA band states neither.
    #[test]
    fn an_asset_keeps_the_scale_and_offset_its_raster_bands_state() {
        let feat = json!({
            "id": "LC09_L2SP_148039_20240211_02_T1",
            "properties": {"datetime": "2024-02-11T05:31:06Z", "platform": "landsat-9", "proj:epsg": 32643},
            "assets": {
                "red": {"href": "https://example.invalid/SR_B4.TIF",
                        "raster:bands": [{"scale": 2.75e-05, "nodata": 0, "offset": -0.2, "data_type": "uint16"}]},
                "qa_pixel": {"href": "https://example.invalid/QA_PIXEL.TIF",
                             "raster:bands": [{"unit": "bit index", "nodata": 1, "data_type": "uint16"}]},
                "only_scale": {"href": "https://example.invalid/x.TIF", "raster:bands": [{"scale": 0.01}]}
            }
        });
        let item = parse_stac_feature(&feat, "landsat-c2-l2");
        assert_eq!(item.asset_scale_offset.get("red"), Some(&(2.75e-05, -0.2)));
        assert_eq!(item.asset_scale_offset.get("qa_pixel"), None);
        assert_eq!(
            item.asset_scale_offset.get("only_scale"),
            Some(&(0.01, 0.0))
        );
        assert_eq!(item.platform.as_deref(), Some("landsat-9"));
        assert_eq!(item.epsg, Some(32643));
    }

    #[test]
    fn a_catalogue_without_the_angles_reports_none_not_noon() {
        // Sentinel-1 publishes no sun, and a radar scene is not lit by one.
        // The fields must read back absent: a defaulted azimuth points every
        // shadow in the same wrong direction and nothing in the response says
        // the number was invented.
        let feat = json!({
            "id": "S1A_IW_GRDH_20260425",
            "properties": {"datetime": "2026-04-25T11:16:19Z", "proj:epsg": 32630},
            "assets": {}
        });
        let item = parse_stac_feature(&feat, "sentinel-1-rtc");
        assert_eq!(item.sun_azimuth, None);
        assert_eq!(item.sun_elevation, None);
        assert_eq!(item.view_azimuth, None);
        assert_eq!(item.view_incidence, None);
    }

    #[test]
    fn boa_offset_applies_from_baseline_04_00_onward() {
        // The 2022-01-25 boundary: 03.01 has no offset, 04.00 is the first
        // baseline that does, and every later baseline keeps it.
        assert_eq!(s2_baseline_has_boa_offset(Some("02.07")), Some(false));
        assert_eq!(s2_baseline_has_boa_offset(Some("03.01")), Some(false));
        assert_eq!(s2_baseline_has_boa_offset(Some("04.00")), Some(true));
        assert_eq!(s2_baseline_has_boa_offset(Some("05.11")), Some(true));
    }

    /// Each case is an item whose DNs were read against Planetary Computer's
    /// for the same acquisition and pixel (2026-11-06).
    #[test]
    fn element84_kept_the_offset_on_its_first_04_00_items() {
        let off = |b: Option<&str>, t: &str| element84_dn_offset(b, t);
        // S2B_43RGM_20220218_0_L2A and S2B_60VVP_20220212_0_L2A: ES = PC.
        assert_eq!(
            off(Some("04.00"), "2022-02-18T05:40:57.197000Z"),
            Some(-1000.0)
        );
        assert_eq!(off(Some("04.00"), "2022-02-12T23:10:00Z"), Some(-1000.0));
        // S2B_43RGM_20220228_0_L2A and S2A_45QXF_20220228: harmonised, but the
        // change happened in these hours, so the two days are refused.
        assert_eq!(off(Some("04.00"), "2022-02-28T05:41:00Z"), None);
        assert_eq!(off(Some("04.00"), "2022-02-27T05:21:00Z"), None);
        // From March 2022 every item read was harmonised.
        assert_eq!(off(Some("04.00"), "2022-03-05T05:41:07Z"), Some(0.0));
        assert_eq!(off(Some("05.12"), "2026-02-22T05:41:05Z"), Some(0.0));
        // S2B_60VVP_20220212_2_L2A: reprocessed (05.11) years later, harmonised.
        assert_eq!(off(Some("05.11"), "2022-02-12T23:10:00Z"), Some(0.0));
        // Before baseline 04.00 there was no offset to keep.
        assert_eq!(off(Some("03.01"), "2022-01-24T05:41:00Z"), Some(0.0));
        assert_eq!(off(None, "2021-06-01T05:41:00Z"), Some(0.0));
        // In the early period an item that states no baseline is unknown.
        assert_eq!(off(None, "2022-02-10T05:41:00Z"), None);
    }

    #[test]
    fn only_element84_serves_harmonised_s2_dns() {
        // The invariant the Sentinel-2 value path is built on. Element84
        // removes ESA's BOA_ADD_OFFSET before publishing, so `DN * 1e-4` is
        // correct with no offset term. MPC serves ESA's DNs verbatim, so the
        // same arithmetic is wrong there by 0.1 reflectance per band.
        assert!(s2_dn_is_harmonised(STAC_ELEMENT84_V1));
        assert!(!s2_dn_is_harmonised(STAC_MPC_V1));
        // Anything unrecognised is not assumed harmonised.
        assert!(!s2_dn_is_harmonised(
            "https://stac.example.invalid/v1/search"
        ));
    }

    #[test]
    fn ndvi_is_scale_invariant_but_not_offset_invariant() {
        // Why the provider assertion exists rather than a comment. Synthetic
        // DNs (not a measurement): a canopy-like NIR/red pair.
        let ndvi = |nir: f64, red: f64| (nir - red) / (nir + red);
        let (nir_dn, red_dn) = (3000.0, 1000.0);
        let truth = ndvi(nir_dn * 1e-4, red_dn * 1e-4);
        // Scale cancels: the DN-domain ratio equals the reflectance-domain one.
        assert!((ndvi(nir_dn, red_dn) - truth).abs() < 1e-12);
        // Offset does not cancel. Reading ESA-offset DNs (what MPC serves)
        // as if they were harmonised biases NDVI toward zero.
        let biased = ndvi(
            (nir_dn - S2_BOA_ADD_OFFSET_DN) * 1e-4,
            (red_dn - S2_BOA_ADD_OFFSET_DN) * 1e-4,
        );
        assert!(
            biased.abs() < truth.abs(),
            "unremoved BOA offset must pull NDVI toward zero: biased={biased} truth={truth}"
        );
        // Removing the offset recovers the truth exactly.
        let corrected = ndvi(
            ((nir_dn - S2_BOA_ADD_OFFSET_DN) + S2_BOA_ADD_OFFSET_DN) * 1e-4,
            ((red_dn - S2_BOA_ADD_OFFSET_DN) + S2_BOA_ADD_OFFSET_DN) * 1e-4,
        );
        assert!((corrected - truth).abs() < 1e-12);
    }

    #[test]
    fn rfc3339_utc_parses_the_mpc_expiry_shape() {
        // The exact `msft:expiry` string observed live from the sign
        // endpoint. Epoch checked against days_from_civil so the test is
        // self-contained (no chrono).
        let unix = parse_rfc3339_utc_to_unix("2026-07-05T14:37:25Z").unwrap();
        let expected = days_from_civil(2026, 7, 5) * 86_400 + 14 * 3600 + 37 * 60 + 25;
        assert_eq!(unix, expected);
    }

    #[test]
    fn rfc3339_epoch_and_fractional_and_lowercase_t_and_z() {
        assert_eq!(parse_rfc3339_utc_to_unix("1970-01-01T00:00:00Z"), Some(0));
        // Fractional seconds are dropped; lowercase 't'/'z' accepted.
        assert_eq!(
            parse_rfc3339_utc_to_unix("2026-07-05t14:37:25.512z"),
            parse_rfc3339_utc_to_unix("2026-07-05T14:37:25Z"),
        );
        // Seconds are optional (RFC 3339 partial-time).
        assert_eq!(
            parse_rfc3339_utc_to_unix("2026-07-05T14:37Z"),
            parse_rfc3339_utc_to_unix("2026-07-05T14:37:00Z"),
        );
    }

    #[test]
    fn rfc3339_rejects_zoned_and_malformed() {
        // Non-UTC offsets must be refused, not silently read as UTC —
        // otherwise the caller would cache against a wrong instant.
        assert_eq!(parse_rfc3339_utc_to_unix("2026-07-05T14:37:25+05:30"), None);
        assert_eq!(parse_rfc3339_utc_to_unix("2026-07-05T14:37:25-05:00"), None);
        // Garbage / missing fields fall back (caller uses SAS_FALLBACK_TTL).
        assert_eq!(parse_rfc3339_utc_to_unix(""), None);
        assert_eq!(parse_rfc3339_utc_to_unix("2026-07-05"), None);
        assert_eq!(parse_rfc3339_utc_to_unix("2026-13-05T00:00:00Z"), None);
        assert_eq!(parse_rfc3339_utc_to_unix("2026-07-05T24:00:00Z"), None);
    }

    /// The core of issue #8: a token with less real lifetime than the old
    /// hardcoded 50-min TTL must yield a `valid_for` that refreshes *before*
    /// the true expiry, never after. This exercises the same arithmetic the
    /// success path runs, without a network round-trip.
    #[test]
    fn valid_for_refreshes_before_a_45min_token_expires() {
        let derive = |remaining_secs: i64| -> Duration {
            Duration::from_secs(remaining_secs as u64)
                .saturating_sub(SAS_REFRESH_MARGIN)
                .clamp(SAS_MIN_TTL, SAS_MAX_TTL)
        };
        // Live-observed ~45-min token: refresh at 40 min, 5 min before expiry.
        assert_eq!(derive(45 * 60), Duration::from_secs(40 * 60));
        // A token already inside the refresh margin is floored, not zero, so
        // it's still served briefly instead of triggering a refetch storm.
        assert_eq!(derive(3 * 60), SAS_MIN_TTL);
        // A suspiciously long expiry is capped so over-caching can't recur.
        assert_eq!(derive(6 * 3600), SAS_MAX_TTL);
        // Crucially: the derived TTL is always strictly less than the token's
        // real remaining lifetime for anything longer than the margin.
        for mins in [10, 20, 30, 44, 45, 50] {
            let remaining = Duration::from_secs(mins * 60);
            assert!(
                derive((mins * 60) as i64) < remaining,
                "valid_for must be < real lifetime for a {mins}-min token"
            );
        }
    }
}
