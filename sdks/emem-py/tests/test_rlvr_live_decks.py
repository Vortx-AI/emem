"""Every deck a node issues from today can be read, scored and checked.

`vectors/rlvr/live_decks.json` holds the `deck` object of each deck
`GET /v1/rlvr/decks` served on 23 December 2026, with its cid, and one task
of two of them as `GET /v1/rlvr/tasks` served it. ememdev 2.5.0 refused the
tasks of `era5-t2m-72h-v2` (they name `rlvr_reward@3`) and could not read a
satellite deck.
"""

from __future__ import annotations

import copy
import json
import pathlib

import pytest

pytest.importorskip("blake3")

from ememdev.rlvr import _cbor, evals, export, record  # noqa: E402
from ememdev.rlvr._common import b32, blake3  # noqa: E402
from ememdev.rlvr.baseline import reference  # noqa: E402
from ememdev.rlvr.deck import Deck, WindowDeck, read_deck  # noqa: E402
from ememdev.rlvr.score import Forecast, floor, recipe, reward  # noqa: E402
from ememdev.rlvr.task import Reading, Reference, Task, TaskError  # noqa: E402

V = json.loads((pathlib.Path(__file__).parent / "vectors" / "rlvr" / "live_decks.json").read_text())
DECKS = {d["name"]: d for d in V["decks"]}
TASKS = {t["deck"]: t for t in V["tasks"]}
DAY = 86_400


@pytest.mark.parametrize("name", sorted(DECKS))
def test_each_deck_reads_to_its_cid_and_issues_valid_tasks(name):
    d = read_deck(DECKS[name]["deck"])
    assert d.cid() == DECKS[name]["cid"]
    assert isinstance(d, WindowDeck if "window_days" in DECKS[name]["deck"] else Deck)
    ts = d.tasks_for_day(20_815)
    assert len(ts) == d.per_day
    for t in ts:
        t.validate()
        assert Task.from_value(t.to_value()).cid() == t.cid()


@pytest.mark.parametrize("name", sorted(TASKS))
def test_the_deck_issues_the_task_the_node_served(name):
    served = TASKS[name]
    t = Task.from_value(served["task"])
    t.validate()
    assert t.cid() == served["cid"]
    y, m, d = (int(x) for x in served["day"].split("-"))
    from ememdev.rlvr.anchor import days_from_civil

    assert served["cid"] in [x.cid() for x in read_deck(DECKS[name]["deck"]).tasks_for_day(days_from_civil(y, m, d))]
    again = export._task_from_deck(DECKS[name], served["cid"], t.window[0])
    assert again == t.to_value()


def test_reward_3_sorts_what_reward_2_gives_the_floor():
    t3 = Task.from_value(TASKS["era5-t2m-72h-v2"]["task"])
    v2 = copy.deepcopy(TASKS["era5-t2m-72h-v2"]["task"])
    v2["reward"]["recipe"] = "rlvr_reward@2"
    t2 = Task.from_value(v2)
    ref = Forecast.quantiles([10, 11, 12, 13, 14, 15, 16])
    slip = Forecast.quantiles([10, 11, 13, 12, 14, 15, 16])
    assert (recipe(t3), floor(t3)) == ("rlvr_reward@3", -10.0)
    assert reward(t2, slip, ref, 12.0).to_value() == {"status": "malformed", "why": "quantiles that decrease", "reward": -10.0}
    got = reward(t3, slip, ref, 12.0)
    assert got == reward(t3, ref, ref, 12.0) and got.reward == 0.0
    # Sorting hides nothing that is no number, and no forecast in order moves.
    assert reward(t3, Forecast.quantiles([float("nan")] + [1.0] * 6), ref, 12.0).status == "malformed"
    assert reward(t3, Forecast.quantiles([1.0] * 6), ref, 12.0).status == "malformed"
    assert reward(t3, Forecast.quantiles([9, 10, 11, 12, 13, 14, 15]), ref, 12.0).reward == reward(
        t2, Forecast.quantiles([9, 10, 11, 12, 13, 14, 15]), ref, 12.0
    ).reward


def test_an_available_persistence_is_what_a_forecaster_held():
    d = read_deck(DECKS["s1-vv-floodplain-7d"]["deck"])
    t = d.tasks_for_day(20_815)[0]
    second = Task.from_value({**t.to_value(), "reference": d.second_reference.to_value()})
    second.validate()
    late, early = t.lock - 2 * DAY, t.lock - 20 * DAY
    got = reference(second, [Reading(early, -9.0), Reading(late, -15.0)])
    assert got == Forecast.quantiles([-9.0] * 3), "a pass the source had not published by the lock is left out"
    bad = Task.from_value({**t.to_value(), "reference": {"available_persistence": {"latency_s": 367 * DAY}}})
    with pytest.raises(TaskError.Latency):
        bad.validate()
    wide = Task.from_value({**t.to_value(), "reference": {"climatology": {"years": 3, "half_width_days": 183}}})
    with pytest.raises(TaskError.ClimatologyWindow):
        wide.validate()
    assert Reference.from_value({"available_persistence": {"latency_s": 5}}).to_value() == {
        "available_persistence": {"latency_s": 5}
    }


def test_the_question_says_how_a_window_task_picks_its_outcome():
    s = TASKS["s1-vv-floodplain-7d"]
    item = {"task": s["task"], "metadata": {"band": "sentinel1_raw", "window": ["A", "B"], "target": None}}
    q = evals.prompt(item)
    assert "the first usable reading within the window A to B" in q and "nearest" not in q


def _pass(task, at, value, scl=4, reader=None):
    args = [0] * 9 + [scl]
    raw = _cbor.encode(
        {
            "kind": "primary",
            "cell": task.cell,
            "band": task.band,
            "tslot": 20_000,
            "value": value,
            "sources": [{"scheme": "stac", "id": "scene", "captured_at": at}],
            "derivation": {"fn_key": reader or task.reader, "args": args},
        }
    )
    return b32(blake3(raw)), raw


def test_a_satellite_fact_is_valid_when_the_pass_was_acquired():
    t = read_deck(DECKS["s2-ndsi-snow-7d"]["deck"]).tasks_for_day(20_815)[0]
    cid, raw = _pass(t, "2026-12-29T10:41:41.024000Z", 0.61)
    want = (1_798_540_901, 0.61)
    assert export._fact_reading(cid, raw, t.cell, t.band) == want
    assert record._reading(t, f"emem:fact:{t.cell}:{cid}", raw) == want
    cid, raw = _pass(t, "2026-12-29T10:41:41Z", 0.61, scl=3)
    with pytest.raises(ValueError, match="not a usable pass: SCL 3"):
        record._reading(t, f"emem:fact:{t.cell}:{cid}", raw)
    cid, raw = _pass(t, "2026-12-29T10:41:41Z", 0.61, reader="other@1")
    with pytest.raises(ValueError, match="pinned reader"):
        record._reading(t, f"emem:fact:{t.cell}:{cid}", raw)


def test_a_summary_counts_the_answers_the_skill_leaves_out():
    got = evals.summarize(
        [
            {"status": "scored", "score": 1.0, "reference_score": 2.0, "reward": 0.5},
            {"status": "malformed", "reward": -10.0},
        ]
    )
    assert got["skill"] is None and got["skill_leaves_out"] == 1 and got["mean_reward"] == -4.75
    # With the reference's score known, it counts at the floor, as on the board.
    row = {"status": "malformed", "reward": -10.0, "counts_as": {"score": 22.0, "reference_score": 2.0}}
    got = evals.summarize([{"status": "scored", "score": 1.0, "reference_score": 2.0, "reward": 0.5}, row])
    assert got["skill"] == 1 - 23 / 4 and (got["skill_counts_at_floor"], got["skill_leaves_out"]) == (1, 0)


def test_a_malformed_result_says_what_it_counts_as():
    t = read_deck(DECKS["era5-t2m-72h-v2"]["deck"]).tasks_for_day(20_815)[0]
    ref = Forecast.quantiles([10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0])
    r = {"reference": {"forecast": ref.to_value()}, "outcome": {"value": 13.5}}
    item = {"task": json.loads(t.to_json())}
    s_ref = reward(t, ref, ref, 13.5).score
    assert evals._counts(item, r, "malformed") == {"score": s_ref + 10.0 * t.scale, "reference_score": s_ref}
    assert evals._counts(item, r, "unrevealed") == {"score": s_ref + 100.0 * t.scale, "reference_score": s_ref}
    assert evals._counts(item, r, "scored") is None and evals._counts(item, {}, "malformed") is None and evals._counts({}, r, "malformed") is None
