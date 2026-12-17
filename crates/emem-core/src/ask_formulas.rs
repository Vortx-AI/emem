//! Which formula a plain question asks for.
//!
//! The table is `data/ask-formulas-v0.json`. `proofs/Emem/Ask.lean` states
//! [`pick`] and proves that its answer does not depend on the order of the
//! table, that two formulas with equally long phrases give no match, and
//! that every phrase in the table gets its own formula. The tests here hold
//! this code to the answers Lean gives for the same questions.

use serde::Deserialize;
use std::sync::LazyLock;

/// One formula and the phrases that ask for it.
#[derive(Debug, Deserialize)]
pub struct AskFormula {
    /// Registry key, with its version.
    pub key: String,
    /// What the formula measures, as an answer names it.
    pub noun: String,
    /// Phrases that ask for it, matched as whole words in order.
    pub phrases: Vec<String>,
    /// The unit in words. Absent for a class.
    #[serde(default)]
    pub unit: Option<String>,
    /// What the value must not be taken for. Said first among the limits.
    #[serde(default)]
    pub caution: Option<String>,
    /// Class codes that answer a yes or no question with yes; any other is no.
    #[serde(default)]
    pub yes_codes: Vec<i64>,
    /// Class codes that mean the formula does not apply at the place.
    #[serde(default)]
    pub void_codes: Vec<i64>,
    /// Names of the codes, when the registry entry lists none.
    #[serde(default)]
    pub names: Vec<String>,
    /// The code of the first name.
    #[serde(default)]
    pub first_code: i64,
}

#[derive(Deserialize)]
struct Table {
    asks: Vec<AskFormula>,
}

static TABLE: LazyLock<Vec<AskFormula>> = LazyLock::new(|| {
    let t: Table = serde_json::from_str(include_str!("../data/ask-formulas-v0.json"))
        .expect("ask-formulas-v0.json parses; a test reads it");
    t.asks
});

static PHRASES: LazyLock<Vec<(Vec<String>, usize)>> = LazyLock::new(|| {
    TABLE
        .iter()
        .enumerate()
        .flat_map(|(i, a)| a.phrases.iter().map(move |p| (words(p), i)))
        .collect()
});

/// The words of a question with their place in it: lower case, cut at every
/// character that is not a letter or a digit.
pub(crate) fn words_at(q: &str) -> Vec<(String, std::ops::Range<usize>)> {
    let mut out = Vec::new();
    let mut from = 0;
    for part in q.split(|c: char| !c.is_alphanumeric()) {
        // The parts lie in order, so each is the next match of itself.
        let at = from + q[from..].find(part).unwrap_or(0);
        from = at + part.len();
        if !part.is_empty() {
            out.push((part.to_lowercase(), at..from));
        }
    }
    out
}

pub(crate) fn words(q: &str) -> Vec<String> {
    words_at(q).into_iter().map(|w| w.0).collect()
}

/// The entry whose phrase is the longest one in the question, with the place
/// and the length of that phrase. A tie between two entries is no match.
fn longest_match(phrases: &[(Vec<String>, usize)], w: &[&str]) -> Option<(usize, usize, usize)> {
    let hits: Vec<(usize, usize, usize)> = phrases
        .iter()
        .filter_map(|(p, i)| Some((*i, w.windows(p.len()).position(|x| x == p)?, p.len())))
        .collect();
    let longest = hits.iter().map(|h| h.2).max()?;
    let mut top = hits.into_iter().filter(|h| h.2 == longest);
    let first = top.next()?;
    top.all(|h| h.0 == first.0).then_some(first)
}

/// The formula the question asks for, and the question without the phrase
/// that asked for it. The longest phrase wins; a tie between two formulas
/// is no match.
pub fn pick(q: &str) -> Option<(&'static AskFormula, String)> {
    let at = words_at(q);
    let w: Vec<&str> = at.iter().map(|x| x.0.as_str()).collect();
    let (i, from, n) = longest_match(&PHRASES, &w)?;
    let rest = format!("{}{}", &q[..at[from].1.start], &q[at[from + n - 1].1.end..]);
    Some((&TABLE[i], rest))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::algorithms::DEFAULT;

    fn lean() -> serde_json::Value {
        serde_json::from_str(include_str!("../testdata/lean_vectors.json")).unwrap()
    }

    #[test]
    fn pick_gives_the_answers_lean_gives() {
        let v = lean();
        let cases = v["pick"].as_array().unwrap();
        assert!(cases.len() > 150);
        for c in cases {
            let q = c["q"].as_str().unwrap();
            assert_eq!(pick(q).map(|p| p.0.key.as_str()), c["key"].as_str(), "{q}");
        }
    }

    /// The evaluator and the Lean definitions share no code. Lean's value is
    /// an exact fraction.
    #[test]
    fn the_evaluator_gives_the_values_lean_gives() {
        let v = lean();
        let cases = v["eval"].as_array().unwrap();
        assert!(cases.len() > 150);
        for c in cases {
            let key = c["key"].as_str().unwrap();
            let inputs = serde_json::from_value(c["inputs"].clone()).unwrap();
            let (n, d) = c["value"].as_str().unwrap().split_once('/').unwrap();
            let want = n.parse::<f64>().unwrap() / d.parse::<f64>().unwrap();
            let tree = DEFAULT.lookup(key).unwrap().evaluation.as_ref().unwrap();
            let got = tree.evaluate(&inputs).unwrap();
            assert!(
                (got - want).abs() <= 1e-9 * want.abs().max(1.0),
                "{key} at {inputs:?}: {got}, Lean {want}"
            );
        }
    }

    #[test]
    fn the_rest_of_the_question_keeps_the_place() {
        let (a, rest) = pick("What is the AQI class in Delhi?").unwrap();
        assert_eq!(
            (a.key.as_str(), rest.as_str()),
            ("aqi_class@1", "What is the  in Delhi?")
        );
    }

    /// A class needs a name for each code, and a number needs its unit.
    #[test]
    fn every_entry_can_be_said() {
        for a in TABLE.iter() {
            let out = &DEFAULT.lookup(&a.key).unwrap().output;
            let named = !a.names.is_empty() || out.values.is_some();
            assert!(
                a.unit.is_some() != named,
                "{}: a unit or names, not both",
                a.key
            );
        }
    }
}
