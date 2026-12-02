"""Does the Python port reproduce every version 2 value the Rust crate wrote?

`vectors/rlvr/golden_v2.json` is written by
`crates/emem-rlvr/tests/golden_v2.rs`: `rlvr_reward@2` (a floor, no upper
clip), seven quantile levels and the ensemble form scored by the CRPS of
its members.
Floats are compared with `==`, CBOR and hashes byte for byte.
"""

from __future__ import annotations

import json
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the RLVR golden vectors would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires the `signing` extra")

from ememdev.rlvr import baseline, score  # noqa: E402
from ememdev.rlvr.deck import Deck  # noqa: E402
from ememdev.rlvr.residual import pit_rule, residual  # noqa: E402
from ememdev.rlvr.score import Forecast, Scored  # noqa: E402
from ememdev.rlvr.task import Reading, Task, TaskError  # noqa: E402

GOLDEN = json.loads(
    (pathlib.Path(__file__).parent / "vectors" / "rlvr" / "golden_v2.json").read_text()
)


def _task(cid: str) -> Task:
    for t in GOLDEN["tasks"]:
        if t["cid"] == cid:
            return Task.from_value(t["task"])
    raise KeyError(cid)


def _scored(v) -> Scored:
    return Scored(
        v["status"],
        score=v.get("score"),
        reference_score=v.get("reference_score"),
        reward=v.get("reward"),
        why=v.get("why"),
    )


def test_v2_tasks_have_the_same_bytes_and_cids():
    for t in GOLDEN["tasks"]:
        task = Task.from_value(t["task"])
        task.validate()
        assert task.v == 2
        assert task.reward is not None and task.reward.recipe == "rlvr_reward@2"
        assert task.canonical_cbor().hex() == t["cbor_hex"]
        assert task.cid() == t["cid"]
        assert task.to_value() == t["task"]


def test_a_v2_task_without_its_rule_is_refused():
    t = Task.from_value(GOLDEN["tasks"][0]["task"])
    from dataclasses import replace

    with pytest.raises(TaskError.Reward):
        replace(t, reward=None).validate()
    with pytest.raises(TaskError.Reward):
        replace(t, v=1).validate()


def test_references_match():
    for r in GOLDEN["references"]:
        task = _task(r["task_cid"])
        history = [Reading(h["valid"], h["value"]) for h in r["history"]]
        got = baseline.reference(task, history)
        assert got is not None and got.to_value() == r["reference"]


def test_rewards_raw_rewards_bounds_and_residuals_match():
    for c in GOLDEN["rewards"]:
        task = _task(c["task_cid"])
        f = Forecast.from_value(c["forecast"])
        ref = Forecast.from_value(c["reference"])
        s = score.reward(task, f, ref, c["outcome"])
        assert s.to_value() == c["scored"], c["case"]
        assert score.raw_reward(task, s) == c["raw_reward"], c["case"]
        assert score.bound(task, s) == c["bound"], c["case"]
        assert pit_rule(task.form) == c["pit_rule"], c["case"]
        want = c["residual"]
        got = None if c["outcome"] is None else residual(task, f, c["outcome"])
        if want is None:
            assert got is None, c["case"]
        else:
            v = got.to_value()
            assert v["residual"] == want["residual"], c["case"]
            assert v["median"] == want["median"], c["case"]
            assert v["pit"] == want["pit"], c["case"]
            assert v["pit_range"] == want["pit_range"], c["case"]
            assert v["pit_rule"] == c["pit_rule"], c["case"]


def test_the_floor_is_what_malformed_and_unrevealed_earn():
    task = _task(GOLDEN["tasks"][0]["cid"])
    assert score.floor(task) == -10.0
    assert score.unrevealed_for(task).to_value() == GOLDEN["unrevealed"]
    for c in GOLDEN["rewards"]:
        if c["scored"]["status"] == "malformed":
            assert c["scored"]["reward"] == -10.0
    assert score.skill([_scored(c["scored"]) for c in GOLDEN["rewards"]]) == GOLDEN["skill"]


def test_ensemble_crps_matches():
    for c in GOLDEN["ensemble_crps"]:
        assert score.ensemble_crps(c["members"], c["outcome"]) == c["ensemble_crps"]


def test_members_at_the_ends_earn_no_more_than_an_honest_ensemble():
    # The fair CRPS scored [-1000, 1000] 0 at any outcome between: the
    # largest reward on every task. The CRPS of the members does not.
    task = _task(GOLDEN["tasks"][1]["cid"])
    ref = Forecast.ensemble([3.0 * v for v in (-2.0, -1.0, 0.0, 1.0, 2.0)])
    honest = Forecast.ensemble([-1.3, -0.5, 0.0, 0.5, 1.3])
    ends = Forecast.ensemble([-1000.0, -0.5, 0.0, 0.5, 1000.0])
    for y in (-2.0, -0.4, 0.0, 0.7, 1.9):
        assert score.reward(task, ends, ref, y).reward <= score.reward(task, honest, ref, y).reward
        assert score.reward(task, ends, ref, y).reward == score.floor(task)
    bad = Forecast.ensemble([-1e308, -0.5, 0.0, 0.5, 1e308])
    assert score.malformed(task, bad) == "a member beyond 1e9 in magnitude"


def test_the_v2_deck_issues_the_same_tasks():
    d = GOLDEN["deck"]
    deck = Deck.from_value(d["deck"])
    assert deck.to_value() == d["deck"]
    assert deck.cid() == d["cid"]
    got = [{"cell": t.cell, "cid": t.cid(), "v": t.v} for t in deck.tasks_for_day(d["day"])]
    assert got == d["tasks"]
