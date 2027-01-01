"""The flag of a desk run and the second versions of its pay, and what each
older rule says of the same cases: no older pay is changed."""

import copy
import dataclasses
import itertools
import random
import sys
from pathlib import Path

import pytest

from ememdev.rlvr import audit, desk, desk_rules
from ememdev.rlvr.claims import grounded_reward
from ememdev.rlvr.score import Forecast, floor, reward
from ememdev.rlvr.settle import MARGIN, PAY_2, check_terms, least, settle
from ememdev.rlvr.task import Form, RewardRule, TaskError
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rlvr_look import ask_day, episode  # noqa: E402

DESK = desk.Desk()
JUNK = ["", "no", "[[["]


def items(family):
    return [i for s in DESK.splits(family) for i in DESK.items(family, s).values()]


def run(family, item, *replies):
    ep = desk.open_episode(family, item, DESK.meta)
    for r in replies:
        ep.act(r)
    return ep


@pytest.mark.parametrize("family", ["watch", "scout", "audit"])
def test_a_valid_run_is_paid_as_before_and_no_answer_less_than_any_player(family):
    for item in items(family):
        none = settle(run(family, item, *(JUNK * 10)[: item["task"]["days"] + 1 if family == "watch" else 3]))
        assert not none.valid and none.reason
        for name in desk_rules.PLAYERS[family]:
            ep = desk_rules.play_item(family, name, item, DESK.meta)
            s = settle(ep)
            assert (s.valid, s.reason, s.pay, s.recipe) == (True, "", ep.pay(), PAY_2[family])
            assert none.pay <= s.pay - MARGIN


def test_the_dearest_and_worst_scout_is_still_above_no_answer():
    for item in items("scout"):
        places, y = item["task"]["places"], item["sealed"]["tmax_tenths"]
        dear = sorted(range(len(places)), key=lambda p: -places[p]["price_hundredths"])[: item["task"]["reads_at_most"]]
        worst = run("scout", item, *({"read": p} for p in dear), {"name": y.index(min(y))})
        none = run("scout", item, *JUNK)
        # By the first version this valid run is paid less than no answer.
        assert worst.pay() < none.pay() == -1.0
        assert settle(worst).valid and settle(worst).pay == pytest.approx(least("scout", item["task"]))
        for bad in (none, run("scout", item, {"name": "zero"}), run("scout", item, {"read": 0}), run("scout", item)):
            assert not settle(bad).valid and settle(bad).pay == pytest.approx(settle(worst).pay - MARGIN)


def test_an_audit_without_decisions_is_not_a_report_kept_whole():
    for item in items("audit"):
        kept, none = run("audit", item, {"lines": {}}), run("audit", item, *JUNK)
        assert kept.pay() == none.pay()  # the first version
        assert settle(kept).valid and not settle(none).valid
        assert settle(none).pay < settle(kept).pay
        assert not settle(run("audit", item, {"read": 0})).valid


def test_no_audit_goes_below_the_least():
    """Every decision, read or not, right or wrong, on three small lines."""
    item = copy.deepcopy(items("audit")[0])
    item["task"]["lines"] = item["task"]["lines"][:3]
    y = item["sealed"]["tmax_tenths"]
    seen = []
    for wrong in itertools.product((0, 7), repeat=3):
        for x, off in zip(item["task"]["lines"], wrong):
            x["stated_tenths"] = y[x["line"]] + off
        for read in itertools.product((False, True), repeat=3):
            for words in itertools.product(("keep", "drop", "replace"), repeat=3):
                ep = run("audit", item, *({"read": k} for k in range(3) if read[k]), {"lines": {str(k): w for k, w in enumerate(words)}})
                assert settle(ep).valid
                seen.append(settle(ep).pay)
    assert len(seen) == 8 * 8 * 27
    assert min(seen) == pytest.approx(least("audit", item["task"]))
    assert settle(run("audit", item, *JUNK)).pay == pytest.approx(min(seen) - MARGIN)


def test_a_watch_flag_needs_one_reply_that_can_be_read_and_the_end():
    item = items("watch")[0]
    days = item["task"]["days"]
    silent, junk, cut = run("watch", item, *[{}] * (days + 1)), run("watch", item, *["no"] * (days + 1)), run("watch", item, {"look": 1})
    assert silent.pay() == junk.pay() == 0.0
    assert [settle(e).valid for e in (silent, junk, cut)] == [True, False, False]
    refused = run("watch", item, *[{"look": 99}] * (days + 1))
    assert len(refused.refused) == days + 1 and not settle(refused).valid and settle(refused).pay == -1.0 - MARGIN
    assert settle(run("watch", item, *[{"look": 99}] * days, {})).valid
    wrong = run("watch", item, {"alert": [{"place": p, "fact": "x"} for p in range(len(item["task"]["places"]))]})
    assert settle(wrong).pay == least("watch", item["task"]) == -1.0 and settle(wrong).valid
    assert settle(junk).pay == settle(cut).pay == -1.0 - MARGIN


def test_a_right_look_is_paid_more_than_a_wrong_one_however_much_was_read():
    looks = [(f"2024-{m:02}-{d:02}", 0.40) for m in (1, 2, 3, 4) for d in range(1, 29)]
    ep, ids = episode("on", {"day": "2024-03-11"}, "0.40", ["2024-03-11"], [["2024-03-11", "2024-03-11"]], looks)
    ep.act({"read": {"from": "2024-01-01", "to": "2024-06-30"}})
    ep.act({"answer": "0.40", "cite": ids})
    assert ep.cost() > 100 and ep.right()
    assert ep.pay() == 0.0  # the first version, as for a wrong answer
    assert (settle(ep).valid, settle(ep).right, settle(ep).pay) == (True, True, 0.01)

    def look(*replies):
        e, cite = ask_day()
        for r in replies:
            e.act(r(cite) if callable(r) else r)
        return e, settle(e)

    read = {"read": {"from": "2024-03-11", "to": "2024-03-11"}}
    e, s = look(read, lambda c: {"answer": "0.52", "cite": c})
    assert s.right and s.pay == e.pay() == pytest.approx(0.98)
    e, s = look(read, {"answer": "0.30"})
    assert (s.valid, s.right, s.pay) == (True, False, 0.0)
    e, s = look(read, {"answer": "not known"})
    assert (s.valid, s.right, s.pay) == (True, False, 0.0)
    for empty in ("", "  ", "...", "None", "null", float("nan"), float("-inf")):
        e, s = look(read, {"answer": empty})
        assert e.pay() == 0.0 and (s.valid, s.right, s.pay) == (False, None, -1.0)
    for replies in (JUNK, [read], [{"answer": None}], [{"answer": ["0.52", "0.30"]}], [{"answer": True}]):
        e, s = look(*replies)
        assert e.pay() == 0.0 and (s.valid, s.right, s.pay) == (False, None, -1.0)


NO_PRICE = [-1, float("nan"), float("inf"), 0.5, "1", None, True]


@pytest.mark.parametrize("bad", NO_PRICE)
def test_a_price_below_nothing_or_no_number_is_refused(bad):
    for family, key, row in (("scout", "price_hundredths", "places"), ("audit", "price_tenths", "lines"), ("audit", "weight", "lines"),
                             ("scout", "reads_at_most", None), ("audit", "stake", None)):
        item = copy.deepcopy(items(family)[0])
        check_terms(family, item["task"])
        (item["task"][row][3] if row else item["task"])[key] = bad
        with pytest.raises(ValueError, match="whole number"):
            settle(run(family, item))
    item = copy.deepcopy(items("audit")[0])
    item["task"]["lines"][0]["weight"] = 0
    with pytest.raises(ValueError, match="a weight"):
        check_terms("audit", item["task"])


def test_a_forecast_carries_its_flag_beside_the_reward():
    """`rlvr_reward@3` ties at its floor, so `status` is what to count."""
    task, usual = audit._task(Form.probability("ge", 0.4), 0.02), Forecast.probability(0.0)
    wrong, none = (reward(task, Forecast.probability(p), usual, 0.0) for p in (1.0, 2.0))
    assert wrong.reward == none.reward == floor(task)
    assert (wrong.status, none.status) == ("scored", "malformed")
    rng = random.Random(4)
    for _ in range(300):
        assert reward(task, Forecast.probability(rng.random()), usual, float(rng.random() < 0.5)).reward >= none.reward


def test_a_scale_or_a_floor_that_would_pay_for_error_is_refused_by_validate():
    task = audit._task(Form.probability("ge", 0.4), 0.25)
    task.validate()
    for change in ({"scale": -1.0}, {"scale": 0.0}, {"scale": float("nan")}, {"reward": RewardRule("rlvr_reward@3", 5.0)},
                   {"reward": RewardRule("rlvr_reward@3", float("nan"))}):
        with pytest.raises(TaskError):
            dataclasses.replace(task, **change).validate()


def test_a_cited_claim_that_cannot_be_read_is_paid_less_than_silence():
    """`grounded_step_reward@2` as it stands: silence 0, unreadable below it,
    a claim that fails -1; and a rate that is no share is refused."""
    asked = [("defi.zb5bf.tigI.zf012", "era5.t2m", "2026-05-27T12:00:00Z")]
    claim = '{"cell": "defi.zb5bf.tigI.zf012", "band": "era5.t2m", "when": "2026-05-27T12:00:00Z", "value": 1.0, "unit": %s, "cite": "emem:fact:defi.zb5bf.tigI.zf012:x"}'
    assert grounded_reward("", asked, {}) == 0.0
    assert -1.0 < grounded_reward('{"cite": "emem:fact:defi.zb5bf.tigI.zf012:x"', asked, {}) < 0.0
    assert grounded_reward(claim % '"degC"', asked, {}) == -1.0
    for rate in (-0.1, 0.0, 1.5, float("nan"), True, "0.5"):
        with pytest.raises(ValueError, match="base rate"):
            grounded_reward("", asked, {}, base_rates=[{0.0: rate}])
