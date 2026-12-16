//! Algorithm registry text served corrected.
//!
//! Every field of an algorithm entry serialises into `algorithms_cid`, so the
//! embedded registry keeps its bytes and the correction is applied where an
//! entry is served, marked `text_erratum`, as `BAND_TEXT_ERRATA` does for
//! band text. Each entry here replaced an accuracy figure that emem never
//! measured: a figure with no source, an "editorial" one, an extrapolation,
//! or a step that does not run. A figure a named publication measured for
//! its own product stays, said to be that product's and not this recipe's.

use serde_json::Value as JsonValue;

macro_rules! not_measured {
    ($rest:literal) => {
        concat!(
            "Not measured: emem holds no measurement of this recipe's accuracy, and the figure this entry gave before was not measured by emem.",
            $rest
        )
    };
}

/// (algorithm key, field path, corrected text). A path is dotted: object keys,
/// and array indices as numbers (`inputs.0.explanation`).
pub(crate) const ALGORITHM_TEXT_ERRATA: &[(&str, &str, &str)] = &[
    (
        "eudr_dds@1",
        "accuracy_band",
        "Not measured: emem has not measured the accuracy of this verdict. The figure this entry gave before (about 88 to 95 %, \"depending on biome and driver-class refinement\") was not measured by emem, and the driver-class (WRI) and RADD steps do not run (see the formula). For the published accuracy of the input maps, see eudr_compliance@1. The endpoint states failing-cell area, polygon area and failure_fraction, so an operator can show the numbers behind a contested statement.",
    ),
    (
        "eudr_compliance@1",
        "accuracy_band",
        "JRC GFC2020 V3 producer's accuracy 88 % globally, 80-85 % in the agroforestry-dominated West African belt (Bourgoin et al. 2026). Hansen GFC user's accuracy 87 % for 2000 cover >= 25 %, 73 % for cover 0-25 % (Hansen et al. 2013, supplementary). These are the published accuracies of the input maps. emem has not measured the accuracy of this verdict: the figure this entry gave before (about 95 % for 'fail' with a WRI driver-attribution filter on top) was not measured by emem, and no driver-attribution filter runs.",
    ),
    (
        "soc_estimate_s2_dem@1",
        "accuracy_band",
        not_measured!(" The tiers stay: A is the global SoilGrids prior alone, B blends Sentinel-2 and the DEM in-region, C is calibrated on lab samples. Never present a tier-B value as tier-C."),
    ),
    (
        "soc_estimate_s2_dem@1",
        "output.explanation",
        "Topsoil (0-30 cm) Soil Organic Carbon concentration in g C / kg soil. The three-tier confidence label (A_prior_only / B_s2_blend / C_lab_calibrated) MUST be surfaced. DO NOT use tier-B for carbon-credit certification. emem has not measured the R² of any tier. Multiply by bulk_density × depth_m × 100 to convert g/kg to t SOC / ha.",
    ),
    (
        "typed_stress_attribution@1",
        "accuracy_band",
        not_measured!(" The typed precision of `unexplained` is a referral signal, not a measurement."),
    ),
    (
        "rice_methane_awd_modeled@1",
        "accuracy_band",
        "±25-30 % at the seasonal-flux magnitude level (IPCC 2019 Vol 4 Ch 5 stated Tier-2 uncertainty for rice CH₄, dominated by the SFw uncertainty range of 0.46-0.59 for AWD in Table 5.12). That is the IPCC method's stated uncertainty; emem has not measured this recipe. The figure this entry gave before for telling AWD from continuous flooding (over 90 % concordance with eddy-covariance ground truth) was not measured by emem.",
    ),
    (
        "sowing_date_detection@1",
        "accuracy_band",
        "Published results for this kind of method: RMSE about 9 d against agronomist-recorded sowing in 18 US Midwest counties (Bolton & Friedl 2013), and 7-12 d on Indian smallholder plots depending on cloud cover (Singh et al. 2024). emem has not measured this recipe. Expect larger errors in heavy-monsoon zones; state the SAR-only fallback when fewer than 3 optical observations fall in the search window.",
    ),
    (
        "harvest_date_detection@1",
        "accuracy_band",
        "Published results for this kind of method: RMSE 5-10 d for major cereals (Whitcraft 2015; Mandanici 2022), and recall above 80 % at 90 % monsoon cloud with a Sentinel-1 confirmation channel (Veloso 2017). emem has not measured this recipe. Tropical and wet harvest seasons degrade detectability: surface low confidence when monsoon cloud is over 60 %.",
    ),
    (
        "harvest_date_detection@1",
        "output.explanation",
        "Unix epoch second of the detected harvest date. Published RMSE 5-10 d for major cereals (Whitcraft 2015; Mandanici 2022); emem has not measured this recipe. Pair with `sowing_date_detection@1` and `gdd_phenology@1` to derive growing-season length and validate against crop-specific phenology priors. Triple confirmation (NDVI drop + NDTI rise + B11 jump) trades recall for precision in heavy cloud; emem has not measured either, so surface both as not measured.",
    ),
    (
        "crop_loss_event_assessment@1",
        "accuracy_band",
        not_measured!(" SAR cross-validation is meant to help in cloud-prone seasons; that is not measured either."),
    ),
    (
        "crop_archetype_embedding_match@1",
        "accuracy_band",
        not_measured!(" Expect it to fall in mixed-cropping zones where a cell mixes two archetypes; surface `mixed_field` when the confidence is below 0.05."),
    ),
    (
        "embedding_temporal_change_year@1",
        "accuracy_band",
        not_measured!(" It saturates for subtle within-class changes (for example crop rotation between similar archetypes)."),
    ),
    (
        "multimodal_change_score@1",
        "accuracy_band",
        not_measured!(" It is meant to cut false positives over any single-sensor baseline at the same threshold; that is not measured either."),
    ),
    (
        "prithvi_archetype_match@1",
        "accuracy_band",
        not_measured!(" Confidence margins below 0.04 indicate ambiguity (mixed-class cells, transitional landscapes)."),
    ),
    (
        "prithvi_temporal_change@1",
        "accuracy_band",
        not_measured!(" It saturates for sub-chip change because of the 6.7 km receptive field."),
    ),
    (
        "prithvi_tessera_ensemble_change@1",
        "accuracy_band",
        not_measured!(" Single-model alerts (one score over 0.15, the other under 0.05) are dominated by Prithvi receptive-field aliasing."),
    ),
    (
        "clay_archetype_match@1",
        "accuracy_band",
        not_measured!(" The Clay segmentation result on Amazon land use with a lightweight decoder (IoU 92.4, F1 95.6) is the model's published result on another task, not this recipe's accuracy. Confidence margins below 0.04 indicate ambiguity."),
    ),
    (
        "clay_temporal_change@1",
        "accuracy_band",
        not_measured!(" It saturates for sub-chip change because of the 2.56 km receptive field."),
    ),
    (
        "clay_prithvi_tessera_triple_consensus@1",
        "accuracy_band",
        not_measured!(" Treat `one_or_none` as inconclusive: it is dominated by single-model receptive-field aliasing."),
    ),
    (
        "deforestation_triple@1",
        "accuracy_band",
        "Producer's accuracy 88.0 % / user's accuracy 87.0 % on the Hansen GFC validation set for stand-replacement disturbance >= 0.5 ha at 30 m (Hansen et al. 2013, Table S4). That is Hansen's published accuracy, not this recipe's; emem has not measured this recipe. The triple-encoder uplift this entry gave before (3-5 pp, extrapolated from benchmark trends) was not measured by emem.",
    ),
    (
        "disaster_anomaly_triple@1",
        "accuracy_band",
        "No published accuracy for spatial-anomaly triple consensus on disaster events, and emem has not measured it. The single-encoder figure this entry gave before (over 70 % of landslide scars recovered at 2-σ, set against van Westen et al. 2008) was not measured by emem. State no figure until it is validated on a hand-labelled disaster polygon set.",
    ),
    (
        "climate_archetype_triple@1",
        "accuracy_band",
        "No published accuracy for the triple-encoder Köppen-style classifier, and emem has not measured it. The figures this entry gave before (top-1 0.70-0.85 for a single-encoder analogue, and an expected 0.78-0.88 here) were not measured by emem. State no figure until it is validated on a held-out Beck et al. 2018 sample.",
    ),
    (
        "prithvi_canola_yield_frozen_encoder@1",
        "accuracy_band",
        not_measured!(" Expect it to be weaker on related broadleaf crops (rapeseed in Europe, soybean in North America) without crop-specific recalibration. It returns 'no_canola_signal' rather than a number outside its training distribution."),
    ),
    (
        "prithvi_canola_yield_frozen_encoder@1",
        "citation",
        "CYPRESS (arXiv 2510.26609) reports R² = 0.81, RMSE = 0.44 t/ha on Canadian Prairies canola validation, using a frozen Prithvi-EO-2.0-600M encoder + dense regression head. The 300M variant this responder ran is the same architecture family with about half the parameters; emem has not measured its accuracy. FARM (MDPI AgriEngineering 8/1/2) is the matched-method baseline.",
    ),
    (
        "prithvi_cafe_flood_segmentation@1",
        "accuracy_band",
        not_measured!(" Expect it to degrade over urban areas (corner reflectors confuse SAR), heavily forested floodplains (canopy double-bounce confounds VV) and sub-pixel floods (channels under 10 m)."),
    ),
    (
        "landslide_post_event_sar_dnn@1",
        "accuracy_band",
        not_measured!(" Expect it to drop sharply over densely vegetated slopes (canopy double-bounce masks the bare-earth signal) and narrow channels (sub-cell resolution)."),
    ),
    (
        "wildfire_burn_intensity_dnbr_finetune@1",
        "accuracy_band",
        not_measured!(" The Prithvi probe head is meant to reduce dNBR confusion in heterogeneous canopies (Mediterranean pine, tropical eucalypt); that is not measured either."),
    ),
    (
        "farm_boundary_clay_edges@1",
        "accuracy_band",
        not_measured!(" Expect lower agreement with FTW v1 polygons in rainfed or sparse regions, where parcel edges are textural rather than spectral."),
    ),
    (
        "rooftop_solar_potential_dem_aspect@1",
        "accuracy_band",
        not_measured!(" It is a theoretical ceiling. Error is higher on steep roofs, because the 30 m DEM undersamples sub-cell roof pitch."),
    ),
    (
        "building_damage_prithvi_pre_post@1",
        "accuracy_band",
        not_measured!(" The cosine threshold is class-calibrated, which is meant to make it better than `prithvi_temporal_change@1` on built environments; that is not measured either."),
    ),
    (
        "soil_organic_carbon_clay_probe@1",
        "accuracy_band",
        not_measured!(" The probe is trained on SoilGrids labels, so agreement with SoilGrids is not independent ground truth."),
    ),
    (
        "soil_organic_carbon_clay_probe@1",
        "inputs.0.explanation",
        "Clay v1.5 1024-D embedding at the cell. A linear probe trained on SoilGrids labels (Hengl et al. 2017) regresses log(SOC%) directly from the embedding. emem has not measured its cross-validated R²; the figure this entry gave before (about 0.61) was not measured by emem.",
    ),
    (
        "coastal_erosion_ndwi_trend@1",
        "accuracy_band",
        not_measured!(" Expect larger errors on rocky coasts and tidal-flat estuaries, where NDWI is ambiguous."),
    ),
    (
        "crop_type_tessera_prototype@1",
        "accuracy_band",
        not_measured!(" Expect lower agreement outside the regions its prototypes come from."),
    ),
    (
        "forest_carbon_biomass_prithvi_regress@1",
        "accuracy_band",
        not_measured!(" Per-pixel uncertainty rises with canopy height over 30 m (saturation)."),
    ),
    (
        "satclip_geo_signature@1",
        "accuracy_band",
        not_measured!(" It is meant as a location prior when chip data is missing."),
    ),
    (
        "urban_heat_island_imhoff@1",
        "accuracy_band",
        "The NDBI proxy adds error to the Imhoff UHI prediction over what ground-truth impervious surface would give. emem has not measured how much; the figure this entry gave before (about ±15 %) was not measured by emem. Treat output magnitudes as relative rankings, not absolute LST anomaly K. The 41 K Imhoff coefficient itself is a continental-US summer-day slope and degrades outside CONUS biomes.",
    ),
    (
        "enteric_ch4_dairy_tier1_ipcc2019@1",
        "accuracy_band",
        "±30-50 % at the per-cow level (IPCC 2019 Tier 1 stated uncertainty range; Tier 1 dairy-cattle EFs vary 46-138 kg CH4/head/year across regions in Table 10.11). Tightens to ±10-20 % at the national inventory aggregate, where errors average. The single-temperature-band climate-zone proxy used here adds error over the IPCC-recommended country-level Tier 1 lookup; emem has not measured how much (the figure this entry gave before, ±15 %, was not measured by emem). Use the operator's farm-management-record Tier 2 chain (IPCC Equation 10.21 with dry-matter intake, digestibility, fat content) when a smaller uncertainty is required.",
    ),
    (
        "residue_burn_multisensor@1",
        "accuracy_band",
        not_measured!(" The classes are ordered by how many sensors agree: `high_confidence_burn` (3 or more), `likely_burn`, then `single_sensor_signal`, which is a triage signal only."),
    ),
    (
        "gdd_phenology@1",
        "accuracy_band",
        "A systematic bias in the temperature inputs moves the sum by one GDD per day of the season per °C of bias. The figure this entry gave before for NASA POWER against in-situ stations (RMSE about 1.2 °C, about 3 % of a 1500 GDD season) was not measured by emem.",
    ),
    (
        "fapar_ndvi_myneni@1",
        "accuracy_band",
        not_measured!(" The linear assumption is weakest in sparse canopies (LAI < 1), where it underestimates absorption."),
    ),
    (
        "canopy_chlorophyll_ndre@1",
        "accuracy_band",
        not_measured!(" The linear simplification trades the upper-tail accuracy of full PROSAIL inversion for transparency and reproducibility."),
    ),
    (
        "crop_water_stress_index_proxy@1",
        "accuracy_band",
        not_measured!(" The meteorological gating is meant to reduce false positives over cool-and-dry baselines."),
    ),
    (
        "bathymetry_stumpf_log_ratio@1",
        "accuracy_band",
        not_measured!(" Errors grow deeper than 15 m and over turbid or vegetated bottoms. The m1=2300, m0=0.5 coefficients are the global default and benefit from local tuning when ground truth exists."),
    ),
    (
        "water_chl_proxy_blue_green@1",
        "accuracy_band",
        not_measured!(" It over-estimates in turbid case-2 water: pair it with `water_turbidity_red_band@1` and gate the chl estimate when turbidity is over ~10 FNU."),
    ),
    (
        "water_turbidity_red_band@1",
        "accuracy_band",
        not_measured!(" It saturates above ~80 FNU, where red reflectance plateaus and the 1/(1-2r) term grows without bound."),
    ),
    (
        "flood_extent_sar_threshold@1",
        "accuracy_band",
        not_measured!(" Expect lower accuracy in mountain shadow and layover, urban areas (corner reflectors) and densely vegetated wetlands; pair it with the wetland classifier and a slope mask there."),
    ),
    (
        "flood_extent_sar_threshold@2",
        "accuracy_band",
        not_measured!(" Expect lower accuracy in mountain shadow and layover, urban areas (corner reflectors) and densely vegetated wetlands; pair it with the wetland classifier and a slope mask there."),
    ),
    (
        "solar_pv_likelihood@1",
        "accuracy_band",
        not_measured!(" It targets utility-scale farms (over 5 ha); rooftop PV needs sub-metre imagery and a different model."),
    ),
    (
        "wetland_binary_s1_s2_dem@1",
        "accuracy_band",
        not_measured!(" It confuses tidal flats with coastal water at slack tide; the elevation gate rejects most false positives over hill-shadow SAR returns."),
    ),
    (
        "aquaculture_pond_proxy@1",
        "accuracy_band",
        not_measured!(" Expect lower accuracy inland, where rice paddies and irrigation reservoirs share the optical signature; the SAR term is the discriminator."),
    ),
    (
        "sar_coherence_change_proxy@1",
        "accuracy_band",
        not_measured!(" Expect weaker results over forest (canopy reflects double-bounce changes weakly) and in mountain shadow."),
    ),
    (
        "methane_plume_swir_anomaly@1",
        "accuracy_band",
        not_measured!(" Expect many false positives from non-methane SWIR variability (bright sand, mine tailings, snow). Treat it as a SCREEN, not a detector."),
    ),
    (
        "cross_modal_s1_s2_consistency@1",
        "accuracy_band",
        not_measured!(" The proxy has no dedicated published benchmark. Its value is in cheap screening, not classification."),
    ),
    (
        "wildfire_ignition_risk_lst_lfm@1",
        "accuracy_band",
        not_measured!(""),
    ),
    (
        "urban_heat_island_lst_canopy@1",
        "accuracy_band",
        not_measured!(" It degrades sharply in dense cores with no vegetated neighbours, where it returns null."),
    ),
    (
        "mining_extraction_footprint@1",
        "accuracy_band",
        not_measured!(" Expect lower recall in legacy or reclaimed mines where vegetation has regrown."),
    ),
    (
        "flood_recession_sar_decline@1",
        "accuracy_band",
        not_measured!(" It degrades on urban flooding, because building radar shadow looks like persistent water."),
    ),
];

/// The registry text an erratum replaces is out of date, and the reason a
/// reader sees.
const WHY: &str = "the registry's text for these fields states an accuracy emem has not measured; it stays in the registry because algorithms_cid hashes it, and the corrected text is served here";

/// The field a dotted path names, if the entry has it.
fn field_mut<'a>(v: &'a mut JsonValue, path: &str) -> Option<&'a mut JsonValue> {
    path.split('.')
        .try_fold(v, |cur, part| match part.parse::<usize>() {
            Ok(i) => cur.get_mut(i),
            Err(_) => cur.get_mut(part),
        })
}

/// Serve `entry` (one algorithm, serialised) with its errata applied. A path
/// the entry does not carry, as in a summary projection, is left out.
pub(crate) fn apply_algorithm_errata(key: &str, entry: &mut JsonValue) {
    let mut fields: Vec<&str> = Vec::new();
    for (_, path, text) in ALGORITHM_TEXT_ERRATA.iter().filter(|(k, _, _)| *k == key) {
        if let Some(slot) = field_mut(entry, path).filter(|s| s.is_string()) {
            *slot = JsonValue::String((*text).to_string());
            fields.push(path);
        }
    }
    if !fields.is_empty() {
        if let Some(map) = entry.as_object_mut() {
            map.insert(
                "text_erratum".into(),
                serde_json::json!({ "fields": fields, "why": WHY }),
            );
        }
    }
}

/// One algorithm entry as served: the registry's bytes with errata applied.
pub(crate) fn algorithm_as_served(a: &emem_core::algorithms::Algorithm) -> JsonValue {
    let mut v = serde_json::to_value(a).unwrap_or(JsonValue::Null);
    apply_algorithm_errata(&a.key, &mut v);
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    /// eudr_dds@1 claimed about 88-95 % accuracy, inherited from a recipe
    /// whose own figure leaned on a driver filter that never ran.
    #[test]
    fn eudr_dds_no_longer_claims_an_unmeasured_accuracy() {
        let reg = &*emem_core::algorithms::DEFAULT;
        let a = reg.lookup("eudr_dds@1").expect("in the registry");
        assert!(a.accuracy_band.as_deref().unwrap_or("").contains("88-95"));
        let served = algorithm_as_served(a);
        let text = served["accuracy_band"].as_str().unwrap();
        assert!(text.starts_with("Not measured"), "{text}");
        assert_eq!(
            served["text_erratum"]["fields"],
            serde_json::json!(["accuracy_band"])
        );
        let c = algorithm_as_served(reg.lookup("eudr_compliance@1").unwrap());
        assert!(!c["accuracy_band"].as_str().unwrap().contains("~95 %"));
    }

    /// Every erratum names an entry and a text field the registry has, and
    /// changes it: an erratum that matches nothing would be silent.
    #[test]
    fn every_erratum_lands_on_a_field_the_registry_has() {
        let reg = &*emem_core::algorithms::DEFAULT;
        for (key, path, text) in ALGORITHM_TEXT_ERRATA {
            let a = reg
                .lookup(key)
                .unwrap_or_else(|| panic!("{key} not in the registry"));
            let mut raw = serde_json::to_value(a).unwrap();
            let before = field_mut(&mut raw, path)
                .and_then(|v| v.as_str().map(str::to_string))
                .unwrap_or_else(|| panic!("{key} has no text at {path}"));
            assert_ne!(before, *text, "{key} {path} changes nothing");
            assert!(!text.contains('—'), "{key} {path}: no em dash");
            let served = algorithm_as_served(a);
            let fields = served["text_erratum"]["fields"].as_array().unwrap();
            assert!(fields.iter().any(|f| f == path), "{key} {path}");
        }
    }

    /// A served accuracy figure names where it comes from: a cited study (a
    /// year), a measurement by emem, or says it is not measured. A bare
    /// figure is a claim nobody can check.
    /// Whether `t` states an accuracy figure: a percentage, a fit statistic,
    /// or a ± bound.
    fn states_a_figure(t: &str) -> bool {
        let percent = t.char_indices().any(|(i, c)| {
            c == '%'
                && t[..i]
                    .trim_end()
                    .chars()
                    .last()
                    .is_some_and(|p| p.is_ascii_digit())
        });
        let lower = t.to_lowercase();
        percent
            || [
                "r²",
                "rmse",
                "iou",
                "auc",
                "top-1",
                "precision",
                "±",
                "f1 ",
                "accuracy 0.",
            ]
            .iter()
            .any(|k| lower.contains(k))
    }

    /// Whether `t` names a year, as a citation does.
    fn cites_a_year(t: &str) -> bool {
        let d: Vec<char> = t.chars().collect();
        d.windows(4).enumerate().any(|(i, w)| {
            w.iter().all(char::is_ascii_digit)
                && (w[0..2] == ['1', '9'] || w[0..2] == ['2', '0'])
                && !(i > 0 && d[i - 1].is_ascii_digit())
                && !d.get(i + 4).is_some_and(char::is_ascii_digit)
        })
    }

    /// A served accuracy figure names where it comes from: a cited study (a
    /// year), a measurement by emem, or says it is not measured. A bare
    /// figure is a claim nobody can check.
    #[test]
    fn every_served_accuracy_figure_names_its_source() {
        assert!(states_a_figure("R² 0.6-0.8") && states_a_figure("about 85 % of"));
        assert!(!states_a_figure("a 3-class map"));
        assert!(cites_a_year("(Hansen et al. 2013)") && !cites_a_year("tile 120135"));
        // A rule's stated deductions and a lab result with its interval.
        let exempt = ["soc_change_credit@1", "canopy_loss_seasonal_nbr@1"];
        let mut bare = Vec::new();
        for a in &emem_core::algorithms::DEFAULT.algorithms {
            if exempt.contains(&a.key.as_str()) {
                continue;
            }
            let served = algorithm_as_served(a);
            let Some(text) = served["accuracy_band"].as_str() else {
                continue;
            };
            let sourced = cites_a_year(text)
                || text.contains("not measured")
                || text.starts_with("Not measured")
                || text.contains("measured by the emem methods lab");
            if states_a_figure(text) && !sourced {
                bare.push(format!("{} accuracy_band: {text}", a.key));
            }
        }
        assert!(
            bare.is_empty(),
            "figures with no source:\n{}",
            bare.join("\n")
        );
    }
}
