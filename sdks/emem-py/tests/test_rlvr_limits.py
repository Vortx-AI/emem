"""The proposed `rlvr_reward@4`: every number held to limits the task names.

`proofs/tables/reward_limits.json` holds exact answers that Lean wrote from
the definitions it proved. `vectors/rlvr/golden_limits.json` holds the bits
that Rust (`crates/emem-rlvr/tests/golden_limits.rs`) and this port must both
give. To rewrite it after a deliberate change:
`EMEM_RLVR_WRITE_GOLDEN=1 python -m pytest tests/test_rlvr_limits.py`, then
copy it to `crates/emem-rlvr/tests/vectors/`.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import os
import pathlib
import random
from fractions import Fraction

import pytest

pytest.importorskip("blake3", reason="requires the `signing` extra")

from ememdev.rlvr import score  # noqa: E402
from ememdev.rlvr.score import Forecast  # noqa: E402
from ememdev.rlvr.task import Form, Reference, Resolution, RewardRule, Task, TaskError  # noqa: E402

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[2]
GOLDEN = HERE / "vectors" / "rlvr" / "golden_limits.json"
THREE, SEVEN = [0.1, 0.5, 0.9], [0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95]
Q = Forecast.quantiles


def a_task(band, levels, limits, scale, floor=None):
    target = 1_796_472_000  # 2026-12-05T12:00:00Z
    if floor is None:
        floor = -score.top(levels, limits, scale)
    return Task(
        v=2,
        deck="",
        cell="defi.zb64a.cAzU.zfa27",
        band=band,
        reader="cds_era5_timeseries@1",
        window=(target - 1_800, target + 1_800),
        resolution=Resolution.nearest(target),
        lock=target - 1_800 - 72 * 3_600,
        form=Form.quantiles(levels),
        reference=Reference.climatology(10, 7),
        scale=scale,
        reward=RewardRule("rlvr_reward@4", floor, tuple(limits)),
    )


def tasks():
    return [
        a_task("era5.t2m_grid", SEVEN, (-100.0, 70.0), 1.26, -135.0),
        a_task("sentinel1_raw", THREE, (-60.0, 40.0), 1.4, -72.0),
        a_task("indices.nbr", [0.2, 0.5, 0.9], (-1.0, 1.0), 0.06, -40.0),
        a_task("indices.nbr", [0.1, 0.5, 0.8], (-1.0, 1.0), 0.06, -40.0),
    ]


def cases():
    heat, radar, uneven, low = tasks()
    clim = Q([-14.2, -13.3, -10.75, -6.5, -2.25, 0.3, 1.15])
    db, burn = Q([-14.0, -11.5, -9.0]), Q([0.1, 0.3, 0.6])
    return [
        ("inside the limits", heat, Q([-1.5, -0.8, 0.4, 1.6, 2.9, 4.0, 4.7]), clim, 2.15),
        ("the greatest pay: all on one limit, the reference on the other", heat, Q([70.0] * 7), Q([-100.0] * 7), 70.0),
        ("the least pay", heat, Q([-100.0] * 7), Q([70.0] * 7), 70.0),
        ("quantiles that decrease are sorted, then scored", heat, Q([4.7, 4.0, 2.9, 1.6, 0.4, -0.8, -1.5]), clim, 2.15),
        ("a forecast wholly beyond the upper limit", heat, Q([80.0, 81.0, 82.0, 83.0, 84.0, 1e9, 1e300]), clim, 2.15),
        ("an outcome beyond the upper limit", heat, Q([60.0, 62.0, 64.0, 66.0, 68.0, 72.0, 75.0]), clim, 71.5),
        ("a reference wholly beyond", heat, Q([-1.5, -0.8, 0.4, 1.6, 2.9, 4.0, 4.7]), Q([-300.0] * 7), 2.15),
        ("the reference copied", heat, clim, clim, 2.15),
        ("abstain", heat, Forecast.abstain(), clim, 2.15),
        ("void", heat, clim, clim, None),
        ("three quantiles for seven levels", heat, Q([0.0, 1.0, 2.0]), clim, 2.15),
        ("a probability", heat, Forecast.probability(0.5), clim, 2.15),
        ("radar", radar, Q([-16.0, -12.25, -8.5]), db, -11.75),
        ("radar below the lower limit", radar, Q([-70.0, -65.0, -20.0]), db, -66.0),
        ("levels that do not pair", uneven, Q([-0.25, 0.125, 0.7]), burn, -0.4),
        ("the least pay of levels with a mean under 0.5", low, Q([1.0] * 3), Q([-1.0] * 3), -1.0),
    ]


def golden():
    return {
        "note": "rlvr_reward@4, proposed: every number held to the task's limits. Rust and Python must both give these bits.",
        "tasks": [
            {"task": t.to_value(), "cid": t.cid(), "cbor_hex": t.canonical_cbor().hex(), "top": score.top(t.form.levels, t.reward.limits, t.scale)}
            for t in tasks()
        ],
        "cases": [
            {
                "case": what,
                "task_cid": t.cid(),
                "forecast": f.to_value(),
                "reference": r.to_value(),
                "outcome": y,
                "scored": score.reward(t, f, r, y).to_value(),
            }
            for what, t, f, r, y in cases()
        ],
    }


def test_the_golden_file():
    text = json.dumps(golden(), indent=1) + "\n"
    if os.environ.get("EMEM_RLVR_WRITE_GOLDEN"):
        GOLDEN.write_text(text, "utf-8")
    assert GOLDEN.read_text("utf-8") == text
    twin = ROOT / "crates/emem-rlvr/tests/vectors/golden_limits.json"
    if twin.exists():
        assert twin.read_text("utf-8") == text
    for t in tasks():
        assert Task.from_json(t.to_json()) == t


def test_the_code_gives_what_lean_proved():
    table = ROOT / "proofs/tables/reward_limits.json"
    if not table.exists():
        pytest.skip("no proofs beside this copy of the SDK")
    rows = json.loads(table.read_text("utf-8"))
    assert len(rows) == 300
    for r in rows:
        fr = {k: [Fraction(x) for x in v] if isinstance(v, list) else Fraction(v) for k, v in r.items() if k != "band"}
        levels, limits = [float(x) for x in fr["levels"]], tuple(float(x) for x in fr["limits"])
        scale, exact = float(fr["scale"]), float(fr["top"])
        assert abs(score.top(levels, limits, scale) - exact) < 1e-12
        t = a_task(r["band"], levels, limits, scale)
        got = score.reward(t, Q(float(x) for x in fr["forecast"]), Q(float(x) for x in fr["reference"]), float(fr["outcome"]))
        for have, want in ((got.reward, fr["reward"]), (got.score, fr["score"]), (got.reference_score, fr["reference_score"])):
            assert abs(Fraction(have) - want) < Fraction(1, 10**12), r


def exact(t, f, r, y):
    lo, hi = (Fraction(x) for x in t.reward.limits)

    def s(values):
        total = Fraction(0)
        for tau, q in zip(map(Fraction, t.form.levels), values):
            a, b = (max(lo, min(hi, Fraction(x))) for x in (q, y))
            total += tau * (b - a) if b >= a else (1 - tau) * (a - b)
        return 2 * total / len(t.form.levels)

    return (s(r) - s(f)) / Fraction(t.scale)


def test_one_float_reward_is_within_1e12_of_the_exact_one():
    rng, worst = random.Random(4), Fraction(0)
    many = [k / 20 for k in range(1, 20)]
    for t in [*tasks(), a_task("x", many, (-90.0, 60.0), 1.0)]:
        lo, hi = t.reward.limits
        near = [lo, hi, lo - 1.0, hi + 1.0]
        for _ in range(500):
            draw = lambda: rng.choice(near) if rng.random() < 0.3 else rng.uniform(lo, hi)  # noqa: E731
            f, r, y = [draw() for _ in t.form.levels], [draw() for _ in t.form.levels], draw()
            got = Fraction(score.reward(t, Q(f), Q(r), y).reward)
            worst = max(worst, abs(got - exact(t, sorted(f), sorted(r), y)))
    assert worst < Fraction(1, 10**12)


def test_inside_the_limits_it_is_the_plain_pay_bit_for_bit():
    rng = random.Random(5)
    for t in tasks():
        lo, hi = t.reward.limits
        plain = dataclasses.replace(t, reward=RewardRule("rlvr_reward@3", -1e9))
        for _ in range(300):
            f, r = (sorted(rng.uniform(lo, hi) for _ in t.form.levels) for _ in "fr")
            y = rng.uniform(lo, hi)
            assert score.reward(t, Q(f), Q(r), y) == score.reward(plain, Q(f), Q(r), y)


def test_honest_earns_the_most_and_sorting_never_costs():
    # Outcomes -30, 10 and 90 with chances 0.3, 0.5 and 0.2: the last is beyond the limit.
    world = [(Fraction(3, 10), -30.0), (Fraction(1, 2), 10.0), (Fraction(1, 5), 90.0)]
    t = a_task("x", [0.25, 0.5, 0.75], (-50.0, 50.0), 1.0)
    mean = lambda f: sum(p * exact(t, f, [0.0, 5.0, 20.0], y) for p, y in world)  # noqa: E731
    honest = mean([-30.0, 10.0, 10.0])
    for f in itertools.product([-60.0, -30.0, 0.0, 10.0, 20.0, 50.0, 90.0], repeat=3):
        assert mean(f) <= honest
        assert mean(f) <= mean(sorted(f))
    crossed = [q for q in itertools.permutations([-30.0, 10.0, 60.0])]
    assert len({score.reward(t, Q(q), Q([0.0, 5.0, 20.0]), 10.0).reward for q in crossed}) == 1


def test_no_live_path_takes_it_and_a_bad_rule_is_refused():
    t = tasks()[0]
    score.check_limits(t)
    with pytest.raises(TaskError):
        t.validate()
    bad = [
        RewardRule("rlvr_reward@4", -135.0),
        RewardRule("rlvr_reward@4", -134.0, (-100.0, 70.0)),
        RewardRule("rlvr_reward@4", -135.0, (70.0, -100.0)),
        RewardRule("rlvr_reward@4", -135.0, (70.0, 70.0)),
        RewardRule("rlvr_reward@4", -135.0, (float("nan"), 70.0)),
        RewardRule("rlvr_reward@4", float("-inf"), (-100.0, 70.0)),
        RewardRule("rlvr_reward@3", -135.0, (-100.0, 70.0)),
    ]
    for rule in bad:
        with pytest.raises(TaskError):
            score.check_limits(dataclasses.replace(t, reward=rule))
        if rule.recipe == "rlvr_reward@3":
            with pytest.raises(TaskError):
                dataclasses.replace(t, reward=rule).validate()
    chance = dataclasses.replace(t, form=Form.probability("ge", 0.4))
    with pytest.raises(TaskError):
        score.check_limits(chance)


def test_a_rule_without_limits_keeps_its_bytes():
    old = {"recipe": "rlvr_reward@3", "floor": -10.0}
    assert RewardRule.from_value(old).to_value() == old
    assert RewardRule.from_value(["rlvr_reward@3", -10.0]).to_value() == old


def test_the_proposal_names_the_proof_that_is_here():
    import hashlib

    f = ROOT / "docs/registry-proposals/next-reward-limits.json"
    if not f.exists():
        pytest.skip("no proposal beside this copy of the SDK")
    (entry,) = json.loads(f.read_text("utf-8"))["algorithms-v0.json"]["add"]
    lean = (ROOT / entry["proof"]["file"]).read_bytes()
    assert entry["proof"]["sha256"] == hashlib.sha256(lean).hexdigest()
    for name in entry["proof"]["theorems"]:
        assert f"theorem {name} ".encode() in lean
    assert b"sorry" not in lean
