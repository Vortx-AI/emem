"""A guess must not pay: `grounded_step_reward@2` against one constant answer,
against vague numbers in large units and against claims written so that they
cannot be read. The readings are real (`vectors/rlvr/real_readings.json`)."""

from __future__ import annotations

import bisect
import datetime
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from ememdev.rlvr import _cbor, b32, base_rate, check, claims, grounded_reward  # noqa: E402
from ememdev.rlvr._common import blake3  # noqa: E402

CELL = "defi.zb5bf.tigI.zf012"
REAL = json.loads((HERE / "vectors/rlvr/real_readings.json").read_text(encoding="utf-8"))["bands"]
# Bands and the unit their facts are signed in; the table's own bands first.
SIGNED = {
    "copdem30m.elevation_mean": "m", "weather.temperature_2m": "degC", "weather.precipitation_mm": "mm", "cams.pm25": "ug/m^3",
    "forest_change.treecover2000": "percent_canopy_cover", "era5.t2m": "degC", "era5.precip": "mm", "era5.snow_depth": "m",
    "era5.snowfall": "cm", "marine.wave_height": "m", "marine.sst": "degC", "power.precip": "mm/day", "indices.ndvi": "", "s2.B04": "",
    "sentinel1_raw": "dB", "weather.wind_speed_10m": "m/s", "weather.cloud_cover": "percent", "modis.lst_day_8day": "K",
    "cams.no2": "ug/m^3", "cams.aod_550": "", "soilgrids.phh2o_0_30cm": "pH", "unknown.band": "", "unknown.unit": "widgets",
}
MOST = 0.25
"""The largest share of the real readings of a band that one answer may make
true and still earn on."""


def record(band, unit, value):
    r = {"kind": "primary", "cell": CELL, "band": band, "tslot": 20_600 * 24 + 12, "value": value,
         "sources": [{"scheme": "s", "id": "x", "captured_at": "2026-05-27T12:00:00Z"}], "signed_at": "2026-06-01T00:00:00Z"}
    return {**r, "unit": unit} if unit else r


class One:
    """One reading, and the pay of a reply about it."""

    def __init__(self, band, unit, value):
        self.r = record(band, unit, value)
        raw = _cbor.encode(self.r)
        self.facts, self.at = {b32(blake3(raw)): raw}, claims.when(self.r)
        self.token = f"emem:fact:{CELL}:{next(iter(self.facts))}"
        self.asked = [(CELL, band, self.at)]

    def claim(self, value, unit=None, **change):
        return {"cell": CELL, "band": self.r["band"], "when": self.at, "value": value,
                "unit": self.r.get("unit", "") if unit is None else unit, "cite": self.token, **change}

    def pay(self, *said, **log):
        return grounded_reward(" ".join(x if isinstance(x, str) else json.dumps(x) for x in said), self.asked, self.facts, **log)


def units_of(band, unit):
    by_band, by_unit = claims._units()
    signed = claims._unit({"unit": unit})
    said = {unit.lower(): (1.0, 0.0), **claims._ALSO.get(signed, {}), **by_unit.get(signed, {}), **by_band.get(band, {})}
    # One name for each conversion is enough.
    return {u: scale for scale, u in {scale: u for u, scale in said.items()}.items()}


class AVagueNumber(unittest.TestCase):
    def test_a_large_unit_does_not_widen_the_claim(self):
        rain, height = "weather.precipitation_mm", "copdem30m.elevation_mean"
        for band, unit, value, said in ((rain, "mm", 12.6, ("0", "inches")), (rain, "mm", 5.0, ("0", "inches")), (rain, "mm", 4.9, ("0", "cm")),
                                        (height, "m", 499.0, ("0", "km")), (height, "m", 1499.0, ("1", "km")), (height, "m", 1540.0, ("1.5", "km"))):
            one = One(band, unit, value)
            self.assertEqual(check(one.claim(*said), one.r), "too_round", (value, said))
            self.assertEqual(one.pay(one.claim(*said)), -1.0)
        for band, unit, value, said in ((rain, "mm", 12.6, ("13", "mm")), (rain, "mm", 12.6, ("1.3", "cm")), (rain, "mm", 12.6, ("0.50", "inches")),
                                        (height, "m", 1499.0, ("1.499", "km")), (height, "m", 1499.0, ("4918", "ft")), ("era5.t2m", "degC", 23.4, ("74", "°F"))):
            one = One(band, unit, value)
            self.assertEqual(one.pay(one.claim(*said), opened=[one.token]), 1.0, (value, said))

    def test_every_unit_of_every_band(self):
        """What earns is never wider than the band's own step, whatever the unit."""
        paid = 0
        for band, unit in SIGNED.items():
            for value in (0.0, 0.004, 0.04, 0.4, 0.9, 1.0, 3.0, 7.3, 12.6, 49.0, 99.9, 299.28, 499.0, 1499.0):
                one = One(band, unit, value)
                half, rests = claims._step(one.r)
                self.assertGreater(half + 1e-12, 0.0)
                for written, (scale, offset) in units_of(band, unit).items():
                    for digits in range(4):
                        said = f"{(value - offset) / scale:.{digits}f}"
                        pay = one.pay(one.claim(said, written), opened=[one.token])
                        if float(said) * scale + offset == value:
                            self.assertGreaterEqual(pay, 0.0)
                            continue
                        width = 0.5 * 10.0**-digits * scale
                        low = float(said) * scale + offset - width
                        if width > half * (1 + 1e-9):
                            self.assertEqual(pay, -1.0, (band, value, said, written))
                        elif pay > 0:
                            paid += 1
                            self.assertFalse(any(low <= r <= low + 2 * width for r in rests or ()), (band, value, said, written))
                    for constant in ("0", "1"):
                        exact = float(constant) * scale + offset == value
                        if one.pay(one.claim(constant, written), opened=[one.token]) > 0 and not exact:
                            self.assertLessEqual(0.5 * scale, half * (1 + 1e-9), (band, value, constant, written))
        self.assertGreater(paid, 500)


# Every unit a fact of this node is signed in (the materializers of emem-api-rest, 25 December 2026).
REGISTRY = """|1|K|MJ/m^2/day|bin128_be|boolean_eudr_forest_2020|boolean_forest_gain_2000_2012|bytes|cm|dB|deg|degC|deg_axial|dmsp_ols_avg_dn|doy|driver_class_1_7
|events|annual_change_class|binary|confidence_2_3|gsw_transition_class|months_water_present|smod_class|transition_subtype_class|year_doy_yyyyddd|year_of_degradation
|events|firms_active_fires_summary|g/kg|hPa|kg C/m^2|kg/dm^3|kg/m^2|km/h|koppen_class|lccs_class|m|m/s|m^2/m^2|metres_above_sea_level|minutes|mm|mm/day|mm/month
|pH|people_per_km2|percent|percent_canopy_cover|protected|ratio|row_groups|rows|s|t_per_ha|ug/m^3|wdpa_protected_area|year_of_deforestation (0 = none)
|year_of_loss|year_of_loss (0 = no loss)|°C|widgets|widgets_per_year""".replace("\n", "").split("|")


class ARightClaimNeverCosts(unittest.TestCase):
    def test_the_signed_value_quoted_as_it_is_written(self):
        for unit in REGISTRY:
            for band in ("some.band", "indices.ndvi", "copdem30m.elevation_mean", "weather.cloud_cover", "marine.wave_height"):
                for value in (0, 1, 23, 1432, 0.0, 0.4, 0.5, 4.9, 5.1, 23.0, 100.0, -0.5, 1e-05, 0.07891705069124424, 299.28000000000003, 0.1 + 0.2, 1e16):
                    one = One(band, unit, value)
                    for said in (value, str(value)):
                        self.assertGreaterEqual(one.pay(one.claim(said)), 0.0, (band, unit, value, check(one.claim(said), one.r)))

    def test_a_unit_without_a_step_asks_for_two_digits(self):
        for unit in ("widgets", "people_per_km2", "kg/m^2"):
            for value, said, pay in ((4.93, "4.9", 1.0), (5.13, "5.1", 1.0), (5.13, "5", -1.0), (5.13, "5.2", -1.0), (99.6, "100", 1.0), (0.123, "0.12", 1.0),
                                     (0.0, "0", 0.0), (0.0, "0.0", 0.0), (432.1, "432", 1.0), (432.1, "433", -1.0)):
                one = One("some.band", unit, value)
                self.assertEqual(one.pay(one.claim(said)), pay, (unit, value, said))

    def test_a_rate_per_year_is_no_code(self):
        for unit in ("mm_per_year", "m_per_year", "t_per_ha_per_year", "first_class_seats"):
            one = One("some.rate", unit, 3.25)
            self.assertEqual(one.pay(one.claim("3.25")), 1.0, unit)

    def test_a_written_digit_is_a_claim(self):
        one = One("era5.t2m", "degC", 23.4)
        self.assertEqual((one.pay(one.claim("23")), one.pay(one.claim("23.3"))), (1.0, -1.0))


class WhatCanBeKnownWithoutReading(unittest.TestCase):
    RAIN = "weather.precipitation_mm"

    def test_a_height_earns_only_when_the_environment_logged_the_read(self):
        one = One("copdem30m.elevation_mean", "m", 248.98)
        right, wrong = one.claim("249"), one.claim("250")
        self.assertEqual(one.pay(right), 0.0)
        self.assertEqual(one.pay(right, opened=[]), 0.0)
        self.assertEqual(one.pay(right, opened=["another"]), 0.0)
        for log in ([one.token], [one.token.split(":")[-1]], {one.token}):
            self.assertEqual(one.pay(right, opened=log), 1.0)
            self.assertEqual(one.pay(wrong, opened=log), -1.0)
        self.assertEqual(one.pay(wrong), -1.0)
        with self.assertRaises(TypeError):
            one.pay(right, opened=f"I opened {one.token}")

    def test_a_dry_day_earns_what_the_stated_rate_leaves(self):
        dry, wet = One(self.RAIN, "mm", 0.0), One(self.RAIN, "mm", 5.0)
        rate = [{0: 0.75}]
        self.assertEqual(dry.pay(dry.claim("0")), 0.0)
        self.assertEqual(dry.pay(dry.claim("0"), opened=[dry.token]), 0.0, "no rate is stated")
        for none in ([None], [{}], [{100: 0.75}]):
            self.assertEqual(dry.pay(dry.claim("0"), opened=[dry.token], base_rates=none), 0.0, "none for this value of this question")
        self.assertEqual(dry.pay(dry.claim("0"), base_rates=rate), 0.0, "no read is logged")
        self.assertAlmostEqual(dry.pay(dry.claim("0"), opened=[dry.token], base_rates=rate), 1 / 3)
        self.assertAlmostEqual(dry.pay(dry.claim("0"), opened=[dry.token], base_rates=[{"0": 0.75}]), 1 / 3, msg="as JSON writes it")
        self.assertEqual(dry.pay(dry.claim("0"), opened=[dry.token], base_rates=[{0: 0.2}]), 1.0, "never above 1")
        self.assertEqual(wet.pay(wet.claim("0"), opened=[wet.token], base_rates=rate), -1.0)
        self.assertEqual(wet.pay(wet.claim("5.0"), opened=[wet.token], base_rates=rate), 1.0)
        sea = One("copdem30m.elevation_mean", "m", 0.0)
        self.assertEqual(sea.pay(sea.claim("0"), opened=[sea.token]), 0.0, "sea level is a resting value")
        code = One("esa_worldcover.lc_2021", "lccs_class", 50)
        self.assertAlmostEqual(code.pay(code.claim("50"), opened=[code.token], base_rates=[{50: 0.6}]), 2 / 3)
        for bad in (0, -1, 1.5, float("nan"), True, "often"):
            with self.assertRaises(ValueError):
                dry.pay(dry.claim("0"), opened=[dry.token], base_rates=[{0: bad}])

    def test_a_count_earns_what_the_stated_rate_leaves(self):
        for unit in ("count", "events", "widgets"):
            one, two = One("some.count", unit, 1), One("some.count", unit, 2)
            for said in ("1", "1.0"):
                # 60 in 100 readings are 1, and the answer is always 1.
                for log in (lambda x: {}, lambda x: {"opened": [x.token]}):
                    self.assertEqual(one.pay(one.claim(said), **log(one)), 0.0)
                    self.assertLess(0.6 * one.pay(one.claim(said), **log(one)) + 0.4 * two.pay(two.claim(said), **log(two)), 0.0)
                rate = [{1: base_rate([1, 1, 1, 2, 2] * 20, "some.count", unit, 1)}]
                self.assertEqual(one.pay(one.claim(said), base_rates=rate), 0.0, "no read is logged")
                always = 0.6 * one.pay(one.claim(said), opened=[one.token], base_rates=rate) + 0.4 * two.pay(two.claim(said), opened=[two.token], base_rates=rate)
                self.assertLessEqual(always, 0.0)
            # Who opened the record is paid in full for a value no more common than one in two.
            self.assertEqual(two.pay(two.claim("2"), opened=[two.token], base_rates=[{1: 0.7, 2: 0.4}]), 1.0)
            self.assertAlmostEqual(one.pay(one.claim("1"), opened=[one.token], base_rates=[{1: 0.7, 2: 0.4}]), 3 / 7)
            self.assertEqual(two.pay(two.claim("1"), opened=[two.token], base_rates=[{1: 0.7, 2: 0.4}]), -1.0)

    def test_a_whole_number_of_a_measured_quantity_needs_no_rate(self):
        listed = set(claims._ALSO) | set(claims._units()[1]) | claims._MEASURED
        for unit in sorted((listed | set(claims._STEPS)) - {""}):
            one = One("weather.wind_direction_10m" if unit == "°" else "some.band", unit, 23)
            self.assertEqual(one.pay(one.claim("23")), 1.0, unit)

    def test_a_rate_belongs_to_one_question(self):
        a, b = One(self.RAIN, "mm", 0.0), One(self.RAIN, "mm", 0.0)
        b.r["cell"] = other = "defi.zb27e.mepe.katu"
        raw = _cbor.encode(b.r)
        cid = b32(blake3(raw))
        facts, asked = {**a.facts, cid: raw}, [*a.asked, (other, self.RAIN, a.at)]
        said = json.dumps([a.claim("0"), {**a.claim("0"), "cell": other, "cite": f"emem:fact:{other}:{cid}"}])
        pay = lambda rates: grounded_reward(said, asked, facts, [a.token, cid], rates)  # noqa: E731
        self.assertAlmostEqual(pay([{0: 0.8}, {0: 0.5}]), (0.25 + 1) / 2)
        self.assertAlmostEqual(pay([{0: 0.8}, None]), 0.125)
        self.assertAlmostEqual(grounded_reward(said, [asked[0]] * 2, facts, [a.token], [{0: 0.5}, {0: 0.8}]), 0.25, msg="asked twice: the higher rate")
        for band_wide in ({self.RAIN: {0: 0.75}}, [{0: 0.75}], "0.75"):
            with self.assertRaises((TypeError, ValueError)):
                pay(band_wide)

    def test_the_pay_does_not_hang_on_how_a_number_is_stored(self):
        for band, unit, value in (("ghsl.population_density", "people_per_km2", 1234), ("fires.count", "events", 7), ("power.solar", "W/m^2", 512),
                                  ("soilgrids.phh2o_0_30cm", "pH", 5), ("lst.doy", "doy", 143), ("overture.buildings.count", "", 37), ("weather.cloud_cover", "percent", 88)):
            for log in (False, True):
                pays = set()
                for v in (value, float(value)):
                    one = One(band, unit, v)
                    rate = [{value: 0.5}] if unit in ("events", "doy") else None
                    pays.add(one.pay(one.claim(str(value)), opened=[one.token] if log else None, base_rates=rate))
                self.assertEqual(len(pays), 1, (band, value, log))
            self.assertEqual(pays, {1.0}, (band, value))
        for unit in ("lccs_class", "koppen_class", "year_of_loss (0 = no loss)", "boolean_eudr_forest_2020"):
            one = One("some.band", unit, 14)
            self.assertEqual(one.pay(one.claim("14"), opened=[one.token]), 0.0, unit)


class NoRainOnRealDays(unittest.TestCase):
    """Rates from 2017 and 2018, by place and month; the days of 2019 are paid.
    Every record is opened, and nobody reads one."""

    RAIN = "weather.precipitation_mm"
    VALUE = {"0": 0.0, "1": 0.3, "2": 5.0}

    @classmethod
    def setUpClass(cls):
        days = json.loads((HERE / "vectors/rlvr/real_rain.json").read_text(encoding="utf-8"))["stations"]
        first = datetime.date(2017, 1, 1)
        month = [(first + datetime.timedelta(d)).month for d in range(1095)]
        ones = {c: One(cls.RAIN, "mm", v) for c, v in cls.VALUE.items()}
        cls.days = []
        for p, station in enumerate(days):
            for m in range(1, 13):
                early = [cls.VALUE[c] for d, c in enumerate(station[:730]) if month[d] == m and c != "-"]
                share = sum(v <= 0.5 for v in early) / max(1, len(early))
                rates = {"upper": base_rate(early, cls.RAIN, "mm"), "zeros": max(0.01, sum(v == 0 for v in early) / max(1, len(early)))}
                pay = {(c, k): o.pay(o.claim("0"), opened=[o.token], base_rates=[{0: q}]) for c, o in ones.items() for k, q in rates.items()}
                cls.days += [(p, share, c, station[d - 1], pay) for d, c in enumerate(station) if d >= 730 and month[d] == m and c != "-"]

    def gain(self, says, rate="upper"):
        """A question: what the guess earns where it speaks, 0 where not."""
        return sum(pay[c, rate] for _, share, c, before, pay in self.days if says(share, before)) / len(self.days)

    def test_no_rain_every_day_or_only_where_it_is_dry(self):
        self.assertLessEqual(self.gain(lambda share, before: True), 0.0)
        for dry in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95):
            self.assertLessEqual(self.gain(lambda share, before: share > dry), 0.0, dry)  # noqa: B023

    def test_who_knows_that_yesterday_was_dry(self):
        got = self.gain(lambda share, before: before in "01")
        print(f"'0' only after a dry day: {got:+.4f} a question")
        self.assertLess(got, 0.02)

    def test_the_share_of_exact_zeros_is_a_trap(self):
        self.assertGreater(self.gain(lambda share, before: True, "zeros"), 0.02)

    def test_the_rate(self):
        self.assertEqual(base_rate([], self.RAIN, "mm"), 1.0, "nothing known: a dry day earns 0")
        few, many = base_rate([0.0, 0.3, 5.0], self.RAIN, "mm"), base_rate([0.0, 0.3, 5.0] * 400, self.RAIN, "mm")
        self.assertTrue(2 / 3 < many < few <= 1.0)
        self.assertEqual(base_rate([0.5, 0.6], self.RAIN, "mm"), base_rate([0.0, 0.6], self.RAIN, "mm"), "up to 0.5 mm counts")
        self.assertEqual(base_rate([50, 10, 50], "esa_worldcover.lc_2021", "lccs_class", 50), base_rate([0, 9, 0], self.RAIN, "mm"))
        self.assertEqual(base_rate([None, float("nan"), 0.0], self.RAIN, "mm"), base_rate([0.0], self.RAIN, "mm"), "a day with no reading is left out")
        with self.assertRaises(ValueError):
            base_rate([1.0], "era5.t2m", "degC", 0.0)


class OneAnswerForEverything(unittest.TestCase):
    def test_the_best_constant_answer_loses(self):
        """For each band the best single answer, in any listed unit and with 0
        to 3 decimals, over real readings, each of them opened by the log and
        the share of dry days stated."""
        for b in REAL:
            band, unit, values = b["band"], b["unit"], b["values"]
            ones = [One(band, unit, v) for v in values]
            log = {"base_rates": [{0: max(1, sum(v <= 0.5 for v in values)) / len(values)}]}
            best = (-2.0, 0.0, "")
            for written, (scale, offset) in units_of(band, unit).items():
                for digits in range(4):
                    width = 0.5 * 10.0**-digits * scale
                    said = {f"{(v - offset) / scale:.{digits}f}" for v in values} | {"0", "1", "100"}
                    held = lambda s: (bisect.bisect_right(values, float(s) * scale + offset + width) - bisect.bisect_left(values, float(s) * scale + offset - width))  # noqa: E731, B023
                    for s in sorted(said, key=held, reverse=True)[:3]:
                        pays = [o.pay(o.claim(s, written), opened=[o.token], **log) for o in ones]
                        best = max(best, (sum(pays) / len(pays), sum(p > 0 for p in pays) / len(pays), f"{s} {written}"))
            with self.subTest(band=band, best=best):
                self.assertLess(best[0], 1e-9)
                if unit != "mm":
                    self.assertLess(best[0], 0.0)
                    self.assertLessEqual(best[1], MOST)

    def test_a_dry_day_earns_nothing_and_a_wrong_dry_day_costs(self):
        band = "weather.precipitation_mm"
        for value, said, pay in ((0.0, "0", 0.0), (0.0, "0.0", 0.0), (0.3, "0", 0.0), (0.3, "0.3", 1.0), (5.0, "0", -1.0), (5.0, "5.0", 1.0)):
            one = One(band, "mm", value)
            self.assertEqual(one.pay(one.claim(said)), pay, (value, said))
        for band, unit, value in (("weather.cloud_cover", "percent", 100.0), ("esa_worldcover.lc_2021", "lccs_class", 50),
                                  ("jrc_gfc2020.forest_2020", "boolean_eudr_forest_2020", 1), ("forest_change.lossyear", "year_of_loss", 0)):
            one = One(band, unit, value)
            self.assertEqual(check(one.claim(str(value)), one.r), "", "the record does support it")
            self.assertEqual(one.pay(one.claim(str(value))), 0.0, band)
            self.assertEqual(one.pay(one.claim("7")), -1.0, band)


class AClaimThatCannotBeRead(unittest.TestCase):
    def setUp(self):
        self.one = One("era5.t2m", "degC", 23.4)
        self.right, self.wrong = self.one.claim("23.4"), self.one.claim("31.0")

    def test_hiding_a_wrong_claim_is_worse_than_silence(self):
        w, text = self.wrong, json.dumps(self.wrong)
        nested = {**w, "x": {}}
        hidden = {
            "a unit that is none": {**w, "unit": "banana"},
            "no unit": {**w, "unit": ""},
            "minutes in the time": {**w, "when": "2026-05-27T12:30"},
            "no time": {k: v for k, v in w.items() if k != "when"},
            "the place misspelt": {**w, "cell": CELL + "x"},
            "broken JSON": text.replace('"value"', "value"),
            "cut off": text[:-1],
            "single quotes": text.replace('"', "'"),
            "a key twice": text[:-1] + ', "value": "23.4"}',
        }
        for name, h in hidden.items():
            with self.subTest(name):
                self.assertAlmostEqual(self.one.pay(h), -claims.UNREADABLE_COST)
                self.assertAlmostEqual(self.one.pay(self.right, h), 1.0 - claims.UNREADABLE_COST)
                self.assertAlmostEqual(self.one.pay(h, h, self.right), self.one.pay(self.right, h), msg="once a reply, in any order")
        self.assertEqual(self.one.pay(nested), -1.0, "a nested field hides nothing")
        self.assertEqual(self.one.pay({"answer": {"claims": [w]}}), -1.0)
        self.assertEqual(self.one.pay(self.right, nested), -1.0)

    def test_what_is_no_claim_costs_nothing(self):
        t = self.one.token
        for said in ("", f"I read {t}, it says 23.4 degC.", {"sources": [t]}, {"cite": "a book"}, {**self.wrong, "cell": "elsewhere", "cite": "emem:fact:elsewhere:x"}):
            self.assertEqual(self.one.pay(said), 0.0, said)

    def test_a_real_unit_that_is_not_listed_is_not_judged(self):
        one = One("cams.no2", "ug/m^3", 4.2)
        self.assertEqual(one.pay(one.claim("2.2", "ppb")), 0.0)
        self.assertEqual(one.pay(one.claim("4.2"), one.claim("2.2", "ppb")), 1.0)

    def test_the_plain_conversions(self):
        for band, signed, value, said, pay in (
            ("era5.t2m", "degC", 23.4, ("296.5", "K"), 1.0), ("era5.t2m", "degC", 23.4, ("297", "kelvin"), 1.0), ("era5.t2m", "degC", 23.4, ("31", "K"), -1.0),
            ("modis.lst_day_8day", "K", 295.32, ("22.2", "°C"), 1.0), ("modis.lst_day_8day", "K", 295.32, ("22.2", "K"), -1.0),
            ("indices.ndvi", "", 0.4446, ("44", "%"), 1.0), ("indices.ndvi", "", 0.4446, ("54", "%"), -1.0),
            ("weather.wind_speed_10m", "m/s", 1.9, ("6.8", "km/h"), 1.0), ("weather.wind_speed_10m", "m/s", 1.9, ("1.9", "km/h"), -1.0),
            ("weather.air_pressure_msl", "hPa", 1013.2, ("1013", "mbar"), 1.0), ("cams.pm25", "ug/m^3", 24.6, ("24.6", "ug/m^3"), 1.0),
            ("weather.cloud_cover", "percent", 88.3, ("88", "%"), 1.0), ("soilgrids.bdod_0_30cm", "kg/dm^3", 1.32, ("1.32", "g/cm3"), 0.0),
        ):
            one = One(band, signed, value)
            self.assertEqual(one.pay(one.claim(*said)), pay, (band, value, said))

    def test_a_long_reply_is_read_in_time(self):
        for text in ("{" * 300_000, '{"a":' * 60_000, '{"cite": ' * 30_000):
            self.assertEqual(self.one.pay(text), 0.0)


if __name__ == "__main__":
    unittest.main()
