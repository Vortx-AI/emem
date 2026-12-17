//! Is a place good for a crop?
//!
//! The limits are FAO EcoCrop's, in `data/crop-limits-v0.json`.
//! `proofs/Emem/Suit.lean` states [`verdict`] and proves that a no always
//! has a broken limit of soil or temperature behind it, and that a missing
//! reading never gives a yes. The tests here replay the answers Lean gives.

use crate::ask_formulas::{words, words_at};
use serde::{Deserialize, Serialize};
use std::sync::LazyLock;

/// Absolute low, best low, best high, absolute high.
#[derive(Debug, Clone, Copy, Deserialize)]
pub struct Limits(pub f64, pub f64, pub f64, pub f64);

/// How a reading stands to the limits of a crop.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Grade {
    /// There is no reading.
    Unknown,
    /// Outside the absolute range.
    Out,
    /// Inside the absolute range, outside the best one.
    Can,
    /// Inside the best range.
    Best,
}

/// What the three grades together say.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Verdict {
    /// Soil pH or season temperature is outside the absolute range.
    No,
    /// A reading is missing, or the rain is outside the absolute range.
    CannotTell,
    /// Every reading is inside the absolute range.
    Can,
    /// Every reading is inside the best range.
    Well,
}

/// One crop and its limits.
#[derive(Debug, Deserialize)]
pub struct Crop {
    /// Name, with `_` for a space.
    pub crop: String,
    /// The crop's number in EcoCrop.
    pub ecocrop_code: u32,
    /// Scientific name.
    pub scientific_name: String,
    /// What people call it.
    pub phrases: Vec<String>,
    /// Soil pH in water.
    pub soil_ph: Limits,
    /// Mean air temperature of each month of the growing season, °C.
    pub temp_c: Limits,
    /// Rain of a year, mm.
    pub rain_mm: Limits,
    /// A night this cold kills the crop, °C. Absent where EcoCrop gives none.
    pub kill_c: Option<f64>,
    /// A tree or a shrub: it must also live through the coldest night of the
    /// year, not only of its season.
    pub stands_all_year: bool,
    /// Shortest and longest crop cycle, days.
    pub cycle_days: (usize, usize),
}

#[derive(Deserialize)]
struct Table {
    intents: Vec<String>,
    starts: Vec<String>,
    verbs: Vec<String>,
    which: Vec<String>,
    excludes: Vec<String>,
    crops: Vec<Crop>,
}

static TABLE: LazyLock<Table> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../data/crop-limits-v0.json"))
        .expect("crop-limits-v0.json parses; a test reads it")
});

static NAMES: LazyLock<Vec<(Vec<String>, usize)>> = LazyLock::new(|| {
    crops()
        .iter()
        .enumerate()
        .flat_map(|(i, c)| c.phrases.iter().map(move |p| (words(p), i)))
        .collect()
});

/// Every crop of the table.
pub fn crops() -> &'static [Crop] {
    &TABLE.crops
}

/// A question about crops at a place.
#[derive(Debug)]
pub enum CropQuestion {
    /// "Is this soil good for wheat?"
    One(&'static Crop),
    /// "Is it good for wheat or rice?"
    Several(Vec<&'static Crop>),
    /// "What can I grow here?"
    Which,
}

/// The crops that a question names, with the place and length of each name.
/// A name inside a longer one ("gram" in "black gram") is not a second crop.
fn named(w: &[&str]) -> Vec<(usize, usize, usize)> {
    let mut hits: Vec<(usize, usize, usize)> = NAMES
        .iter()
        .flat_map(|(p, i)| {
            w.windows(p.len())
                .enumerate()
                .filter(move |(_, x)| x == p)
                .map(move |(at, _)| (*i, at, p.len()))
        })
        .collect();
    hits.sort_by_key(|h| std::cmp::Reverse(h.2));
    let mut kept: Vec<(usize, usize, usize)> = Vec::new();
    for h in hits {
        if kept.iter().all(|k| h.1 + h.2 <= k.1 || k.1 + k.2 <= h.1) {
            kept.push(h);
        }
    }
    kept.sort_by_key(|h| h.1);
    kept
}

/// The crop question in `q`, and `q` without the words that asked it.
pub fn asked(q: &str) -> Option<(CropQuestion, String)> {
    let at = words_at(q);
    let w: Vec<&str> = at.iter().map(|x| x.0.as_str()).collect();
    let t = &*TABLE;
    let has = |l: &[String]| l.iter().any(|x| w.contains(&x.as_str()));
    if has(&t.excludes) {
        return None;
    }
    let found = |l: &[String]| {
        l.iter().find_map(|p| {
            let p = words(p);
            let i = w.windows(p.len()).position(|x| x == p)?;
            Some((i, p.len()))
        })
    };
    // From the last one on, so that the places before it stay right.
    let cut = |names: &[(usize, usize)]| {
        names.iter().rev().fold(q.to_string(), |mut s, (i, n)| {
            s.replace_range(at[*i].1.start..at[i + n - 1].1.end, "");
            s
        })
    };
    let starts = w.first().is_some_and(|f| t.starts.iter().any(|s| s == f));
    if found(&t.intents).is_some() || (starts && has(&t.verbs)) {
        let names = named(&w);
        let rest = cut(&names.iter().map(|h| (h.1, h.2)).collect::<Vec<_>>());
        let mut crops: Vec<&'static Crop> = Vec::new();
        for h in &names {
            if !crops.iter().any(|c| std::ptr::eq(*c, &t.crops[h.0])) {
                crops.push(&t.crops[h.0]);
            }
        }
        return match crops[..] {
            [] => None,
            [c] => Some((CropQuestion::One(c), rest)),
            _ => Some((CropQuestion::Several(crops), rest)),
        };
    }
    found(&t.which).map(|hit| (CropQuestion::Which, cut(&[hit])))
}

impl Crop {
    /// Length of the growing season in days: the mean of the shortest and
    /// longest cycle.
    pub fn season_days(&self) -> usize {
        usize::midpoint(self.cycle_days.0, self.cycle_days.1)
    }

    /// The name as a sentence has it.
    pub fn name(&self) -> String {
        self.crop.replace('_', " ")
    }
}

/// Where `x` stands to the limits.
pub fn grade(l: &Limits, x: Option<f64>) -> Grade {
    match x {
        None => Grade::Unknown,
        Some(x) if l.1 <= x && x <= l.2 => Grade::Best,
        Some(x) if l.0 <= x && x <= l.3 => Grade::Can,
        Some(_) => Grade::Out,
    }
}

/// How good a reading is, from 0 at an absolute limit to 1 in the best range,
/// on a straight line between them.
pub fn share(l: &Limits, x: f64) -> f64 {
    if l.1 <= x && x <= l.2 {
        1.0
    } else if x <= l.0 || l.3 <= x {
        0.0
    } else if x < l.1 {
        (x - l.0) / (l.1 - l.0)
    } else {
        (l.3 - x) / (l.3 - l.2)
    }
}

/// A stretch of the year as long as the season of a crop.
#[derive(Debug, Clone, Deserialize)]
pub struct Stretch {
    /// Mean temperature of each month, °C.
    pub months: Vec<f64>,
    /// The coldest night that the crop must live through, °C.
    pub coldest: f64,
}

impl Stretch {
    /// Whether its coldest night kills the crop.
    pub fn killed(&self, kill: Option<f64>) -> bool {
        kill.is_some_and(|k| self.coldest <= k)
    }

    /// The worst month decides, so a warm month does not hide a cold one.
    pub fn grade(&self, l: &Limits, kill: Option<f64>) -> Grade {
        let Some(worst) = self.months.iter().map(|m| grade(l, Some(*m))).min() else {
            return Grade::Unknown;
        };
        if self.killed(kill) {
            Grade::Out
        } else {
            worst
        }
    }
}

/// The best grade that any stretch of the year gives.
pub fn season(l: &Limits, kill: Option<f64>, stretches: &[Stretch]) -> Grade {
    if stretches.iter().any(|s| s.months.is_empty()) {
        return Grade::Unknown;
    }
    stretches
        .iter()
        .map(|s| s.grade(l, kill))
        .max()
        .unwrap_or(Grade::Unknown)
}

/// The three grades joined.
pub fn verdict(ph: Grade, temp: Grade, rain: Grade) -> Verdict {
    use Grade::{Best, Out, Unknown};
    if ph == Out || temp == Out {
        Verdict::No
    } else if [ph, temp, rain].contains(&Unknown) || rain == Out {
        Verdict::CannotTell
    } else if [ph, temp, rain] == [Best; 3] {
        Verdict::Well
    } else {
        Verdict::Can
    }
}

/// The season of `crop` from each day of the year, from the mean and the
/// lowest temperature of each day. A season that passes the end of the year
/// goes on at its start.
pub fn stretches(crop: &Crop, mean: &[f64], low: &[f64]) -> Vec<Stretch> {
    let n = mean.len();
    if n == 0 || low.len() != n {
        return Vec::new();
    }
    let days = crop.season_days().clamp(1, n);
    let months = ((days as f64 / 30.4).round() as usize).max(1);
    let lowest = |v: &mut dyn Iterator<Item = f64>| v.fold(f64::INFINITY, f64::min);
    let year = lowest(&mut low.iter().copied());
    (0..n)
        .map(|from| Stretch {
            months: (0..months)
                .map(|m| {
                    let (a, b) = (m * days / months, (m + 1) * days / months);
                    (a..b).map(|d| mean[(from + d) % n]).sum::<f64>() / (b - a) as f64
                })
                .collect(),
            coldest: if crop.stands_all_year {
                year
            } else {
                lowest(&mut (0..days).map(|d| low[(from + d) % n]))
            },
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lean() -> serde_json::Value {
        serde_json::from_str(include_str!("../testdata/lean_vectors.json")).unwrap()
    }

    #[test]
    fn the_crop_of_a_question_is_the_one_lean_gives() {
        let v = lean();
        let cases = v["crop"].as_array().unwrap();
        assert!(cases.len() > 100);
        for c in cases {
            let q = c["q"].as_str().unwrap();
            let got = match asked(q) {
                Some((CropQuestion::One(c), _)) => Some(c.crop.as_str()),
                _ => None,
            };
            assert_eq!(got, c["crop"].as_str(), "{q}");
        }
    }

    #[test]
    fn the_verdict_is_the_one_lean_gives() {
        let v = lean();
        let cases = v["suit"].as_array().unwrap();
        assert!(cases.len() > 200);
        for c in cases {
            let crop = crops().iter().find(|x| x.crop == c["crop"]).unwrap();
            let pairs: Vec<(Vec<f64>, f64)> =
                serde_json::from_value(c["stretches"].clone()).unwrap();
            let year: Vec<Stretch> = pairs
                .into_iter()
                .map(|(months, coldest)| Stretch { months, coldest })
                .collect();
            let g = [
                grade(&crop.soil_ph, c["ph"].as_f64()),
                season(&crop.temp_c, crop.kill_c, &year),
                grade(&crop.rain_mm, c["rain"].as_f64()),
            ];
            assert_eq!(serde_json::json!(g), c["grades"], "{c}");
            for (l, x, want) in [
                (&crop.soil_ph, c["ph"].as_f64(), &c["shares"][0]),
                (&crop.rain_mm, c["rain"].as_f64(), &c["shares"][1]),
            ] {
                let Some(x) = x else { continue };
                let (n, d) = want.as_str().unwrap().split_once('/').unwrap();
                let want = n.parse::<f64>().unwrap() / d.parse::<f64>().unwrap();
                assert!((share(l, x) - want).abs() < 1e-9, "{c}");
            }
            assert_eq!(
                serde_json::json!(verdict(g[0], g[1], g[2])),
                c["verdict"],
                "{c}"
            );
        }
    }

    fn crop(name: &str) -> &'static Crop {
        crops().iter().find(|c| c.crop == name).unwrap()
    }

    /// Cold at both ends of the year, as a northern winter is.
    fn cosine(cold: f64, warm: f64) -> Vec<f64> {
        (0..365)
            .map(|d| {
                let a = (f64::from(d) - 15.0) / 365.0 * std::f64::consts::TAU;
                f64::midpoint(cold, warm) - (warm - cold) / 2.0 * a.cos()
            })
            .collect()
    }

    fn heat(c: &Crop, mean: &[f64], night: f64) -> Grade {
        let low: Vec<f64> = mean.iter().map(|m| m - night).collect();
        season(&c.temp_c, c.kill_c, &stretches(c, mean, &low))
    }

    #[test]
    fn a_season_can_pass_the_new_year() {
        let year = cosine(13.0, 33.0);
        let s = stretches(crop("wheat"), &year, &year);
        assert_eq!((s.len(), s[0].months.len()), (365, 6));
        // From 1 November, over January.
        let winter = &s[304].months;
        assert!(winter.iter().all(|m| *m < 22.0), "{winter:?}");
        assert!(stretches(crop("wheat"), &[], &[]).is_empty());
    }

    /// The mean of a 270-day season in Oslo is 12 °C, inside the limits of
    /// coffee. Its March and its December are not.
    #[test]
    fn a_warm_month_does_not_hide_a_cold_one() {
        let oslo = cosine(-4.0, 18.0);
        assert_eq!(heat(crop("coffee"), &oslo, 5.0), Grade::Out);
        assert_eq!(heat(crop("potato"), &oslo, 5.0), Grade::Can);
    }

    #[test]
    fn a_killing_night_ends_a_tree_out_of_its_season_too() {
        // Every month of the warm season suits cocoa; a night in January is 4 °C.
        let mut low = vec![20.0; 365];
        low[10] = 4.0;
        let c = crop("cocoa");
        let s = stretches(c, &[26.0; 365], &low);
        assert_eq!(season(&c.temp_c, c.kill_c, &s), Grade::Out);
        let w = crop("pearl_millet");
        let s = stretches(w, &[26.0; 365], &low);
        assert_eq!(season(&w.temp_c, w.kill_c, &s), Grade::Best);
    }

    #[test]
    fn the_rest_of_the_question_keeps_the_place() {
        let (_, rest) = asked("Is this soil good for wheat at Ludhiana?").unwrap();
        assert_eq!(rest, "Is this soil good for  at Ludhiana?");
        let (c, rest) = asked("Is it good for black gram or wheat in Akola?").unwrap();
        assert!(matches!(c, CropQuestion::Several(v) if v.len() == 2 && v[0].crop == "black_gram"));
        assert_eq!(rest, "Is it good for  or  in Akola?");
        let (c, rest) = asked("What can I grow in Pune?").unwrap();
        assert!(matches!(c, CropQuestion::Which));
        assert_eq!(rest, " in Pune?");
    }
}
