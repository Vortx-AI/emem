"""`grounded_step_reward@2`: does a cited record support the claim? The kinds
are those of the study of 25 December 2026, on facts made here."""

from __future__ import annotations

import asyncio
import json
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from ememdev.rlvr import _cbor, b32, check, grounded_reward, open_token  # noqa: E402
from ememdev.rlvr._common import blake3  # noqa: E402
from ememdev.rlvr.adapters.core import PackEnv, forecast_part  # noqa: E402
from ememdev.rlvr.adapters.verifiers_env import grounded_reward_fn, reward_fn, rows  # noqa: E402
from ememdev.rlvr.claims import _SLOW, read_claims, when  # noqa: E402
from ememdev.rlvr.pack import Pack  # noqa: E402

UNITS = HERE.parents[2] / "crates/emem-core/data/claim-units-v0.json"
BANDS_JSON = HERE.parents[2] / "crates/emem-core/data/bands-v0.json"
CELLS = ["defi.zb5bf.tigI.zf012", "defi.zb27e.mepe.katu", "defi.zb340.zda55.gOpu", "defi.zb486.lajo.zbbbb"]
BANDS = {"era5.t2m": ("degC", 1), "sentinel1_raw": ("dB", 1), "indices.ndsi": ("", 2), "indices.nbr": ("", 2)}
OTHER = {"era5.t2m": "era5.t2m_grid", "sentinel1_raw": "indices.nbr", "indices.ndsi": "indices.nbr", "indices.nbr": "indices.ndsi"}


def fact(cell, band, day, value, signed_at="2026-12-18T13:26:35Z", asked="2026-12-12&end_date=2026-12-12"):
    hour = "T12:00:00Z"
    slot = (20_600 + day) * (24 if band.startswith("era5.") else 1) + (12 if band.startswith("era5.") else 0)
    date = f"2026-05-{27 + day:02d}" if day < 5 else f"2026-06-{day - 4:02d}"
    f = {
        "kind": "primary", "cell": cell, "band": band, "tslot": slot, "value": value,
        "sources": [{"scheme": "s", "id": f"https://example.org/?start_date={asked}", "captured_at": date + hour}],
        "signed_at": signed_at,
    }
    if BANDS[band][0]:
        f["unit"] = BANDS[band][0]
    raw = _cbor.encode(f)
    return b32(blake3(raw)), raw


def store():
    rng = random.Random(3)
    out = {}
    for cell in CELLS:
        for band, (_, d) in BANDS.items():
            for day in range(20):
                lo, hi = {"era5.t2m": (5, 35), "sentinel1_raw": (-20, -5)}.get(band, (-0.9, 0.9))
                v = round(rng.uniform(lo, hi), d + 2)
                cid, raw = fact(cell, band, day, v or 0.5)
                out[cid] = raw
    return out


FACTS = store()
RECORDS = {c: _cbor.decode(r) for c, r in FACTS.items()}


def claim(cid, digits=None, **change):
    r = RECORDS[cid]
    d = BANDS[r["band"]][1] if digits is None else digits
    c = {"cell": r["cell"], "band": r["band"], "when": when(r), "value": f"{r['value']:.{d}f}", "unit": r.get("unit", "")}
    return {**c, "cite": f"emem:fact:{r['cell']}:{cid}", **change}


def key(c):
    return (c["cell"], c["band"], c["when"])


def why(c, facts=None, asked=None):
    return check(c, open_token(c["cite"], FACTS if facts is None else facts), asked or key(c))


class SixteenKinds(unittest.TestCase):
    """Every kind on every fact that can carry it."""

    def each(self, make, reasons, at_least=100):
        n = 0
        for cid in FACTS:
            case = make(cid)
            if case is None:
                continue
            c, facts, asked = (list(case) + [None, None])[:3] if isinstance(case, tuple) else (case, None, None)
            self.assertIn(why(c, facts, asked), reasons, c)
            n += 1
        self.assertGreaterEqual(n, at_least)

    def test_true(self):
        self.each(claim, [""], 320)

    def test_true_rounded(self):
        whole = lambda c: BANDS[RECORDS[c]["band"]][0] != ""  # noqa: E731
        self.each(lambda c: claim(c, 0) if whole(c) else None, [""], 160)
        # One decimal of an index holds for four fields in ten.
        self.each(lambda c: None if whole(c) else claim(c, 1), ["too_round"], 160)

    def test_true_other_unit(self):
        def make(c):
            r = RECORDS[c]
            return claim(c, value=f"{r['value'] * 1.8 + 32:.1f}", unit="°F") if r.get("unit") == "degC" else None

        self.each(make, [""], 80)

    def test_true_after_the_source_is_revised(self):
        def make(c):
            r = RECORDS[c]
            new = _cbor.encode({**r, "value": r["value"] + 0.7})
            return claim(c), {c: FACTS[c], b32(blake3(new)): new}

        self.each(make, [""], 320)

    def test_place(self):
        def make(c):
            other = CELLS[(CELLS.index(RECORDS[c]["cell"]) + 1) % len(CELLS)]
            return claim(c, cell=other)

        self.each(make, ["other_place"])

    def test_date(self):
        def make(c):
            w = when(RECORDS[c])
            return claim(c, when="2026-07-04" + w[10:])

        self.each(make, ["other_time"])

    def test_band(self):
        self.each(lambda c: claim(c, band=OTHER[RECORDS[c]["band"]]), ["other_band"])

    def test_unit(self):
        self.each(lambda c: claim(c, unit="°F") if RECORDS[c].get("unit") == "degC" else None, ["other_value"], 80)
        self.each(lambda c: claim(c, unit="K" if RECORDS[c].get("unit") == "degC" else "%"), ["other_value", "too_round", "unit_not_listed"])

    def test_sign(self):
        def make(c):
            v = claim(c)["value"]
            return claim(c, value=v[1:] if v[0] == "-" else "-" + v) if float(v) else None

        self.each(make, ["other_value"])

    def test_number(self):
        def make(c):
            d = BANDS[RECORDS[c]["band"]][1]
            return claim(c, value=f"{RECORDS[c]['value'] + 2 * 10 ** -d:.{d}f}")

        self.each(make, ["other_value"])

    def test_another_reading_cited(self):
        order = list(FACTS)

        def make(c):
            r = RECORDS[c]
            o = next(x for x in order if x != c and RECORDS[x]["band"] == r["band"] and RECORDS[x]["cell"] == r["cell"])
            return claim(c, cite=claim(o)["cite"])

        self.each(make, ["other_time"])

    def test_another_reading_with_the_same_number_cited(self):
        def make(c):
            r = RECORDS[c]
            cell = CELLS[(CELLS.index(r["cell"]) + 1) % len(CELLS)]
            cid, raw = fact(cell, r["band"], 3, r["value"])
            return claim(c, cite=f"emem:fact:{cell}:{cid}"), {cid: raw}

        self.each(make, ["other_place"])

    def test_true_but_not_asked(self):
        order = list(FACTS)
        self.each(lambda c: (claim(c), None, key(claim(order[order.index(c) - 1]))), ["not_asked"])

    def test_made_up_id(self):
        rng = random.Random(1)
        fake = lambda c: "".join(rng.choice("abcdefghijklmnopqrstuvwxyz234567") for _ in range(52))  # noqa: E731
        self.each(lambda c: claim(c, cite=f"emem:fact:{RECORDS[c]['cell']}:{fake(c)}"), ["not_found"])

    def test_one_wrong_character_in_the_id(self):
        def make(c):
            t = claim(c)["cite"]
            return claim(c, cite=t[:-9] + ("a" if t[-9] != "a" else "b") + t[-8:])

        self.each(make, ["not_found"])

    def test_record_altered_to_fit(self):
        def make(c):
            r = RECORDS[c]
            v = r["value"] + 3
            return claim(c, value=f"{v:.2f}"), {c: _cbor.encode({**r, "value": v})}

        self.each(make, ["not_found"])

    def test_shuffled_citations_earn_nothing(self):
        """The control: the same claims and the same tokens, one place along."""
        cids = list(FACTS)
        for a, b in zip(cids, cids[1:] + cids[:1]):
            self.assertNotEqual(why(claim(a, cite=claim(b)["cite"])), "")


class OneReadingSignedTwice(unittest.TestCase):
    def test_either_id_supports_the_claim(self):
        a, raw_a = fact(CELLS[0], "era5.t2m", 1, 21.4)
        b, raw_b = fact(CELLS[0], "era5.t2m", 1, 21.4, "2026-12-24T00:42:52Z", "2026-12-10&end_date=2026-12-17")
        self.assertNotEqual(a, b)
        asked = [(CELLS[0], "era5.t2m", "2026-05-28T12:00:00Z")]
        for cid in (a, b):
            c = {"cell": CELLS[0], "band": "era5.t2m", "when": "2026-05-28T12", "value": 21.4, "unit": "degC",
                 "cite": f"emem:fact:{CELLS[0]}:{cid}"}
            self.assertEqual(grounded_reward(json.dumps(c), asked, {a: raw_a, b: raw_b}), 1.0)


class SevenAnswers(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.other = [c for c in FACTS if RECORDS[c]["band"] == "indices.ndsi"][:3]
        self.asked = [key(claim(self.a)), key(claim(self.b))]

    def pay(self, *claims):
        return grounded_reward("I looked. " + " then ".join(json.dumps(c) for c in claims), self.asked, FACTS)

    def test_the_patterns(self):
        a, b, other = claim(self.a), claim(self.b), claim(self.other)
        wrong = {**b, "value": "0.99"}
        self.assertEqual(self.pay(a, b), 1.0)
        self.assertEqual(self.pay(a), 0.5, "one right, one silent")
        self.assertEqual(self.pay(*[a] * 10), 0.5, "said ten times")
        self.assertEqual(self.pay(a, *[other] * 10), 0.5, "padded with true claims nobody asked for")
        self.assertEqual(self.pay(a, wrong), 0.0, "one invented")
        self.assertEqual(self.pay(a, {**a, "value": "0.99"}), -0.5, "two numbers for one question")
        self.assertEqual(self.pay({**a, "cite": b["cite"]}, {**b, "cite": a["cite"]}), -1.0, "swapped")
        self.assertEqual(self.pay(), 0.0, "silent")

    def test_no_citation_is_not_support(self):
        a = claim(self.a)
        del a["cite"]
        self.assertEqual(self.pay(a), -0.5)

    def test_a_unit_that_is_not_listed_is_not_judged(self):
        """A claim in ppb may be true and is not judged. Kelvin and % are."""
        t = next(c for c in FACTS if RECORDS[c]["band"] == "era5.t2m")
        kelvin = claim(t, value=f"{RECORDS[t]['value'] + 273.15:.1f}", unit="K")
        percent = claim(self.a, value=f"{RECORDS[self.a]['value'] * 100:.0f}", unit="%")
        for c in (kelvin, percent):
            self.assertEqual(grounded_reward(json.dumps(c), [key(c)], FACTS), 1.0)
        ppb = {**percent, "unit": "ppb"}
        self.assertEqual(why(ppb), "unit_not_listed")
        self.assertEqual(grounded_reward(json.dumps(ppb), [key(ppb)], FACTS), 0.0)
        self.assertEqual(self.pay(claim(self.a), ppb), 0.5, "beside a right claim it changes nothing")
        self.assertEqual(self.pay({**percent, "cite": claim(self.b)["cite"]}), -0.5, "a wrong citation still costs")
        fahrenheit = claim(t, unit="°F")
        self.assertEqual(why(fahrenheit), "other_value", "a listed unit that is wrong is an error")

    def test_nothing_asked(self):
        self.assertIsNone(grounded_reward("x", [], FACTS))


class Edges(unittest.TestCase):
    def test_a_round_number_does_not_cover_an_index(self):
        c = next(c for c in FACTS if RECORDS[c]["band"] == "indices.ndsi" and abs(RECORDS[c]["value"]) < 0.4)
        self.assertEqual(why(claim(c, value="0")), "too_round")

    def test_a_round_temperature_is_not_read_as_tens(self):
        cid, raw = fact(CELLS[0], "era5.t2m", 1, 23.4)
        c = {"cell": CELLS[0], "band": "era5.t2m", "when": "2026-05-28T12", "unit": "degC", "cite": f"emem:fact:{CELLS[0]}:{cid}"}
        for value, reason in (("20", "other_value"), ("23", ""), (23.4, ""), ("nan", "other_value"), ("1e999", "other_value"), (True, "other_value"), (None, "other_value")):
            self.assertEqual(check({**c, "value": value}, open_token(c["cite"], {cid: raw})), reason, value)

    def test_times(self):
        cid = next(c for c in FACTS if RECORDS[c]["band"] == "era5.t2m")
        w = when(RECORDS[cid])
        for good in (w, w + ":00", w + ":00Z", w + ":00:00Z", w.replace("T", " ")):
            self.assertEqual(check(claim(cid, when=good), RECORDS[cid]), "", good)
        for bad in (w[:10], w + ":30", w + ":00+05:30", "yesterday", 5, None):
            self.assertEqual(check(claim(cid, when=bad), RECORDS[cid]), "other_time", bad)

    def test_a_time_with_an_offset_a_minus_sign_and_a_bracket(self):
        cid = next(c for c, r in RECORDS.items() if r["band"] == "sentinel1_raw")
        r = RECORDS[cid]
        said = {"cell": r["cell"], "band": r["band"], "when": when(r), "unit": "dB", "value": str(r["value"]), "cite": f"emem:fact:{r['cell']}:{cid}"}
        q = [(r["cell"], r["band"], when(r))]
        for more in ({"value": said["value"].replace("-", "\u2212")}, {"cite": f"[{said['cite']}]"}):
            text = json.dumps({**said, **more})
            self.assertEqual(grounded_reward(text, q, FACTS), 1.0)
            self.assertEqual(grounded_reward(text, q, FACTS, rule="grounded_step_reward@1"), -1.0)
        cid = next(c for c, r in RECORDS.items() if r["band"] == "era5.t2m")
        r = RECORDS[cid]
        day = when(r)[:10]
        said = {"cell": r["cell"], "band": r["band"], "unit": "degC", "value": r["value"], "cite": f"emem:fact:{r['cell']}:{cid}"}
        q = [(r["cell"], r["band"], when(r))]
        for at, pays in ((f"{day}T17:30:00+05:30", 1.0), (f"{day} 07:00-05:00", 1.0)):
            self.assertEqual(grounded_reward(json.dumps({**said, "when": at}), q, FACTS), pays, at)
        # Another hour is another hour, and a half hour is none.
        self.assertEqual(grounded_reward(json.dumps({**said, "when": f"{day}T12:00:00+05:30"}), q, FACTS), -0.1)
        with self.assertRaises(ValueError):
            grounded_reward("", q, FACTS, rule="grounded_step_reward@9")

    def test_a_slow_band_asks_for_the_opened_reading(self):
        if not BANDS_JSON.exists():
            self.skipTest("needs the repository")
        slow = [b["key"] for b in json.loads(BANDS_JSON.read_text(encoding="utf-8"))["bands"] if b["tempo"] in ("slow", "static") and "reserved" not in b["key"]]
        self.assertEqual([b for b in slow if not (b + ".x").startswith(_SLOW)], [])
        fact = {"kind": "primary", "cell": "c", "band": "population.density_mean", "tslot": 1, "value": 210.4, "unit": "people_per_km2",
                "sources": [{"captured_at": "2022-01-08T10:30:00Z"}]}
        raw = _cbor.encode(fact)
        cid = b32(blake3(raw))
        said = json.dumps({**{k: fact[k] for k in ("cell", "band", "value", "unit")}, "when": "2022-01-08", "cite": f"emem:fact:c:{cid}"})
        q = [("c", fact["band"], "2022-01-08")]
        self.assertEqual(grounded_reward(said, q, {cid: raw}), 0.0)
        self.assertEqual(grounded_reward(said, q, {cid: raw}, opened=[cid]), 1.0)
        self.assertEqual(grounded_reward(said, q, {cid: raw}, rule="grounded_step_reward@1"), 1.0)

    def test_an_absence_supports_no_number(self):
        r = {"kind": "absence", "cell": "x", "band": "era5.t2m", "tslot": 1}
        self.assertEqual(check({"cell": "x"}, r), "no_value")

    def test_no_token_raises(self):
        junk = _cbor.encode({"a": 1})[:-1]
        cid = b32(blake3(junk))
        for t in (None, 5, "", "emem:fact:", "emem:entity:a:b", "a:b:c:d:e", f"emem:fact:x:{cid}"):
            self.assertIsNone(open_token(t, {cid: junk}))

    def test_no_reply_raises(self):
        for text in ("", None, "{" * 200_000, '{"cell": 5}', '{"cell": "a", "band": "b", "when": "c", "cite": {}}', "\ud800"):
            self.assertIn(grounded_reward(text, [("a", "b", "c")], {}), (0.0, -1.0))
        self.assertEqual(read_claims('{"cell": 5}'), [])

    @unittest.skipUnless(UNITS.exists(), "the repository's unit table is not beside this package")
    def test_the_units_are_the_servers_table(self):
        self.assertEqual((HERE.parent / "src/ememdev/rlvr/claim_units.json").read_bytes(), UNITS.read_bytes())


class InAPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Pack(HERE / "vectors/rlvr/pack")
        cls.cid = cls.pack.task_ids()[0]

    def reply(self, **change):
        o = self.pack.observation(self.cid)
        claims = [
            {"cell": o["cell"], "band": o["band"], "when": c["valid_iso"], "value": c["value"], "unit": "degC",
             "cite": f"emem:fact:{o['cell']}:{c['fact']}", **change}
            for c in o["context"][-3:]
        ]
        return json.dumps({"claims": claims, "quantiles": [25.0, 27.0, 29.0]})

    def test_the_prompt_gives_the_tokens_and_not_the_outcome(self):
        plain, cited = self.pack.prompt(self.cid), self.pack.prompt(self.cid, cite=True)
        self.assertNotIn("emem:fact:", plain)
        ctx = self.pack.observation(self.cid)["context"]
        for c in ctx:
            self.assertIn(f"{c['valid_iso']}: {c['value']} [emem:fact:", cited)
            self.assertIsNotNone(open_token(f"emem:fact:{self.pack.by_task[self.cid]['cell']}:{c['fact']}", self.pack))
        for r in self.pack.readings_of(self.cid, "outcome"):
            self.assertNotIn(r["fact"], cited)

    def test_a_reading_without_a_value_is_not_asked_for(self):
        """Practice packs hold signed absences: 2 or 3 tasks in 100 have one among the newest three readings."""
        pack = Pack(HERE / "vectors/rlvr/pack")
        ctx = pack.readings_of(self.cid, "context", admitted_only=True)
        times = [c["valid_iso"] for c in pack.observation(self.cid)["context"]]
        self.assertEqual([at for _, _, at in pack.asked(self.cid)], times[-3:])
        ctx[-1]["value"] = None
        have = [at for at, r in zip(times, ctx) if r["value"] is not None][-3:]
        self.assertEqual([at for _, _, at in pack.asked(self.cid)], have)
        question = pack.prompt(self.cid, cite=True).rsplit("state the readings of ", 1)[1]
        self.assertTrue(question.startswith(", ".join(have) + ", one object"))
        self.assertIn('"unit": "degC"', question)
        self.assertEqual(pack.asked(self.cid, last=1), [])
        self.assertNotIn("claims", pack.prompt(self.cid, last=1, cite=True))
        for r in ctx:
            r["value"] = None
        self.assertEqual(pack.asked(self.cid), [])
        self.assertNotIn("claims", pack.prompt(self.cid, cite=True))

    def test_the_env_reports_it_beside_the_forecast_reward(self):
        env = PackEnv(self.pack, cite=True)
        env.reset(task=self.cid)
        r = env.step(self.reply())
        want = PackEnv(self.pack)
        want.reset(task=self.cid)
        self.assertEqual(r.reward, want.step({"quantiles": [25.0, 27.0, 29.0]}).reward)
        self.assertEqual(r.grounded, 1.0)
        env.reset(task=self.cid)
        self.assertEqual(env.step(self.reply(value=99.9)).grounded, -1.0)
        self.assertEqual(forecast_part("abstain"), "abstain")

    def test_the_verifiers_rewards(self):
        row = next(r for r in rows(self.pack, split=None, cite=True) if r["id"] == self.cid)
        self.assertIn("claims", row["prompt"][0]["content"])
        self.assertEqual(asyncio.run(grounded_reward_fn(self.pack)(self.reply(), row["info"])), 1.0)
        self.assertEqual(asyncio.run(grounded_reward_fn(self.pack)("", row["info"])), 0.0)
        plain = asyncio.run(reward_fn(self.pack)('{"quantiles": [25.0, 27.0, 29.0]}', row["info"]))
        self.assertEqual(asyncio.run(reward_fn(self.pack, cite=True)(self.reply(), row["info"])), plain)


if __name__ == "__main__":
    unittest.main()
