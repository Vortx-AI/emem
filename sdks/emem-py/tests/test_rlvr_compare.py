"""`ememdev rlvr compare`, the simple rules, and the prompt with readings."""

from __future__ import annotations

import json
import os
import random
from pathlib import Path

import pytest

try:
    import blake3  # noqa: F401

    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

if not HAVE and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the compare tests would be skipped")

pytestmark = pytest.mark.skipif(not HAVE, reason="needs blake3 for task cids")

from ememdev.__main__ import main  # noqa: E402
from ememdev.rlvr import evals  # noqa: E402
from ememdev.rlvr.baseline import MOVED_USUAL_FACTOR, moved_usual  # noqa: E402
from ememdev.rlvr.compare import BETTER, CANNOT_TELL, MIN_BLOCKS, WORSE, compare, paired  # noqa: E402
from ememdev.rlvr.pack import Pack  # noqa: E402
from ememdev.rlvr.score import Forecast  # noqa: E402

PACK = Path(__file__).resolve().parent / "vectors" / "rlvr" / "pack"


def test_two_equal_models_are_called_different_at_the_stated_rate():
    """8 tasks a day for 120 days; both models share the day's weather and
    each has errors of its own, half of them the same for a whole day."""
    rng = random.Random(7)
    days = [d for d in range(120) for _ in range(8)]
    calls, runs = 0, 1000
    for _ in range(runs):
        own = [[rng.gauss(0, 0.3) for _ in range(120)] for _ in range(2)]
        d = [own[1][x] - own[0][x] + rng.gauss(0, 0.4) for x in days]
        calls += paired(days, d).verdict != CANNOT_TELL
    # 5 in 100, and three standard errors of 1,000 draws.
    assert abs(calls / runs - 0.05) < 0.021, calls / runs


def test_a_clear_change_is_named_and_few_days_name_none():
    rng = random.Random(1)
    days = list(range(100))
    up = [0.3 + rng.gauss(0, 0.2) for _ in days]
    got = paired(days, up)
    assert got.verdict == BETTER and got.low < got.change < got.high and got.blocks == 10
    assert paired(days, [-x for x in up]).verdict == WORSE
    few = paired(days[: 10 * (MIN_BLOCKS - 1)], up[: 10 * (MIN_BLOCKS - 1)])
    assert few.verdict == CANNOT_TELL and few.low is None
    with pytest.raises(ValueError):
        paired([], [])


def test_the_moved_usual_weather_is_one_line_of_arithmetic():
    usual = Forecast.quantiles([1.0, 5.0, 9.0])
    assert moved_usual(usual, 15.0).value == tuple(q + MOVED_USUAL_FACTOR * 10.0 for q in (1.0, 5.0, 9.0))
    assert moved_usual(usual, None) == usual
    p = Forecast.probability(0.2)
    assert moved_usual(p, 1.0) == p


def test_the_rules_use_only_what_a_forecaster_may_see():
    pack = Pack(PACK)
    for cid in pack.task_ids(split=None):
        rules = pack.simple_rules(cid)
        assert list(rules) == ["usual", "newest", "moved_usual"]
        assert pack.reward(cid, rules["usual"]).reward == 0.0
        newest = pack.observation(cid)["context"][-1]["value"]
        mid = len(rules["newest"].value) // 2
        assert rules["newest"].value[mid] == pytest.approx(newest)


def test_the_prompt_can_state_the_usual_range_and_the_reward_rule():
    pack = Pack(PACK)
    cid = pack.task_ids(split=None)[0]
    plain, full = pack.prompt(cid), pack.prompt(cid, usual=True)
    assert "Usual values" not in plain and "reward" not in plain
    assert "Usual values for this date" in full and "Your reward is" in full
    # The same question, with the added lines before what is asked.
    ask = plain.rsplit("\n", 1)[1]
    assert full.endswith(ask) and full.startswith(plain[: -len(ask)])
    assert str(pack.outcome(cid)) not in full.replace(plain, "")
    env = __import__("ememdev.rlvr.adapters", fromlist=["PackEnv"]).PackEnv(pack, split=None, usual=True)
    assert env.reset(task=cid)["prompt"] == full


def _item(readings=None):
    task = {"form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}}, "scale": 1.07, "reward": {"recipe": "rlvr_reward@3", "floor": -10.0}, "resolution": {"nearest": {"target": 1}}}
    item = {"task": task, "metadata": {"band": "era5.t2m_grid", "cell": "c", "target": "T", "window": ["A", "B"], "lock": "2026-12-28T11:30:00Z"}}
    return item if readings is None else {**item, "readings": readings}


def test_a_live_prompt_states_held_readings_and_none_from_the_lock_on():
    plain = evals.prompt(_item())
    assert "reward" not in plain
    q = evals.prompt(_item({
        "context": [
            {"valid": "2026-12-18T12:00:00Z", "value": 3.25, "fact": "f"},
            {"valid": "2026-12-28T12:00:00Z", "value": 77.0, "fact": "g"},
        ],
        "usual": {"quantiles": [1.0, 2.0, 3.0]},
    }))
    assert q.startswith(plain) and "2026-12-18T12:00:00Z: 3.25" in q and "77" not in q
    assert "0.1: 1, 0.5: 2, 0.9: 3" in q and "at least -10" in q and "at most" not in q
    none = evals.prompt(_item({"context": [], "usual": None}))
    assert "No earlier reading is held" in none and "Usual values for" not in none


def test_eval_set_asks_the_server_for_readings_only_when_told():
    seen = []

    class Http:
        def get_json(self, path, params=None):
            seen.append((path, dict(params or {})))
            if path.endswith("/decks"):
                return {"decks": []}
            return {"deck": "d", "tasks": [{**_item(), "cid": "c1", "readings": {"context": [], "usual": None}}]}

    assert "readings" not in evals.eval_set("d", http=Http())[0]
    assert "readings" not in seen[0][1]
    seen.clear()
    assert evals.eval_set("d", http=Http(), readings=True)[0]["readings"] == {"context": [], "usual": None}
    assert seen[0][1]["readings"] == 1
    with pytest.raises(ValueError):
        evals.eval_set("d", http=Http(), readings=True, visibility="private")


def _files(tmp_path, before, after):
    a, b = tmp_path / "before.json", tmp_path / "after.json"
    a.write_text(json.dumps(before))
    b.write_text(json.dumps(after))
    return str(a), str(b)


def test_the_command_ends_in_the_answer(tmp_path, capsys):
    cids = Pack(PACK).task_ids(split=None)
    a, b = _files(tmp_path, {c: 0.0 for c in cids}, {c: 0.4 for c in cids})
    assert main(["rlvr", "compare", a, b, "--pack", str(PACK)]) == 0
    out = capsys.readouterr().out
    # Two tasks are far too few, whatever the change.
    assert out.strip().splitlines()[-1] == "after training: cannot tell"
    assert "the usual weather, moved by part of the newest anomaly" in out and "change +0.400" in out
    assert main(["rlvr", "compare", a, b, "--pack", str(PACK), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "cannot tell"


@pytest.mark.parametrize("reward", [50.0, -50.0])
def test_a_reward_that_no_forecast_can_earn_is_refused(tmp_path, capsys, reward):
    cids = Pack(PACK).task_ids(split=None)
    a, b = _files(tmp_path, {c: 0.0 for c in cids}, {c: reward for c in cids})
    assert main(["rlvr", "compare", a, b, "--pack", str(PACK)]) == 1
    assert "no forecast earns" in capsys.readouterr().out


def test_the_answer_rule_is_named_and_two_rules_are_not_compared(tmp_path, capsys):
    zero = {c: 0.0 for c in Pack(PACK).task_ids(split=None)}
    named = lambda rule: {"answer_rule": rule, "rewards": zero}  # noqa: E731
    for before, after, code, said in [
        (named("rlvr_answer@3"), named("rlvr_answer@3"), 0, "answers read by rlvr_answer@3"),
        (named("rlvr_answer@1"), named("rlvr_answer@2"), 1, "read by rlvr_answer@1 and by rlvr_answer@2"),
        (zero, named("rlvr_answer@2"), 0, "is not named in"),
        (named("other@1"), zero, 1, "answer_rule is one of"),
        ({"answer_rule": "rlvr_answer@2"}, zero, 1, "holds no rewards"),
    ]:
        a, b = _files(tmp_path, before, after)
        assert main(["rlvr", "compare", a, b, "--pack", str(PACK)]) == code
        assert said in capsys.readouterr().out
    a, b = _files(tmp_path, zero, named("rlvr_answer@2"))
    assert main(["rlvr", "compare", a, b, "--pack", str(PACK), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["answer_rule"] == {"before": None, "after": "rlvr_answer@2"}


def test_files_that_cannot_be_compared_are_refused(tmp_path, capsys):
    cids = Pack(PACK).task_ids(split=None)
    ok = {c: 0.0 for c in cids}
    for before, after, why in [
        (ok, {cids[0]: 0.0}, "different tasks"),
        ({"x": 0.0}, {"x": 0.0}, "not in the pack"),
        (ok, {**ok, cids[0]: None}, "none in the other"),
        (ok, {c: float("nan") for c in cids}, "not a number"),
    ]:
        a, b = _files(tmp_path, before, after)
        assert main(["rlvr", "compare", a, b, "--pack", str(PACK)]) == 1
        assert why in capsys.readouterr().out
    with pytest.raises(ValueError):
        compare({c: None for c in cids}, {c: None for c in cids}, [Pack(PACK)])
