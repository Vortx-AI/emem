//! SoilGrids from ISRIC's map server.
//!
//! The query service at rest.isric.org answers one point, takes from 2 to
//! over 40 seconds, and asks for few calls. The map server holds the same
//! rasters and cuts a small window out of one in under a second. It stands
//! in when the query service is late, and it finds the nearest soil to a
//! place in a town, where the map is blank.

use serde_json::{json, Value as JsonValue};
use std::io::Read;

const TIMEOUT: std::time::Duration = std::time::Duration::from_secs(8);
/// A window is one tile of this size at most, so one read decodes it.
const TILE: usize = 256;
pub(crate) const DEPTHS: [&str; 3] = ["0-5cm", "5-15cm", "15-30cm"];
const STATS: [&str; 3] = ["mean", "Q0.05", "Q0.95"];

/// What the stored whole numbers are divided by, from ISRIC's own table.
fn d_factor(property: &str) -> Option<f64> {
    match property {
        "phh2o" | "soc" | "clay" | "sand" => Some(10.0),
        "bdod" | "nitrogen" => Some(100.0),
        _ => None,
    }
}

/// A window of one layer. A stored value of 0 or less is "no value".
#[derive(Debug)]
pub(crate) struct Window {
    width: usize,
    height: usize,
    west: f64,
    north: f64,
    dlng: f64,
    dlat: f64,
    data: Vec<i16>,
}

pub(crate) fn url(property: &str, layer: &str, lat: f64, lng: f64, half: f64) -> String {
    let crs = "http://www.opengis.net/def/crs/EPSG/0/4326";
    format!(
        "https://maps.isric.org/mapserv?map=/map/{property}.map&SERVICE=WCS&VERSION=2.0.1\
         &REQUEST=GetCoverage&COVERAGEID={property}_{layer}&FORMAT=GEOTIFF_INT16\
         &SUBSET=long({:.4},{:.4})&SUBSET=lat({:.4},{:.4})&SUBSETTINGCRS={crs}&OUTPUTCRS={crs}",
        lng - half,
        lng + half,
        lat - half,
        lat + half
    )
}

/// One deflated 16-bit tile with horizontal differencing, which is what the
/// map server sends for a window this small. Anything else is an error.
fn decode(b: &[u8]) -> Option<Window> {
    let u16_at = |o: usize| Some(u16::from_le_bytes(b.get(o..o + 2)?.try_into().ok()?));
    let u32_at = |o: usize| Some(u32::from_le_bytes(b.get(o..o + 4)?.try_into().ok()?));
    let f64_at = |o: usize| Some(f64::from_le_bytes(b.get(o..o + 8)?.try_into().ok()?));
    if b.get(..4)? != b"II*\0" {
        return None;
    }
    let ifd = u32_at(4)? as usize;
    let tag = |id: u16| {
        (0..usize::from(u16_at(ifd)?)).find_map(|i| {
            let e = ifd + 2 + i * 12;
            (u16_at(e)? == id).then_some(e)
        })
    };
    let int = |id: u16| {
        let e = tag(id)?;
        match (u16_at(e + 2)?, u32_at(e + 4)?) {
            (3, 1) => Some(usize::from(u16_at(e + 8)?)),
            (4, 1) => Some(u32_at(e + 8)? as usize),
            _ => None,
        }
    };
    let (width, height) = (int(256)?, int(257)?);
    let layout = [(258, 16), (259, 8), (317, 2), (322, TILE), (323, TILE)];
    if width > TILE || height > TILE || layout.iter().any(|(t, v)| int(*t) != Some(*v)) {
        return None;
    }
    let (at, len) = (int(324)?, int(325)?);
    let mut raw = Vec::new();
    flate2::read::ZlibDecoder::new(b.get(at..at.checked_add(len)?)?)
        .take((TILE * TILE * 2) as u64)
        .read_to_end(&mut raw)
        .ok()?;
    if raw.len() != TILE * TILE * 2 {
        return None;
    }
    let mut data = Vec::with_capacity(width * height);
    for row in raw.as_chunks::<{ TILE * 2 }>().0.iter().take(height) {
        let mut v = 0i16;
        for px in row.as_chunks::<2>().0.iter().take(width) {
            v = v.wrapping_add(i16::from_le_bytes([px[0], px[1]]));
            data.push(v);
        }
    }
    let scale = u32_at(tag(33550)? + 8)? as usize;
    let tie = u32_at(tag(33922)? + 8)? as usize;
    Some(Window {
        width,
        height,
        west: f64_at(tie + 24)?,
        north: f64_at(tie + 32)?,
        dlng: f64_at(scale)?,
        dlat: f64_at(scale + 8)?,
        data,
    })
}

impl Window {
    pub(crate) fn at(&self, lat: f64, lng: f64) -> Option<i16> {
        let (c, r) = (
            (lng - self.west) / self.dlng,
            (self.north - lat) / self.dlat,
        );
        if c < 0.0 || r < 0.0 || c as usize >= self.width || r as usize >= self.height {
            return None;
        }
        Some(self.data[r as usize * self.width + c as usize]).filter(|v| *v > 0)
    }

    /// Whether the pixel and the eight around it all have a value. The window
    /// is resampled, so at the edge of a blank area the exact read at the same
    /// point can fall on the blank side.
    fn inside(&self, i: usize) -> bool {
        let (r, c) = (i / self.width, i % self.width);
        (1..self.height - 1).contains(&r)
            && (1..self.width - 1).contains(&c)
            && (r - 1..=r + 1).all(|r| (c - 1..=c + 1).all(|c| self.data[r * self.width + c] > 0))
    }

    /// The pixel nearest to a place that has a value on all sides, or with no
    /// such pixel the nearest with a value: its centre and its distance in km.
    pub(crate) fn nearest(&self, lat: f64, lng: f64) -> Option<(f64, f64, f64)> {
        let squeeze = lat.to_radians().cos();
        (0..self.data.len())
            .filter(|i| self.data[*i] > 0)
            .map(|i| {
                let la = self.north - ((i / self.width) as f64 + 0.5) * self.dlat;
                let lo = self.west + ((i % self.width) as f64 + 0.5) * self.dlng;
                let km = (la - lat).hypot((lo - lng) * squeeze) * 111.2;
                (la, lo, km, !self.inside(i))
            })
            .min_by(|a, b| a.3.cmp(&b.3).then(a.2.total_cmp(&b.2)))
            .map(|(la, lo, km, _)| (la, lo, km))
    }
}

pub(crate) async fn window(
    property: &str,
    layer: &str,
    lat: f64,
    lng: f64,
    half: f64,
) -> Result<Window, String> {
    let read = async {
        let r = crate::reqwest_client()
            .get(url(property, layer, lat, lng, half))
            .header("user-agent", emem_core::outbound::user_agent())
            .send()
            .await
            .map_err(|e| format!("soil map server: {e}"))?;
        let status = r.status();
        let b = r
            .bytes()
            .await
            .map_err(|e| format!("soil map server: {e}"))?;
        decode(&b).ok_or_else(|| format!("soil map server sent no window (status {status})"))
    };
    tokio::time::timeout(TIMEOUT, read)
        .await
        .unwrap_or_else(|_| {
            Err(format!(
                "soil map server: no answer in {} s",
                TIMEOUT.as_secs()
            ))
        })
}

/// The answer of the query service for one point, put together from the same
/// layers of the map server, so that one reader serves both.
pub(crate) async fn point(property: &str, lat: f64, lng: f64) -> Result<JsonValue, String> {
    let d = d_factor(property).ok_or_else(|| format!("no unit factor for {property}"))?;
    let reads = DEPTHS.iter().flat_map(|depth| {
        STATS.iter().map(move |stat| async move {
            let w = window(property, &format!("{depth}_{stat}"), lat, lng, 0.01).await;
            match w {
                Ok(w) => Ok(w.at(lat, lng)),
                // ISRIC's quantile layers can fail while the mean answers. The
                // reading then has no interval.
                Err(_) if *stat != "mean" => Ok(None),
                Err(e) => Err(e),
            }
        })
    });
    let v = futures_util::future::try_join_all(reads).await?;
    let depths: Vec<JsonValue> = DEPTHS
        .iter()
        .zip(v.as_chunks::<3>().0)
        .map(|(label, v)| json!({"label": label, "values": {"mean": v[0], "Q0.05": v[1], "Q0.95": v[2]}}))
        .collect();
    Ok(json!({"properties": {"layers": [{
        "name": property,
        "unit_measure": {"d_factor": d},
        "depths": depths,
    }]}}))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A window over Delhi as the map server sent it on 17 December 2026.
    const DELHI: &[u8] = include_bytes!("../testdata/soilgrids_phh2o_delhi.tif");

    #[test]
    fn a_town_is_blank_and_the_land_around_it_is_not() {
        let w = decode(DELHI).unwrap();
        assert_eq!((w.width, w.height, w.data.len()), (115, 100, 11_500));
        assert_eq!(w.at(28.61, 77.21), None);
        let (lat, lng, km) = w.nearest(28.61, 77.21).unwrap();
        let ph = f64::from(w.at(lat, lng).unwrap()) / 10.0;
        assert!((6.5..9.0).contains(&ph), "{ph}");
        assert!(km > 0.2 && km < 15.0, "{km}");
        assert_eq!(w.at(28.61, 80.0), None, "outside the window");
        for (la, lo) in [(0.0, w.dlng), (0.0, -w.dlng), (w.dlat, 0.0), (-w.dlat, 0.0)] {
            assert!(w.at(lat + la, lng + lo).is_some(), "soil on all sides");
        }
    }

    #[test]
    fn a_damaged_window_is_an_error() {
        assert!(decode(b"").is_none() && decode(b"<xml>error</xml>").is_none());
        for n in [4, 8, 200, 400, DELHI.len() - 1] {
            assert!(decode(&DELHI[..n]).is_none(), "cut at {n}");
        }
    }
}
