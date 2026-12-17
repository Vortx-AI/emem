//! "Is this soil good for wheat?" and "what can I grow here?".
//!
//! [`emem_core::crops`] holds the crop limits and the rule. This module reads
//! the place: soil pH from the recall, and the daily temperature and rain of
//! the last full years from their signed records. Each year is judged on its
//! own and the middle one answers, so one odd year does not.

use crate::ask_formula::number;
use crate::{rain_series, soil_window, temperature_series, AppState};
use emem_core::crops::{
    crops, grade, season, share, stretches, verdict, Crop, CropQuestion, Grade, Limits, Stretch,
    Verdict,
};
use serde_json::{json, Value as JsonValue};

pub(crate) const KEY: &str = "crop_suitability_ecocrop@1";
pub(crate) const PH_BAND: &str = "soilgrids.phh2o_0_30cm";
/// How long ask waits for a year of daily records.
const READ_CAP: std::time::Duration = std::time::Duration::from_secs(25);
/// How many full years are judged.
const YEARS: i64 = 5;
/// A year with fewer days than this is not used.
const MIN_DAYS: usize = 360;
/// From this score on EcoCrop's classes say "suitable". Below it is marginal.
const GOOD: u32 = 40;
/// How many crops a list names.
const SHOWN: usize = 12;
/// Half the side of the window in which the nearest soil is looked for, in
/// degrees: about 12 km.
const SOIL_HALF_DEG: f64 = 0.11;
/// How long ask waits for one soil value.
const SOIL_READ_CAP: std::time::Duration = std::time::Duration::from_secs(16);

/// A soil value at the place or on the nearest land that has one.
pub(crate) struct Soil {
    pub(crate) value: f64,
    pub(crate) unit: Option<String>,
    pub(crate) cid: Option<String>,
    /// Distance from the place, km. 0 at the place.
    pub(crate) km: f64,
}

/// `Ok(None)` when the map has no value there, `Err` when it did not answer.
async fn read_soil(s: &AppState, cell: String, band: &str) -> Result<Option<Soil>, ()> {
    let req = emem_primitives::recall::RecallReq {
        cell,
        bands: Some(vec![band.to_string()]),
        tslot: None,
        ..Default::default()
    };
    let read = crate::recall_with_auto_materialize(&req, s);
    let (resp, _) = tokio::time::timeout(SOIL_READ_CAP, read)
        .await
        .map_err(|_| ())?
        .map_err(|_| ())?;
    let unit = resp.facts.iter().find_map(|f| match f {
        emem_fact::Fact::Primary(p) if p.band == band => p.unit.clone(),
        _ => None,
    });
    let found = crate::newest_finite_scalar(&resp.facts, &resp.receipt.fact_cids, band).map(
        |(value, cid)| Soil {
            value,
            unit,
            cid,
            km: 0.0,
        },
    );
    // A map with no value there signs an absence. No fact at all is no answer.
    match found.is_none() && resp.facts.is_empty() {
        true => Err(()),
        false => Ok(found),
    }
}

/// The soil map is blank in towns, and people name towns. So the nearest land
/// with a value answers, and the answer gives the distance.
/// Every layer of the map is blank in the same places, so pH finds the land.
pub(crate) async fn soil(s: &AppState, cell: &str, band: &str) -> Result<Soil, String> {
    let late = || "the soil map did not answer in time, so ask again in a minute".to_string();
    let at = emem_codec::latlng_from_cell64(cell).map_err(|e| e.to_string())?;
    let (lat, lng) = (at.lat_deg, at.lng_deg);
    let near = soil_window::window("phh2o", "0-5cm_mean", lat, lng, SOIL_HALF_DEG).await;
    // The place itself when the map has it, then the nearest land inside the
    // mapped area.
    let mut tries: Vec<(String, f64)> = Vec::new();
    let here = near.as_ref().map_or(true, |w| w.at(lat, lng).is_some());
    if here {
        tries.push((cell.to_string(), 0.0));
    }
    if let Some((la, lo, km)) = near.ok().and_then(|w| w.nearest(lat, lng)) {
        tries.push((emem_codec::geo::cell64_from_latlng(la, lo), km));
    }
    for (cell, km) in tries {
        if let Some(found) = read_soil(s, cell, band).await.map_err(|()| late())? {
            return Ok(Soil {
                km: (km * 10.0).round() / 10.0,
                ..found
            });
        }
    }
    Err("the soil map has no value within 12 km".into())
}

/// A signed daily record, reduced to what an answer cites.
struct Record {
    token: String,
    cid: String,
}

/// One full year at the place. An error says why a record is missing.
pub(crate) struct Year {
    year: i64,
    /// Mean and lowest temperature of each day, °C.
    temps: Result<(Vec<f64>, Vec<f64>, Record), String>,
    /// Rain of the year, mm.
    rain: Result<(f64, Record), String>,
}

fn daily(v: &JsonValue, field: &str) -> Result<(Vec<f64>, Record), String> {
    let days: Vec<f64> = v["days"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|d| d[field].as_f64())
        .collect();
    if days.len() < MIN_DAYS {
        return Err(format!("the record holds {} days of the year", days.len()));
    }
    let text = |k: &str| v[k].as_str().unwrap_or_default().to_string();
    Ok((
        days,
        Record {
            token: text("token"),
            cid: text("derivation_cid"),
        },
    ))
}

/// The last full years, oldest first.
pub(crate) async fn last_years(s: &AppState, cell: &str, now_unix: i64) -> Vec<Year> {
    let this = crate::iso8601_utc(now_unix.max(0) as u64)
        .get(..4)
        .and_then(|y| y.parse::<i64>().ok())
        .unwrap_or(1970);
    futures_util::future::join_all((this - YEARS..this).map(|y| one_year(s, cell, y))).await
}

async fn one_year(s: &AppState, cell: &str, year: i64) -> Year {
    let (start, end) = (format!("{year}-01-01"), format!("{year}-12-31"));
    let temps = temperature_series::TemperatureSeriesReq {
        lat: None,
        lng: None,
        cell: Some(cell.to_string()),
        start: Some(start.clone()),
        end: Some(end.clone()),
        past_days: None,
        forecast_days: None,
        base_c: None,
        method: None,
        cap_c: None,
        heat_c: None,
        climatology_years: Some(0),
    };
    let rain = rain_series::RainSeriesReq {
        lat: None,
        lng: None,
        cell: Some(cell.to_string()),
        start: Some(start),
        end: Some(end),
        past_days: None,
        forecast_days: None,
        climatology_years: Some(0),
    };
    let late = || format!("it did not answer within {} s", READ_CAP.as_secs());
    let (t, r) = tokio::join!(
        tokio::time::timeout(READ_CAP, temperature_series::temperature_series(temps, s)),
        tokio::time::timeout(READ_CAP, rain_series::rain_series(rain, s)),
    );
    let t = t
        .map_err(|_| late())
        .and_then(|x| x.map_err(|e| e.1.message));
    let r = r
        .map_err(|_| late())
        .and_then(|x| x.map_err(|e| e.1.message));
    Year {
        year,
        temps: t.and_then(|v| {
            let ((mean, rec), (low, _)) = (daily(&v, "tmean_c")?, daily(&v, "tmin_c")?);
            match mean.len() == low.len() {
                true => Ok((mean, low, rec)),
                false => Err("its days do not match".into()),
            }
        }),
        rain: r
            .and_then(|v| daily(&v, "mm"))
            .map(|(d, rec)| (d.iter().sum(), rec)),
    }
}

/// One crop at the place.
struct Judged {
    crop: &'static Crop,
    grades: [Grade; 3],
    verdict: Verdict,
    /// 0 to 100: the weakest of soil, rain and the worst month.
    score: Option<u32>,
    /// First day of the best season, counted from 1 January, and the season.
    season: Option<(usize, Stretch)>,
}

fn judge(crop: &'static Crop, ph: Option<f64>, year: &Year) -> Judged {
    let (mean, low): (&[f64], &[f64]) = match &year.temps {
        Ok((m, l, _)) => (m, l),
        Err(_) => (&[], &[]),
    };
    let all = stretches(crop, mean, low);
    let t = season(&crop.temp_c, crop.kill_c, &all);
    // Of the seasons with that grade, the one whose months are nearest to the
    // best range.
    let off = |s: &Stretch| {
        s.months
            .iter()
            .map(|m| (crop.temp_c.1 - m).max(m - crop.temp_c.2).max(0.0))
            .sum::<f64>()
    };
    let middle = f64::midpoint(crop.temp_c.1, crop.temp_c.2);
    let spread = |s: &Stretch| s.months.iter().map(|m| (m - middle).abs()).sum::<f64>();
    let best = all
        .into_iter()
        .enumerate()
        .filter(|(_, s)| s.grade(&crop.temp_c, crop.kill_c) == t)
        .min_by(|a, b| {
            off(&a.1)
                .total_cmp(&off(&b.1))
                .then(spread(&a.1).total_cmp(&spread(&b.1)))
        });
    let grades = [
        grade(&crop.soil_ph, ph),
        t,
        grade(&crop.rain_mm, year.rain.as_ref().ok().map(|r| r.0)),
    ];
    let month = best.as_ref().map(|(_, s)| match s.killed(crop.kill_c) {
        true => 0.0,
        false => s
            .months
            .iter()
            .map(|m| share(&crop.temp_c, *m))
            .fold(1.0, f64::min),
    });
    let score = ph
        .zip(month)
        .zip(year.rain.as_ref().ok())
        .map(|((ph, month), rain)| {
            let all = [
                share(&crop.soil_ph, ph),
                month,
                share(&crop.rain_mm, rain.0),
            ];
            (all.into_iter().fold(1.0, f64::min) * 100.0).round() as u32
        });
    Judged {
        score,
        crop,
        grades,
        verdict: verdict(grades[0], grades[1], grades[2]),
        season: best,
    }
}

impl Year {
    fn complete(&self) -> bool {
        self.temps.is_ok() && self.rain.is_ok()
    }
}

/// A crop over the years: the middle year, and the score of every year.
struct Typical<'a> {
    year: &'a Year,
    judged: Judged,
    scores: Vec<(i64, u32)>,
}

/// The year in the middle when the years are put in order of their score, the
/// lower one of two. A year with a missing record counts only when all do.
fn typical<'a>(crop: &'static Crop, ph: Option<f64>, years: &'a [Year]) -> Option<Typical<'a>> {
    let some = years.iter().any(Year::complete);
    let mut all: Vec<(&Year, Judged)> = years
        .iter()
        .filter(|y| !some || y.complete())
        .map(|y| (y, judge(crop, ph, y)))
        .collect();
    let scores = all
        .iter()
        .filter_map(|(y, j)| Some((y.year, j.score?)))
        .collect();
    all.sort_by_key(|(_, j)| (j.verdict != Verdict::No, j.score));
    let middle = all.len().checked_sub(1)? / 2;
    let (year, judged) = all.swap_remove(middle);
    Some(Typical {
        year,
        judged,
        scores,
    })
}

/// "2021 to 2025", or the one year.
fn span(years: &[i64]) -> String {
    match (years.iter().min(), years.iter().max()) {
        (Some(a), Some(b)) if a != b => format!("{a} to {b}"),
        (Some(a), _) => a.to_string(),
        _ => String::new(),
    }
}

fn month(day: usize) -> &'static str {
    const NAMES: [&str; 12] = [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ];
    NAMES[((day % 365) as f64 / 30.42) as usize % 12]
}

/// "soil pH 7.9 (best 6 to 7, limits 5.5 to 8.5)".
fn against(what: &str, l: &Limits) -> String {
    format!(
        "{what} (best {} to {}, limits {} to {})",
        number(l.1),
        number(l.2),
        number(l.0),
        number(l.3)
    )
}

fn capital(s: &str) -> String {
    let mut c = s.chars();
    c.next()
        .map(|f| f.to_uppercase().collect::<String>() + c.as_str())
        .unwrap_or_default()
}

pub(crate) struct Inputs<'a> {
    pub(crate) q: &'a str,
    pub(crate) form: &'a str,
    pub(crate) soil: &'a Result<Soil, String>,
    pub(crate) years: &'a [Year],
    pub(crate) place: &'a str,
    pub(crate) place_notes: &'a [String],
}

pub(crate) fn direct_answer(ask: &CropQuestion, inp: &Inputs) -> JsonValue {
    let soil = inp.soil.as_ref().ok();
    let ph = soil.map(|s| s.value);
    let some = inp.years.iter().any(Year::complete);
    let read: Vec<&Year> = inp.years.iter().filter(|y| !some || y.complete()).collect();
    let mut limits = inp.place_notes.to_vec();
    limits.extend(
        [
            "The crop limits are world-wide ones from FAO EcoCrop. A local variety can differ.",
            "It does not judge pests, waterlogging, soil depth, yield or profit, and it knows the killing frost of only some crops.",
        ]
        .map(String::from),
    );
    limits.push(format!(
        "Soil pH is a map value for about 250 m, not a soil test. Temperature and rain are those of {}. Each year is judged on its own, and the middle one is told.",
        span(&read.iter().map(|y| y.year).collect::<Vec<_>>())
    ));

    if let Some(s) = soil.filter(|s| s.km > 0.0) {
        limits.insert(
            0,
            format!(
                "The soil map has no value at the place itself, as in a town. The soil pH is from land {} km away.",
                s.km
            ),
        );
    }
    let mut missing = Vec::new();
    if let Err(e) = inp.soil {
        missing.push(e.clone());
    }
    for year in read.iter().filter(|y| !y.complete()).take(1) {
        for (what, e) in [
            ("temperature", year.temps.as_ref().err()),
            ("rain", year.rain.as_ref().err()),
        ] {
            if let Some(e) = e {
                missing.push(format!("the {} {what} record is missing: {e}", year.year));
            }
        }
    }

    let (verdict, sentence, detail) = match ask {
        CropQuestion::One(crop) => one(crop, ph, &missing, inp),
        CropQuestion::Several(list) => {
            let each: Vec<_> = list.iter().map(|c| one(c, ph, &missing, inp)).collect();
            let text: Vec<String> = each
                .iter()
                .zip(list)
                .map(|(e, c)| format!("{}: {}", capital(&c.name()), e.1))
                .collect();
            let shown: Vec<&JsonValue> = each.iter().filter_map(|e| e.2.get(0)).collect();
            ("listed", text.join(" "), json!(shown))
        }
        CropQuestion::Which => which(ph, &missing, inp),
    };
    let records: Vec<&Record> = read
        .iter()
        .flat_map(|y| {
            [
                y.temps.as_ref().ok().map(|t| &t.2),
                y.rain.as_ref().ok().map(|r| &r.1),
            ]
        })
        .flatten()
        .collect();
    json!({
        "schema": "emem.ask_direct.v1",
        "form": inp.form,
        "quantity": JsonValue::Null,
        "formula": KEY,
        "asked_time": JsonValue::Null,
        "verdict": verdict,
        "sentence": sentence,
        "crops": detail,
        "input_fact_cids": soil.and_then(|s| s.cid.as_deref()).into_iter()
            .chain(records.iter().map(|r| r.cid.as_str())).collect::<Vec<_>>(),
        "records": records.iter().map(|r| r.token.as_str()).collect::<Vec<_>>(),
        "limits": limits,
    })
}

fn brief(t: &Typical) -> JsonValue {
    let j = &t.judged;
    json!({"crop": j.crop.name(), "verdict": j.verdict, "score": j.score, "year": t.year.year})
}

fn detail(t: &Typical) -> JsonValue {
    let j = &t.judged;
    json!({
        "crop": j.crop.name(),
        "ecocrop_code": j.crop.ecocrop_code,
        "verdict": j.verdict,
        "score": j.score,
        "year": t.year.year,
        "score_by_year": t.scores.iter().map(|(y, s)| json!({"year": y, "score": s})).collect::<Vec<_>>(),
        "soil_ph": j.grades[0],
        "season_temperature": j.grades[1],
        "rain": j.grades[2],
        "season_months_c": j.season.as_ref().map(|s| {
            s.1.months.iter().map(|m| (m * 10.0).round() / 10.0).collect::<Vec<_>>()
        }),
        "coldest_night_c": j.season.as_ref().map(|s| s.1.coldest),
        "killing_night_c": j.crop.kill_c,
        "season_days": j.crop.season_days(),
    })
}

fn one(
    crop: &'static Crop,
    ph: Option<f64>,
    missing: &[String],
    inp: &Inputs,
) -> (&'static str, String, JsonValue) {
    let Some(t) = typical(crop, ph, inp.years) else {
        return (
            "cannot_tell",
            format!("Cannot tell: no year of weather was read at {}.", inp.place),
            json!([]),
        );
    };
    let (j, whole) = (&t.judged, t.year);
    let (name, place, year) = (crop.name(), inp.place, whole.year);
    let soil = inp.soil.as_ref().ok().map(|s| {
        let near = if s.km > 0.0 {
            format!(" on land {} km away", s.km)
        } else {
            String::new()
        };
        against(&format!("soil pH {}{near}", number(s.value)), &crop.soil_ph)
    });
    let heat = j.season.as_ref().map(|(from, s)| {
        if let Some(kill) = crop.kill_c.filter(|_| s.killed(crop.kill_c)) {
            return format!(
                "a night of {} °C in {year}, and {} °C kills it",
                number(s.coldest),
                number(kill)
            );
        }
        let (lo, hi) = s
            .months
            .iter()
            .fold((f64::INFINITY, f64::NEG_INFINITY), |a, m| {
                (a.0.min(*m), a.1.max(*m))
            });
        let days = crop.season_days();
        let span = if days >= 330 {
            format!("months of {year}")
        } else {
            format!(
                "months of its best season in {year}, {} to {},",
                month(*from),
                month(from + days - 1)
            )
        };
        against(
            &format!("{span} from {} to {} °C", number(lo), number(hi)),
            &crop.temp_c,
        )
    });
    let rain = whole.rain.as_ref().ok().map(|r| {
        against(
            &format!("{} mm of rain in {year}", number(r.0)),
            &crop.rain_mm,
        )
    });
    let all = [soil, heat, rain];
    let at = |g: &dyn Fn(Grade) -> bool| {
        all.iter()
            .zip(j.grades)
            .filter(|(_, x)| g(*x))
            .filter_map(|(t, _)| t.clone())
            .collect::<Vec<_>>()
    };
    let list = |v: Vec<String>| v.join("; ");
    let rest = |skip: &dyn Fn(Grade) -> bool| {
        let r = at(&|g| !skip(g));
        if r.is_empty() {
            String::new()
        } else {
            format!(" The rest is inside: {}.", list(r))
        }
    };
    let grows = inp
        .q
        .to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .any(|w| matches!(w, "grow" | "grown" | "plant" | "cultivate"));
    let (verdict, sentence) = match j.verdict {
        Verdict::Well => (
            "yes",
            format!(
                "Yes. {place} is well suited to {name}: {}.",
                list(at(&|_| true))
            ),
        ),
        Verdict::Can => {
            let out = |g| g == Grade::Can;
            let good = j.score.is_some_and(|s| s >= GOOD);
            let how = if good {
                "can grow"
            } else {
                "is near its limits"
            };
            // Valencia grows oranges and scores 0: the limits do not know that.
            let note = if good {
                ""
            } else {
                " These limits are for the species worldwide. Irrigation and local varieties can do better."
            };
            let (v, lead) = if grows && good {
                ("yes", "Yes")
            } else {
                ("partly", "Partly")
            };
            (
                v,
                format!(
                    "{lead}. {} {how} at {place}, with a score of {} of 100. Not at its best: {}.{}{note}",
                    capital(&name),
                    j.score.unwrap_or_default(),
                    list(at(&out)),
                    rest(&out)
                ),
            )
        }
        Verdict::No => (
            "no",
            format!(
                "No. {place} is outside what {name} can stand: {}.",
                list(
                    all[..2]
                        .iter()
                        .zip(j.grades)
                        .filter(|(_, g)| *g == Grade::Out)
                        .filter_map(|(t, _)| t.clone())
                        .collect()
                )
            ),
        ),
        Verdict::CannotTell if missing.is_empty() => {
            let dry = whole.rain.as_ref().is_ok_and(|r| r.0 < crop.rain_mm.0);
            let need = if dry {
                "It depends on irrigation"
            } else {
                "It depends on drainage and the season"
            };
            let out = |g| g == Grade::Out;
            (
                "cannot_tell",
                format!(
                    "{need}. The soil and the temperature at {place} allow {name}, but the rain does not: {}.{}",
                    list(at(&out)),
                    rest(&out)
                ),
            )
        }
        Verdict::CannotTell => (
            "cannot_tell",
            format!(
                "Cannot tell if {place} is good for {name}: {}.",
                missing.join("; ")
            ),
        ),
    };
    let scores = t.scores.iter().map(|s| s.1);
    let years = match (scores.clone().min(), scores.max()) {
        (Some(lo), Some(hi)) if t.scores.len() > 1 => {
            let n = t.scores.len();
            let when = span(&t.scores.iter().map(|s| s.0).collect::<Vec<_>>());
            if lo == hi {
                format!(" The score is {lo} in each of the {n} years {when}.")
            } else {
                format!(
                    " {year} is the middle one of the {n} years {when}, which score {lo} to {hi}."
                )
            }
        }
        _ => String::new(),
    };
    (verdict, sentence + &years, json!([detail(&t)]))
}

fn which(ph: Option<f64>, missing: &[String], inp: &Inputs) -> (&'static str, String, JsonValue) {
    let place = inp.place;
    if !missing.is_empty() {
        return (
            "cannot_tell",
            format!(
                "Cannot tell which crops suit {place}: {}.",
                missing.join("; ")
            ),
            json!([]),
        );
    }
    let mut all: Vec<Typical> = crops()
        .iter()
        .filter_map(|c| typical(c, ph, inp.years))
        .collect();
    all.sort_by_key(|t| std::cmp::Reverse(t.judged.score));
    let good = |t: &&Typical| t.judged.score.is_some_and(|s| s >= GOOD);
    let top: Vec<String> = all
        .iter()
        .filter(good)
        .take(SHOWN)
        .map(|t| {
            let j = &t.judged;
            format!("{} ({})", j.crop.name(), j.score.unwrap_or_default())
        })
        .collect();
    let dry: Vec<String> = all
        .iter()
        .filter(|t| t.judged.verdict == Verdict::CannotTell)
        .map(|t| t.judged.crop.name())
        .collect();
    let poor = all
        .iter()
        .filter(|t| t.judged.verdict == Verdict::Can && !good(t))
        .count();
    let no = all
        .iter()
        .filter(|t| t.judged.verdict == Verdict::No)
        .count();
    let lead = if top.is_empty() {
        format!(
            "None of the {} crops checked scores {GOOD} of 100 or more at {place}.",
            all.len()
        )
    } else {
        format!(
            "Best matches at {place}, scored out of 100: {}.",
            top.join(", ")
        )
    };
    let more = match all.iter().filter(good).count().saturating_sub(SHOWN) {
        0 => String::new(),
        n => format!(" {n} more score {GOOD} or over."),
    };
    let water = if dry.is_empty() {
        String::new()
    } else {
        format!(" Only with irrigation or drainage: {}.", dry.join(", "))
    };
    let wet: Vec<(i64, f64)> = inp
        .years
        .iter()
        .filter(|y| y.complete())
        .filter_map(|y| Some((y.year, y.rain.as_ref().ok()?.0)))
        .collect();
    let mut rain: Vec<f64> = wet.iter().map(|w| w.1).collect();
    rain.sort_by(f64::total_cmp);
    let sentence = format!(
        "{lead}{more}{water} {poor} others could grow but score under {GOOD}, and {no} could not. From soil pH {}, and the daily temperature and rain of {}, the middle year for each crop. A year had {} mm of rain.",
        number(ph.unwrap_or_default()),
        span(&wet.iter().map(|w| w.0).collect::<Vec<_>>()),
        match (rain.first(), rain.last()) {
            (Some(a), Some(b)) if a != b => format!("{} to {}", number(*a), number(*b)),
            (Some(a), _) => number(*a),
            _ => "an unknown number of".into(),
        }
    );
    // The crops the sentence names carry their whole working; the rest carry
    // their score, so a list of every crop fits an agent's reply budget.
    let shown: Vec<JsonValue> = all
        .iter()
        .filter(|t| t.judged.verdict != Verdict::No)
        .enumerate()
        .map(|(i, t)| if i < SHOWN { detail(t) } else { brief(t) })
        .collect();
    ("listed", sentence, json!(shown))
}

#[cfg(test)]
mod tests {
    use super::*;
    use emem_core::crops::asked;

    fn rec(c: &str) -> Record {
        Record {
            token: format!("emem:fact:x:{c}"),
            cid: c.into(),
        }
    }

    /// A year of a cosine: `cold` in mid January, `warm` in mid July.
    fn year(cold: f64, warm: f64, rain: f64) -> Year {
        let t: Vec<f64> = (0..365)
            .map(|d| {
                let a = (d as f64 - 15.0) / 365.0 * std::f64::consts::TAU;
                f64::midpoint(cold, warm) - (warm - cold) / 2.0 * a.cos()
            })
            .collect();
        Year {
            year: 2025,
            temps: Ok((t.clone(), t.iter().map(|m| m - 6.0).collect(), rec("t"))),
            rain: Ok((rain, rec("r"))),
        }
    }

    fn say(q: &str, ph: Option<f64>, y: &Year) -> JsonValue {
        let (ask, _) = asked(q).unwrap();
        let soil = ph
            .ok_or("the soil map has no value here".to_string())
            .map(|value| Soil {
                value,
                unit: None,
                cid: Some("soil".into()),
                km: 0.0,
            });
        direct_answer(
            &ask,
            &Inputs {
                q,
                form: "yes_no",
                soil: &soil,
                years: std::slice::from_ref(y),
                place: "Ludhiana",
                place_notes: &[],
            },
        )
    }

    /// The mean of the year is 23 °C there. Wheat grows in the winter.
    #[test]
    fn wheat_is_judged_on_its_season_and_not_on_the_year() {
        let q = "Is this soil good for wheat at Ludhiana?";
        let d = say(q, Some(6.5), &year(15.5, 30.5, 800.0));
        let s = d["sentence"].as_str().unwrap();
        assert_eq!(d["verdict"], "yes", "{d}");
        assert!(s.contains("October to") || s.contains("November to"), "{s}");
        assert_eq!(d["input_fact_cids"], json!(["soil", "t", "r"]));
    }

    #[test]
    fn a_killing_night_is_the_reason_given() {
        let d = say(
            "Can I grow mangoes here?",
            Some(6.5),
            &year(3.0, 30.0, 800.0),
        );
        let s = d["sentence"].as_str().unwrap();
        assert!(s.starts_with("No.") && s.contains("-1 °C kills it"), "{s}");
    }

    #[test]
    fn each_verdict_says_its_reason() {
        let y = year(13.0, 33.0, 800.0);
        let d = say("Is this soil good for wheat?", Some(7.9), &y);
        assert_eq!(d["verdict"], "partly", "{d}");
        assert!(d["sentence"]
            .as_str()
            .unwrap()
            .contains("soil pH 7.9 (best 6 to 7"));
        assert_eq!(
            say("Can I grow wheat here?", Some(7.9), &y)["verdict"],
            "yes"
        );
        let d = say("Can I grow wheat here?", Some(9.4), &y);
        assert_eq!(d["verdict"], "no");
        assert!(!d["sentence"].as_str().unwrap().contains("rain"), "{d}");
        let d = say("Can I grow rice here?", Some(6.5), &y);
        assert_eq!(d["verdict"], "cannot_tell");
        assert!(d["sentence"].as_str().unwrap().contains("irrigation"));
        let d = say(
            "Can I grow maize here?",
            Some(6.0),
            &year(-1.0, 12.0, 800.0),
        );
        assert_eq!(d["verdict"], "no", "Reykjavik is too cold for maize: {d}");
    }

    #[test]
    fn a_missing_reading_is_never_a_yes() {
        let y = year(13.0, 33.0, 800.0);
        let d = say("Is this soil good for wheat?", None, &y);
        assert_eq!(d["verdict"], "cannot_tell");
        assert!(d["sentence"]
            .as_str()
            .unwrap()
            .contains("the soil map has no value"));
        let late = Year {
            temps: Err("late".into()),
            ..year(13.0, 33.0, 800.0)
        };
        assert_eq!(
            say("Is this good for wheat?", Some(6.5), &late)["verdict"],
            "cannot_tell"
        );
        assert_eq!(
            say("What can I grow here?", None, &y)["verdict"],
            "cannot_tell"
        );
    }

    /// One year with a killing frost does not decide, and one whose record did
    /// not arrive is left out.
    #[test]
    fn the_middle_year_answers() {
        let good = |y| Year {
            year: y,
            ..year(15.0, 30.0, 1200.0)
        };
        let frost = Year {
            year: 2022,
            ..year(3.0, 30.0, 1200.0)
        };
        let late = Year {
            year: 2021,
            rain: Err("late".into()),
            ..year(3.0, 30.0, 800.0)
        };
        let mango = emem_core::crops::asked("Can I grow mangoes here?")
            .unwrap()
            .0;
        let CropQuestion::One(crop) = mango else {
            panic!("one crop")
        };
        let years = [late, frost, good(2023), good(2024)];
        let t = typical(crop, Some(6.5), &years).unwrap();
        assert_eq!((t.year.year, t.scores.len()), (2023, 3));
        assert_ne!(t.judged.verdict, Verdict::No);
        let t = typical(crop, Some(6.5), &years[..1]).unwrap();
        assert_eq!(t.judged.score, None);
        assert!(typical(crop, Some(6.5), &[]).is_none());
    }

    #[test]
    fn two_crops_get_two_answers() {
        let d = say(
            "Is it good for wheat or rice?",
            Some(6.5),
            &year(15.5, 30.5, 800.0),
        );
        let s = d["sentence"].as_str().unwrap();
        assert!(
            s.starts_with("Wheat: Yes.") && s.contains("Rice: It depends"),
            "{s}"
        );
        assert_eq!(d["crops"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn what_can_i_grow_lists_the_crops() {
        let d = say("What can I grow here?", Some(6.5), &year(13.0, 33.0, 800.0));
        let s = d["sentence"].as_str().unwrap();
        assert!(
            s.starts_with("Best matches at") && s.contains("maize (") && s.contains("irrigation"),
            "{s}"
        );
        let scores: Vec<u64> = d["crops"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|c| c["score"].as_u64())
            .collect();
        assert!(
            scores.len() > 10 && scores.is_sorted_by(|a, b| a >= b),
            "{scores:?}"
        );
    }
}
