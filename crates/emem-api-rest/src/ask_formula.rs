//! A question that names one formula is answered with that formula's value.
//!
//! [`emem_core::ask_formulas::pick`] finds the formula; this module decides
//! when it answers the question and puts its value in a sentence. The value
//! is an estimate worked out from signed readings, and the sentence says so.

use crate::ask_agent::{asked_quantity, AnswerForm, AskedTime, Reading, Timing};
use emem_core::ask_formulas::{pick, AskFormula};
use serde_json::{json, Value as JsonValue};

/// The formula a question asks for, and the question without the phrase that
/// named it. `None` when the rest of the question asks for a measurement:
/// "NDVI at the fish ponds" is about NDVI.
pub(crate) fn asked(q: &str) -> Option<(&'static AskFormula, String)> {
    pick(q).filter(|(_, rest)| asked_quantity(rest).is_none())
}

/// Every band the formula reads.
pub(crate) fn bands(f: &AskFormula) -> Vec<String> {
    let set: std::collections::BTreeSet<String> = emem_core::algorithms::DEFAULT
        .lookup(&f.key)
        .and_then(|a| a.evaluation.as_ref())
        .map(|e| e.referenced_bands().into_iter().collect())
        .unwrap_or_default();
    set.into_iter().collect()
}

pub(crate) struct Inputs<'a> {
    pub(crate) form: &'a AnswerForm,
    pub(crate) time: Option<&'a AskedTime>,
    pub(crate) readings: &'a [Reading],
    /// The formula's entry in `algorithm_outcomes`.
    pub(crate) outcome: Option<&'a JsonValue>,
    pub(crate) place: &'a str,
    pub(crate) place_notes: &'a [String],
    pub(crate) now_unix: i64,
}

pub(crate) fn number(v: f64) -> String {
    let s = match v.abs() {
        x if x >= 100.0 => format!("{v:.0}"),
        x if x >= 10.0 => format!("{v:.1}"),
        x if x >= 0.01 || x == 0.0 => format!("{v:.2}"),
        _ => format!("{v:.4}"),
    };
    if s.contains('.') {
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        s
    }
}

fn day(t: i64) -> String {
    crate::iso8601_utc(t.max(0) as u64)
        .get(..10)
        .unwrap_or("")
        .to_string()
}

/// The name of a class code, from the registry entry or the question table.
fn class_name(f: &AskFormula, code: i64) -> Option<String> {
    let names = if f.names.is_empty() {
        emem_core::algorithms::DEFAULT
            .lookup(&f.key)?
            .output
            .values
            .as_ref()?
    } else {
        &f.names
    };
    names
        .get(usize::try_from(code - f.first_code).ok()?)
        .map(|n| n.replace('_', " "))
}

pub(crate) fn direct_answer(f: &AskFormula, inp: &Inputs) -> JsonValue {
    let mut limits = inp.place_notes.to_vec();
    let wanted = bands(f);
    // One reading for each band: a band can stand under two topics.
    let used: Vec<&Reading> = wanted
        .iter()
        .filter_map(|b| {
            inp.readings
                .iter()
                .find(|r| r.value.is_some() && r.band == *b)
        })
        .collect();
    let out = |verdict: Option<&str>,
               value: Option<f64>,
               class: Option<&str>,
               sentence: String,
               limits: Vec<String>| {
        json!({
            "schema": "emem.ask_direct.v1",
            "form": inp.form.as_str(),
            "quantity": JsonValue::Null,
            "formula": f.key,
            "asked_time": inp.time.map(AskedTime::to_json),
            "verdict": verdict,
            "value": value,
            "unit": f.unit,
            "class": class,
            "sentence": sentence,
            "input_fact_cids": used.iter().filter_map(|r| r.fact_cid.as_deref()).collect::<Vec<_>>(),
            "limits": limits,
        })
    };
    let cannot = |why: String, limits: Vec<String>| {
        out(
            Some("cannot_tell"),
            None,
            None,
            format!("Cannot tell the {} at {}: {why}", f.noun, inp.place),
            limits,
        )
    };

    if let Some(t) = inp.time {
        if t.is_future(inp.now_unix) {
            let why = format!(
                "{} is in the future, and emem holds observations, not forecasts.",
                t.label
            );
            return cannot(why, limits);
        }
        let past = !t.change_window && t.is_past(inp.now_unix);
        let stray = used.iter().find(|r| {
            past && !r.is_static()
                && r.observed_unix
                    .is_none_or(|o| matches!(t.timing(o, r.slot_s), Timing::Outside(_)))
        });
        if let Some(r) = stray {
            let when = r.observed_unix.map_or("an unknown day".into(), day);
            let why = format!(
                "the formula {} needs {} from {}, and the nearest reading is from {when}.",
                f.key,
                crate::band_display_label(&r.band),
                t.label
            );
            return cannot(why, limits);
        }
    }

    let value = inp
        .outcome
        .and_then(|o| o.get("value"))
        .and_then(JsonValue::as_f64);
    let Some(v) = value else {
        let missing: Vec<String> = wanted
            .iter()
            .filter(|b| !used.iter().any(|r| r.band == **b))
            .map(|b| crate::band_display_label(b))
            .collect();
        let why = if missing.is_empty() {
            format!(
                "the readings are outside the conditions that the formula {} holds for.",
                f.key
            )
        } else {
            format!(
                "the formula {} needs {}, and emem holds no reading of it there.",
                f.key,
                missing.join(" and ")
            )
        };
        return cannot(why, limits);
    };

    let from = used
        .iter()
        .map(|r| {
            let unit = r.unit.as_deref().unwrap_or("");
            let unit = match unit {
                "degC" | "celsius" => "°C",
                "percent" => "%",
                "1" | "dimensionless" | "unitless" | "index" => "",
                "metres_above_sea_level" => "m",
                u => u,
            };
            let gap = if unit.is_empty() || unit == "%" {
                ""
            } else {
                " "
            };
            format!(
                "{} {}{gap}{unit}",
                crate::band_display_label(&r.band),
                number(r.value.unwrap_or_default())
            )
        })
        .collect::<Vec<_>>()
        .join(", ");
    let days: Vec<i64> = used
        .iter()
        .filter(|r| !r.is_static())
        .filter_map(|r| r.observed_unix)
        .collect();
    let when = match (days.iter().min(), days.iter().max()) {
        (Some(a), Some(b)) if day(*a) == day(*b) => format!(", read on {}", day(*a)),
        (Some(a), Some(b)) => format!(", read between {} and {}", day(*a), day(*b)),
        _ => String::new(),
    };
    let basis = format!("Worked out with {} from {from}{when}.", f.key);
    if let Some(c) = &f.caution {
        limits.insert(0, c.clone());
    }
    limits.push("An estimate by formula, not a measurement.".into());

    let Some(unit) = f.unit.as_deref() else {
        let code = v.round() as i64;
        let name = class_name(f, code).unwrap_or_else(|| format!("code {code}"));
        if f.void_codes.contains(&code) {
            let why = format!("the formula {} does not apply there ({name}).", f.key);
            return cannot(why, limits);
        }
        let verdict = (*inp.form == AnswerForm::YesNo && !f.yes_codes.is_empty()).then(|| {
            if f.yes_codes.contains(&code) {
                "yes"
            } else {
                "no"
            }
        });
        let lead = match verdict {
            Some("yes") => "Yes. The",
            Some(_) => "No. The",
            None => "The",
        };
        let sentence = format!("{lead} {} at {} is \"{name}\". {basis}", f.noun, inp.place);
        return out(verdict, Some(v), Some(&name), sentence, limits);
    };
    if *inp.form == AnswerForm::YesNo {
        limits.push(
            "This formula has no published line that turns its value into a yes or a no.".into(),
        );
    }
    let sentence = format!(
        "The {} at {} is {} {unit}. {basis}",
        f.noun,
        inp.place,
        number(v)
    );
    out(None, Some(v), None, sentence, limits)
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOW: i64 = 1_797_400_000;

    fn reading(band: &str, value: f64, unit: &str, at: i64) -> Reading {
        Reading {
            band: band.into(),
            value: Some(value),
            unit: Some(unit.into()),
            fact_cid: Some(format!("cid-{band}")),
            observed_unix: Some(at),
            observed_basis: "slot".into(),
            static_release: None,
            slot_s: 3600,
            range: None,
            class: None,
        }
    }

    /// What ask says for `q`, with the formula run by the registry itself.
    fn say(q: &str, readings: &[Reading]) -> JsonValue {
        let (f, _) = asked(q).unwrap();
        let samples = readings
            .iter()
            .map(|r| (r.band.clone(), r.value.unwrap()))
            .collect();
        let v = emem_core::algorithms::DEFAULT.evaluate(&f.key, &samples);
        let outcome = json!({"algorithm_key": f.key, "value": v.ok().flatten()});
        let time = crate::ask_agent::asked_time(q, NOW);
        direct_answer(
            f,
            &Inputs {
                form: &crate::ask_agent::answer_form(q),
                time: time.as_ref(),
                readings,
                outcome: Some(&outcome),
                place: "Oslo",
                place_notes: &[],
                now_unix: NOW,
            },
        )
    }

    #[test]
    fn the_number_asked_for_comes_first() {
        let r = [
            reading("weather.temperature_2m", -10.0, "degC", NOW),
            reading("weather.wind_speed_10m", 30.0 / 3.6, "m/s", NOW),
        ];
        let d = say("What is the wind chill in Oslo right now?", &r);
        let s = d["sentence"].as_str().unwrap();
        assert!(
            s.starts_with("The wind chill at Oslo is -19.5 °C. Worked out with wind_chill@2 from"),
            "{s}"
        );
        assert!(s.contains("temperature -10 °C"), "{s}");
        assert_eq!(d["input_fact_cids"].as_array().unwrap().len(), 2);
    }

    /// Patna floods. The index reads one cell and gave 0.0007 there.
    #[test]
    fn a_low_flood_index_is_not_called_safe() {
        let r = [
            reading("surface_water.recurrence", 0.0, "percent", NOW),
            reading("surface_water.recurrence", 0.0, "percent", NOW),
            reading("copdem30m.elevation_mean", 52.3, "m", NOW),
            reading("gmrt.topobathy_mean", 45.0, "metres_above_sea_level", NOW),
            reading("sentinel1_raw", -3.6, "dB", NOW),
        ];
        let d = say("What is the flood risk in Oslo?", &r);
        let first = d["limits"][0].as_str().unwrap();
        assert!(
            first.contains("does not mean that the place is safe"),
            "{first}"
        );
        assert_eq!(d["input_fact_cids"].as_array().unwrap().len(), 4);
    }

    #[test]
    fn a_class_is_named_and_answers_yes_or_no() {
        let r = |w: f64| {
            [
                reading("weather.precipitation_mm", 0.0, "mm", NOW),
                reading("weather.wind_speed_10m", w, "m/s", NOW),
            ]
        };
        let q = "Is the air stagnant in Oslo?";
        assert_eq!(say(q, &r(1.0))["verdict"], "yes");
        assert_eq!(say(q, &r(9.0))["verdict"], "no");
        let d = say(
            "What is the AQI in Oslo?",
            &[reading("cams.pm25", 61.7, "ug/m^3", NOW)],
        );
        assert_eq!(d["class"], "Unhealthy");
    }

    #[test]
    fn a_missing_or_wrongly_dated_input_is_no_answer() {
        let t = reading("weather.temperature_2m", -10.0, "degC", NOW);
        let d = say("What is the wind chill in Oslo?", std::slice::from_ref(&t));
        assert_eq!(d["verdict"], "cannot_tell");
        assert!(d["sentence"].as_str().unwrap().contains("wind"), "{d}");
        let r = [t, reading("weather.wind_speed_10m", 5.0, "m/s", NOW)];
        let d = say("What was the wind chill in Oslo on 3 January 2024?", &r);
        assert_eq!(d["verdict"], "cannot_tell", "{d}");
        assert!(d["value"].is_null());
    }

    #[test]
    fn a_named_measurement_is_not_a_formula() {
        assert!(asked("What is the NDVI at the fish ponds near Puri?").is_none());
        assert!(asked("What is the rain intensity in Pune?").is_some());
        for q in [
            "Is the Thames at high or low water?",
            "Which parts of Kenya are driest?",
            "What is emem?",
            "Is there snow at Mount Fuji?",
        ] {
            assert!(asked(q).is_none(), "{q}");
        }
    }
}
