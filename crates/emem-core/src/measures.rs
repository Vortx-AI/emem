//! What a plain question asks to be measured, and when a reading says yes.
//!
//! The table is `data/ask-measures-v0.json`. `proofs/Emem/Measure.lean`
//! states [`asked`], [`Rule::judge_range`] and [`ratio_range`], and proves
//! that two measurements never tie, that the order of the table does not
//! matter, and that a yes or no holds for every true value in the range. The
//! tests here hold this code to the answers Lean gives.

use crate::ask_formulas::words;
use serde::Deserialize;
use std::sync::LazyLock;

/// A threshold that turns one reading into yes, no, or "cannot tell".
#[derive(Debug, Deserialize)]
pub struct Rule<'a> {
    /// The band this rule reads.
    pub band: &'a str,
    /// From this value on, yes.
    pub yes_from: f64,
    /// From this value on, on the other side, no.
    pub no_from: f64,
    /// Whether a higher value means yes.
    pub higher_is_yes: bool,
    /// Half the error range of a reading that carries no range of its own.
    pub margin: f64,
    /// What a yes says.
    pub yes: &'a str,
    /// What a no says.
    pub no: &'a str,
    /// What a value between the two lines says.
    pub between: &'a str,
    /// Where the rule comes from.
    pub basis: &'a str,
    /// At or above this value the reading does not measure the quantity at
    /// all, and the text says what it is instead: a glacier pack in a snow
    /// model is not snow that fell or lay on the date asked.
    #[serde(borrow)]
    pub void_from: Option<(f64, &'a str)>,
}

/// What a rule says about a reading.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Judgement {
    /// The reading says yes.
    Yes,
    /// The reading says no.
    No,
    /// The reading cannot tell.
    Between,
}

impl<'a> Rule<'a> {
    /// The verdict for an exact value.
    pub fn judge(&self, v: f64) -> Judgement {
        if self.void_at(v).is_some() {
            return Judgement::Between;
        }
        let (yes, no) = if self.higher_is_yes {
            (v >= self.yes_from, v < self.no_from)
        } else {
            (v <= self.yes_from, v > self.no_from)
        };
        if yes {
            Judgement::Yes
        } else if no {
            Judgement::No
        } else {
            Judgement::Between
        }
    }

    /// What a value says when it does not measure the quantity.
    pub fn void_at(&self, v: f64) -> Option<&'a str> {
        self.void_from.filter(|(x, _)| v >= *x).map(|(_, t)| t)
    }

    /// The verdict that holds for every true value from `lo` to `hi`, or
    /// `Between`. The rules are thresholds, so the two ends decide it.
    pub fn judge_range(&self, lo: f64, hi: f64) -> Judgement {
        let at = self.judge(lo);
        if self.judge(hi) == at {
            at
        } else {
            Judgement::Between
        }
    }
}

/// What a question asks to be measured, and which reading measures it.
#[derive(Debug, Deserialize)]
pub struct Measure<'a> {
    /// Name of the measurement.
    pub key: &'a str,
    /// What is measured, as an answer names it.
    pub noun: &'a str,
    /// Phrases that ask for it, matched as whole words in order.
    #[serde(borrow)]
    pub phrases: Vec<&'a str>,
    /// A question about risk, likelihood or suitability is not a question
    /// about the reading: "is this flood-prone" is not "is it flooded".
    #[serde(borrow)]
    pub excludes: Vec<&'a str>,
    /// In order of preference: the first one present answers.
    #[serde(borrow)]
    pub lead_bands: Vec<&'a str>,
    /// Read beside the lead band because the answer depends on them.
    #[serde(borrow)]
    pub context_bands: Vec<&'a str>,
    /// The rules that turn a reading into yes or no, one for a band.
    #[serde(borrow)]
    pub rules: Vec<Rule<'a>>,
    /// What limits every reading of it.
    pub uncertainty: &'a str,
    /// Read from a weather or sea model hour by hour, so a reading from
    /// another day says nothing about the day asked.
    #[serde(default)]
    pub weather: bool,
    /// An amount that adds up over time. One reading answers a window only
    /// when it is the total over exactly that window.
    #[serde(default)]
    pub total: bool,
    /// The measurement that answers instead when the question is about a
    /// date: a normal of 30 years does not say what one of them was.
    #[serde(default, borrow)]
    pub when_dated: Option<&'a str>,
}

impl<'a> Measure<'a> {
    /// The rule that reads `band`.
    pub fn rule(&self, band: &str) -> Option<&Rule<'a>> {
        self.rules.iter().find(|r| r.band == band)
    }
}

impl Measure<'static> {
    /// The measurement that answers a question about a date.
    pub fn for_a_date(&'static self) -> &'static Measure<'static> {
        self.when_dated
            .and_then(|k| measures().iter().find(|m| m.key == k))
            .unwrap_or(self)
    }
}

#[derive(Deserialize)]
struct Table<'a> {
    #[serde(borrow)]
    wide_words: Vec<&'a str>,
    #[serde(borrow)]
    measures: Vec<Measure<'a>>,
}

static TABLE: LazyLock<Table<'static>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../data/ask-measures-v0.json"))
        .expect("ask-measures-v0.json parses; a test reads it")
});

/// Every measurement of the table.
pub fn measures() -> &'static [Measure<'static>] {
    &TABLE.measures
}

type Cut = Vec<Vec<String>>;

/// The phrases and the excluded phrases of each entry, as words.
static WORDS: LazyLock<Vec<(Cut, Cut)>> = LazyLock::new(|| {
    let cut = |p: &[&str]| p.iter().map(|p| words(p)).collect();
    measures()
        .iter()
        .map(|m| (cut(&m.phrases), cut(&m.excludes)))
        .collect()
});

/// Every place a phrase stands in the question, as its start, its length and
/// the entry. An entry that the question rules out has none.
fn hits(w: &[String]) -> Vec<(usize, usize, usize)> {
    let at = |p: &[String]| -> Vec<usize> {
        (0..=w.len().saturating_sub(p.len()))
            .filter(|i| w[*i..].starts_with(p))
            .collect()
    };
    WORDS
        .iter()
        .enumerate()
        .filter(|(_, (_, excludes))| excludes.iter().all(|x| at(x).is_empty()))
        .flat_map(|(i, (phrases, _))| {
            phrases
                .iter()
                .flat_map(move |p| at(p).into_iter().map(move |n| (n, p.len(), i)))
        })
        .collect()
}

/// The measurement a question asks for: the one with the longest phrase in
/// the question and, of those, the one named first.
pub fn asked(q: &str) -> Option<&'static Measure<'static>> {
    hits(&words(q))
        .into_iter()
        .max_by_key(|(at, n, _)| (*n, std::cmp::Reverse(*at)))
        .map(|(_, _, i)| &measures()[i])
}

/// Every measurement the question names, in the order it names them. A
/// phrase inside a longer one does not count: "sea surface temperature" does
/// not name the temperature of the air.
pub fn named(q: &str) -> Vec<&'static Measure<'static>> {
    let mut all = hits(&words(q));
    all.sort_by_key(|(at, n, _)| (std::cmp::Reverse(*n), *at));
    let mut kept: Vec<(usize, usize, usize)> = Vec::new();
    for (at, n, i) in all {
        if kept.iter().all(|(a, m, _)| at + n <= *a || a + m <= at) {
            kept.push((at, n, i));
        }
    }
    kept.sort_unstable();
    let mut seen = Vec::new();
    kept.retain(|(_, _, i)| {
        !seen.contains(i) && {
            seen.push(*i);
            true
        }
    });
    kept.into_iter().map(|(_, _, i)| &measures()[i]).collect()
}

/// The question asks for a reason, a score or an overall view, so the
/// measurement it names is only a part of the answer.
pub fn is_wide(q: &str) -> bool {
    words(q)
        .iter()
        .any(|w| TABLE.wide_words.contains(&w.as_str()))
}

/// The error of a Sentinel-2 surface reflectance: 0.005 and 5 % of the value,
/// the specification that ACIX holds the L2A processors to (Doxani et al.
/// 2018, Remote Sensing 10:352, section 2.4).
pub fn reflectance_error(r: f64) -> f64 {
    0.005 + 0.05 * r.abs()
}

/// Every value that (a - b) / (a + b) can have when each true reflectance is
/// within its error of the reading. None when both may be 0.
pub fn ratio_range(a: f64, b: f64) -> Option<(f64, f64)> {
    let ends = |x: f64| {
        let e = reflectance_error(x);
        ((x - e).max(0.0), x + e)
    };
    let ((al, ah), (bl, bh)) = (ends(a), ends(b));
    let ratio = |a: f64, b: f64| (a - b) / (a + b);
    (ah > 0.0 && bh > 0.0).then(|| (ratio(al, bh), ratio(ah, bl)))
}

/// How far the true backscatter of one Sentinel-1 pixel can lie from its
/// reading, in dB, at 90 %. Speckle makes the reading a gamma variable whose
/// shape is the number of looks, 4.4 for an IW GRD pixel (Sentinel-1 Product
/// Specification). The ends are -10 log10 of its 95 % and 5 % points over the
/// mean; a test works them out.
pub const SAR_PIXEL_DB: (f64, f64) = (-2.77, 4.39);

#[cfg(test)]
mod tests {
    use super::*;

    fn lean() -> serde_json::Value {
        serde_json::from_str(include_str!("../testdata/lean_vectors.json")).unwrap()
    }

    fn fraction(v: &serde_json::Value) -> f64 {
        let (n, d) = v.as_str().unwrap().split_once('/').unwrap();
        n.parse::<f64>().unwrap() / d.parse::<f64>().unwrap()
    }

    #[test]
    fn the_measurement_is_the_one_lean_picks() {
        let v = lean();
        let cases = v["measure"].as_array().unwrap();
        assert!(cases.len() > 200);
        for c in cases {
            let q = c["q"].as_str().unwrap();
            assert_eq!(asked(q).map(|m| m.key), c["key"].as_str(), "{q}");
        }
    }

    #[test]
    fn a_question_names_each_measurement_once() {
        let keys = |q: &str| named(q).iter().map(|m| m.key).collect::<Vec<_>>();
        assert_eq!(
            keys("Compare the sea surface temperature and the wave height, then the waves"),
            ["sea_surface_temperature", "wave_height"]
        );
        assert_eq!(keys("What is emem?"), [""; 0]);
        assert!(is_wide("Why is the vegetation low here?"));
        assert_eq!(
            asked("annual rainfall in Pune").map(|m| m.for_a_date().key),
            Some("precipitation")
        );
        for m in measures() {
            assert_eq!(m.when_dated.is_some(), m.for_a_date().key != m.key);
            for p in &m.phrases {
                assert!(keys(p).contains(&m.key), "{p}");
            }
        }
    }

    #[test]
    fn the_error_range_is_the_one_lean_gives() {
        let v = lean();
        let cases = v["ratio"].as_array().unwrap();
        assert!(cases.len() > 50);
        for c in cases {
            let (a, b) = (c["a"].as_f64().unwrap(), c["b"].as_f64().unwrap());
            let (lo, hi) = ratio_range(a, b).unwrap();
            assert!((lo - fraction(&c["lo"])).abs() < 1e-9, "{c}");
            assert!((hi - fraction(&c["hi"])).abs() < 1e-9, "{c}");
        }
    }

    /// The part of a gamma variable (shape `k`, mean 1) below `x`.
    fn gamma_below(k: f64, x: f64) -> f64 {
        let n = 200_000;
        let f = |t: f64| t.powf(k - 1.0) * (-k * t).exp();
        let sum = |to: f64| {
            let h = to / f64::from(n);
            (0..n).map(|i| f((f64::from(i) + 0.5) * h)).sum::<f64>() * h
        };
        sum(x) / sum(12.0)
    }

    #[test]
    fn the_speckle_range_holds_nine_readings_in_ten() {
        // reading = true * g, so true - reading in dB is -10 log10 g.
        let g = |db: f64| 10f64.powf(-db / 10.0);
        let (lo, hi) = SAR_PIXEL_DB;
        assert!((gamma_below(4.4, g(hi)) - 0.05).abs() < 0.003);
        assert!((gamma_below(4.4, g(lo)) - 0.95).abs() < 0.003);
    }

    #[test]
    fn a_dark_pixel_has_a_wide_range_and_a_bright_one_a_narrow() {
        let width = |a, b| ratio_range(a, b).map(|(lo, hi)| hi - lo).unwrap();
        assert!(width(0.02, 0.01) > 3.0 * width(0.4, 0.2));
    }
}
