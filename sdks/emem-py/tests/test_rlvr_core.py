"""Ports of the unit tests in `crates/emem-rlvr/src/{task,score,baseline,
commit,deck}.rs`, with the same inputs and the same expected values."""

from __future__ import annotations

import dataclasses
import math
import os
import sys

import pytest

try:
    import blake3 as _blake3

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the RLVR core tests would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires the `signing` extra")

from ememdev.rlvr import baseline, score  # noqa: E402
from ememdev.rlvr.anchor import days_from_civil  # noqa: E402
from ememdev.rlvr.commit import Commit, CommitError, Track, path  # noqa: E402
from ememdev.rlvr.deck import Deck  # noqa: E402
from ememdev.rlvr.score import MALFORMED, Forecast, Scored  # noqa: E402
from ememdev.rlvr.task import VERSION, Form, Op, Reading, Reference, Resolution, Task, TaskError  # noqa: E402

replace = dataclasses.replace


def era5_task() -> Task:
    # A 2 m temperature forecast for 2026-12-05 12:00Z, locked 72 h before.
    target = 1_796_472_000
    return Task(
        v=VERSION,
        deck="",
        cell="defi.zb64a.cAzU.zfa27",
        band="era5.t2m",
        reader="era5@1",
        window=(target - 3_600, target + 3_600),
        resolution=Resolution.nearest(target),
        lock=target - 72 * 3_600,
        form=Form.quantiles([0.1, 0.5, 0.9]),
        reference=Reference.climatology(10, 7),
        scale=1.8,
    )


# ---------------------------------------------------------------- task.rs


def test_the_json_shape_is_the_documented_one():
    v = era5_task().to_value()
    assert v["resolution"] == {"nearest": {"target": 1_796_472_000}}
    assert v["form"] == {"quantiles": {"levels": [0.1, 0.5, 0.9]}}
    assert v["reference"] == {"climatology": {"years": 10, "half_width_days": 7}}
    assert Task.from_value(v) == era5_task()
    assert Task.from_json(era5_task().to_json()) == era5_task()


def test_a_task_whose_lock_follows_its_window_is_refused():
    t = era5_task()
    t.validate()
    with pytest.raises(TaskError.LockAfterWindow):
        replace(t, lock=t.window[0] + 1).validate()


def test_levels_scale_and_target_are_checked():
    t = era5_task()
    with pytest.raises(TaskError.Levels):
        replace(t, form=Form.quantiles([0.5, 0.5])).validate()
    with pytest.raises(TaskError.Levels):
        replace(t, form=Form.quantiles([1.0])).validate()
    with pytest.raises(TaskError.Levels):
        replace(t, form=Form.quantiles([])).validate()
    with pytest.raises(TaskError.Levels):
        replace(t, form=Form.quantiles([0.01 * i for i in range(1, 21)])).validate()
    with pytest.raises(TaskError.Number):
        replace(t, scale=0.0).validate()
    with pytest.raises(TaskError.Number):
        replace(t, form=Form.probability(Op.GT, math.inf)).validate()
    with pytest.raises(TaskError.Target):
        replace(t, resolution=Resolution.nearest(t.window[1] + 1)).validate()
    with pytest.raises(TaskError.Version) as e:
        replace(t, v=3).validate()
    assert str(e.value) == "shape version 3, this reader knows 1 and 2"
    with pytest.raises(TaskError.Reward):
        replace(t, v=2).validate()
    with pytest.raises(TaskError.Empty):
        replace(t, band="").validate()
    with pytest.raises(TaskError.Window):
        replace(t, window=(t.window[1], t.window[0])).validate()
    with pytest.raises(TaskError.Years):
        replace(t, reference=Reference.climatology(0, 7)).validate()


def test_the_cid_is_stable_and_moves_with_any_field():
    t = era5_task()
    a = t.cid()
    assert len(a) == 52
    assert a == era5_task().cid()
    assert replace(t, lock=t.lock - 1).cid() != a
    z = replace(t, form=Form.probability(Op.GT, -0.0))
    p = replace(t, form=Form.probability(Op.GT, 0.0))
    assert z.cid() == p.cid(), "negative zero folds to zero"
    assert replace(t, scale=2).cid() == replace(t, scale=2.0).cid(), "an int scale is the float"


def test_only_a_commit_anchored_before_the_lock_counts():
    t = era5_task()
    assert t.in_time(t.lock - 1)
    assert not t.in_time(t.lock)
    assert not t.in_time(t.lock + 1)


def test_resolution_picks_from_the_window_only():
    t = era5_task()
    c = t.centre()

    def r(dt, v):
        return Reading(c + dt, v)

    assert t.resolve([]) is None
    assert t.resolve([r(-7_200, 1.0), r(7_200, 2.0)]) is None, "outside the window"
    # Equal gaps: the earlier reading wins.
    assert t.resolve([r(1_800, 5.0), r(-1_800, 4.0), r(3_000, 9.0)]) == 4.0
    assert t.resolve([r(0, math.nan)]) is None, "a NaN is no reading"
    m = replace(t, resolution=Resolution.mean())
    assert m.resolve([r(-60, 1.0), r(60, 3.0)]) == 2.0
    m = replace(t, resolution=Resolution.max())
    assert m.resolve([r(-60, 1.0), r(60, 3.0)]) == 3.0
    m = replace(t, resolution=Resolution.min())
    assert m.resolve([r(-60, 1.0), r(60, 3.0)]) == 1.0
    m = replace(t, resolution=Resolution.first())
    assert m.resolve([r(60, 3.0), r(-60, 1.0)]) == 1.0
    # Same instant: the smaller value is first.
    assert m.resolve([r(0, 3.0), r(0, -1.0)]) == -1.0


def test_a_mean_sums_in_time_order():
    # Float addition does not associate: (1e16 + 1) + -1e16 is 0, while
    # (1e16 + -1e16) + 1 is 1. The Rust crate sums after sorting by time.
    t = replace(era5_task(), resolution=Resolution.mean())
    c = t.centre()
    rs = [Reading(c + 2, 1.0), Reading(c + 1, -1e16), Reading(c, 1e16)]
    assert t.resolve(rs) == (1e16 + -1e16 + 1.0) / 3.0


def test_the_centre_of_a_window_rounds_toward_zero():
    t = replace(era5_task(), resolution=Resolution.mean(), window=(-3, 0))
    # Rust: -3 + (0 - -3) / 2 = -3 + 1 = -2
    assert t.centre() == -2
    t = replace(t, window=(0, -3))
    # Rust: 0 + (-3 - 0) / 2 = 0 + -1 = -1, where Python's // would give -2
    assert t.centre() == -1


# --------------------------------------------------------------- score.rs


def q(v):
    return Forecast.quantiles(v)


def test_a_point_forecast_scores_its_absolute_error():
    levels = [0.1, 0.5, 0.9]
    assert abs(score.quantile_score(levels, [3.0, 3.0, 3.0], 5.0) - 2.0) < 1e-12
    assert abs(score.quantile_score(levels, [3.0, 3.0, 3.0], 1.0) - 2.0) < 1e-12
    assert score.quantile_score(levels, [1.0, 2.0, 3.0], 2.0) == 2.0 * (0.1 + 0.1) / 3.0


def test_the_honest_median_minimises_the_expected_score():
    outcomes = [float(y) for y in range(11)]

    def expected(m):
        return sum(score.pinball(0.5, m, y) for y in outcomes)

    assert expected(5.0) < expected(4.0)
    assert expected(5.0) < expected(6.0)


def test_rewards_are_measured_from_the_reference_in_units_of_scale():
    t = era5_task()  # scale 1.8
    reference = q([0.0, 0.0, 0.0])
    s = score.reward(t, q([2.0, 2.0, 2.0]), reference, 2.0)
    assert s.status == "scored"
    assert (s.score, s.reference_score) == (0.0, 2.0)
    assert abs(s.reward - 1.0) < 1e-12, "clipped at 1"
    s = score.reward(t, q([1.1, 1.1, 1.1]), reference, 2.0)
    assert abs(s.reward - (2.0 - 0.9) / 1.8) < 1e-12
    assert score.reward(t, reference, reference, 2.0).reward == 0.0
    assert score.reward(t, Forecast.abstain(), reference, 2.0).reward == 0.0


def test_a_malformed_forecast_costs_the_most_and_a_void_task_nothing():
    t = era5_task()
    reference = q([0.0, 0.0, 0.0])
    for bad, why in [
        (q([1.0, 2.0]), "2 quantiles for 3 levels"),
        (q([3.0, 2.0, 1.0]), "quantiles that decrease"),
        (q([0.0, math.nan, 1.0]), "a quantile that is not a finite number"),
        (q([-1.7e308, 0.0, 1.7e308]), "a quantile beyond 1e9 in magnitude"),
        (q([0.0, 0.0, 1.0e10]), "a quantile beyond 1e9 in magnitude"),
        (Forecast.probability(0.5), "the task asks for quantiles"),
    ]:
        s = score.reward(t, bad, reference, 1.0)
        assert s == Scored.malformed(why, MALFORMED), bad
    assert score.reward(t, q([1.0, 1.0, 1.0]), reference, None) == Scored.void()
    assert score.reward(t, q([1.0, 1.0, 1.0]), reference, None).reward is None
    # A reference that does not fit its own task voids the task.
    assert score.reward(t, q([1.0, 1.0, 1.0]), Forecast.probability(0.5), 1.0) == Scored.void()


def test_probability_tasks_use_the_brier_score():
    t = replace(era5_task(), form=Form.probability(Op.GT, 0.0), scale=0.25)
    reference = Forecast.probability(0.5)
    s = score.reward(t, Forecast.probability(0.9), reference, 1.0)
    assert s.status == "scored"
    assert abs(s.score - 0.01) < 1e-12
    assert s.reference_score == 0.25
    assert abs(s.reward - 0.96) < 1e-12
    assert score.reward(t, Forecast.probability(1.5), reference, 1.0).reward == MALFORMED
    assert score.reward(t, q([1.0, 1.0, 1.0]), reference, 1.0) == Scored.malformed(
        "the task asks for a probability"
    )


def test_leaderboard_skill_is_a_ratio_of_sums():
    r = [
        Scored.scored(1.0, 2.0, 0.5),
        Scored.scored(3.0, 2.0, -0.5),
        Scored.abstained(4.0, 0.0),
        Scored.void(),
    ]
    assert score.skill(r) == 0.0
    assert score.skill([Scored.void()]) is None


def test_a_bad_forecast_sent_malformed_does_not_raise_the_skill():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_rlvr_golden import history, quantile_task

    t = quantile_task()
    ref = baseline.reference(t, history(t))
    q = Forecast.quantiles
    good, bad, broken = (score.reward(t, f, ref, 275.1) for f in (q([275.0, 275.1, 275.2]), q([266.0, 267.0, 268.0]), q([3.0, 2.0, 1.0])))
    assert broken.counts == (broken.counts[1] - broken.reward * t.scale, bad.reference_score)
    assert score.skill([good, broken]) < score.skill([good]), "it costs"
    assert score.skill_counts([good, broken])[1:] == (1, 0)
    assert broken.to_value() == {"status": "malformed", "why": "quantiles that decrease", "reward": -1.0}
    assert score.skill_counts([good, Scored.malformed("x")]) == (score.skill([good]), 0, 1), "said, not hidden"
    assert score.reward(t, q([3.0, 2.0, 1.0]), ref, None).counts is None


def test_ops_hold_as_named():
    assert Op.GT.holds(1.0, 0.0) and not Op.GT.holds(0.0, 0.0)
    assert Op.GE.holds(0.0, 0.0)
    assert Op.LT.holds(-1.0, 0.0) and not Op.LT.holds(0.0, 0.0)
    assert Op.LE.holds(0.0, 0.0)


# ------------------------------------------------------------ baseline.rs


def test_civil_dates_round_trip():
    for days in (-1_000_000, -1, 0, 1, 19_782, 20_421, 1_000_000):
        y, m, d = baseline.civil_from_days(days)
        assert days_from_civil(y, m, d) == days
    assert baseline.civil_from_days(0) == (1970, 1, 1)
    assert baseline.civil_from_days(1_796_472_000 // 86_400) == (2026, 12, 5)


def test_a_leap_day_shifts_to_the_28th():
    feb29 = days_from_civil(2024, 2, 29) * 86_400 + 3_600
    assert baseline.shift_years(feb29, -1) == days_from_civil(2023, 2, 28) * 86_400 + 3_600
    assert baseline.shift_years(feb29, -4) == feb29 - (
        days_from_civil(2024, 2, 29) - days_from_civil(2020, 2, 29)
    ) * 86_400


def test_quantile7_matches_numpy():
    v = [1.0, 2.0, 3.0, 4.0]
    # numpy.quantile([1,2,3,4], [0.1, 0.5, 0.9]) = [1.3, 2.5, 3.7]
    for p, want in ((0.1, 1.3), (0.5, 2.5), (0.9, 3.7)):
        assert abs(baseline.quantile7(v, p) - want) < 1e-12, p


def test_a_reference_never_sees_a_reading_at_or_after_the_lock():
    t = replace(era5_task(), reference=Reference.persistence())
    h = [Reading(t.lock - 10, 1.0), Reading(t.lock, 99.0), Reading(t.centre(), 98.0)]
    assert baseline.reference(t, h) == Forecast.quantiles([1.0] * 3)
    assert baseline.reference(t, h[1:]) is None


def test_climatology_reads_the_same_days_of_past_years():
    t = era5_task()  # 10 years, 7 days either side
    c = t.centre()
    h = []
    for k in range(1, 11):
        ck = baseline.shift_years(c, -k)
        h.append(Reading(ck, float(k)))
        h.append(Reading(ck + 8 * 86_400, 1_000.0))  # 8 days off: outside
    got = baseline.reference(t, h)
    assert got is not None and got.kind == "quantiles"
    assert len(got.value) == 3
    assert abs(got.value[1] - 5.5) < 1e-12
    assert baseline.reference(t, h[:12]) is None, "six years make fewer than ten readings"
    p = replace(t, form=Form.probability(Op.GT, 5.0))
    assert baseline.reference(p, h) == Forecast.probability(0.5)


# --------------------------------------------------------------- commit.rs


def test_a_commit_round_trips_through_its_bytes():
    cid = era5_task().cid()
    c = Commit.new(cid, Forecast.quantiles([1.5, 3.0, 4.25]), Track.CLOSED_BOOK, "")
    b = c.to_bytes()
    assert b.decode("utf-8") == (
        '{"v":1,"kind":"emem.rlvr.commit","task":"' + cid + '","forecast":{"quantiles":[1.5,3.0,4.25]},'
        '"track":"closed_book","episode":""}'
    )
    assert Commit.parse(b) == c
    assert c.content_hash() == _blake3.blake3(b).digest()


def test_anything_else_is_refused():
    cid = era5_task().cid()
    good = Commit.new(cid, Forecast.abstain(), Track.TOOLS, "e1")
    assert good.to_bytes().decode() == (
        '{"v":1,"kind":"emem.rlvr.commit","task":"' + cid + '","forecast":"abstain","track":"tools","episode":"e1"}'
    )
    assert Commit.parse(good.to_bytes()) == good
    with pytest.raises(CommitError.Shape) as e:
        Commit.parse(replace(good, kind="note").to_bytes())
    assert str(e.value) == 'not a commit: kind "note"'
    with pytest.raises(CommitError.TaskCid):
        Commit.parse(replace(good, task="abc").to_bytes())
    with pytest.raises(CommitError.TaskCid):
        Commit.parse(replace(good, task=cid.upper()).to_bytes())
    with pytest.raises(CommitError.Version):
        Commit.parse(replace(good, v=2).to_bytes())
    with pytest.raises(CommitError.Shape):
        Commit.parse(b"# a markdown note")


def test_only_the_canonical_bytes_parse():
    cid = era5_task().cid()
    c = Commit.new(cid, Forecast.quantiles([100.0]), Track.CLOSED_BOOK, "")
    canonical = c.to_bytes().decode("utf-8")
    assert "[100.0]" in canonical
    for other in (
        canonical.replace("[100.0]", "[1e2]"),
        canonical.replace('"episode":""', '"episode":"","extra":1'),
        canonical.replace(",", ", "),
    ):
        with pytest.raises(CommitError.NotCanonical) as e:
            Commit.parse(other.encode("utf-8"))
        assert e.value == CommitError.NotCanonical(), other
    assert Commit.parse(canonical.encode("utf-8")) == c
    assert str(CommitError.NotCanonical()) == (
        "the bytes are not the commit's canonical form, so their hash would not be the logged note's: "
        "compact JSON in field order, each number as serde_json writes an f64 (272.0, not 272)"
    )
    # The canonical bytes of each other spelling are the canonical commit.
    for other in (canonical.replace("[100.0]", "[1e2]"), canonical.replace("[100.0]", "[100]"), canonical.replace(",", ", ")):
        assert Commit.canonical_of(other) == canonical.encode("utf-8"), other
    with pytest.raises(CommitError.Shape):
        Commit.canonical_of(canonical.replace('"episode":""', '"episode":1'))


def test_commit_json_is_read_as_serde_reads_it():
    cid = era5_task().cid()
    base = '{"v":1,"kind":"emem.rlvr.commit","task":"%s","forecast":%s,"track":%s,"episode":""}'
    # serde reads these as a commit, and they are refused only because they
    # are not the bytes `to_bytes` writes (the check after the shape check).
    readable = [
        ('{"quantiles":[1,2,3]}', '"tools"'),  # integers are f64s
        ('{"abstain":null}', '"tools"'),  # a unit variant in map form
        ('"abstain"', '{"closed_book":null}'),
    ]
    for f, tr in readable:
        with pytest.raises(CommitError.NotCanonical):
            Commit.parse((base % (cid, f, tr)).encode())
    extra = base.replace('"episode":""', '"episode":"","note":1') % (cid, '"abstain"', '"tools"')
    with pytest.raises(CommitError.NotCanonical):
        Commit.parse(extra.encode())
    assert Commit.parse((base % (cid, '"abstain"', '"tools"')).encode()).track == Track.TOOLS
    bad = [
        base % (cid, '"quantiles"', '"tools"'),  # a newtype variant as a string
        base % (cid, '{"quantiles":[1],"probability":0.5}', '"tools"'),
        base % (cid, '{"probability":NaN}', '"tools"'),
        base % (cid, '{"probability":1e400}', '"tools"'),
        base % (cid, '{"probability":null}', '"tools"'),
        base % (cid, '"abstain"', '"open_book"'),
        base.replace('"v":1', '"v":1.0') % (cid, '"abstain"', '"tools"'),
        base.replace('"v":1', '"v":-0') % (cid, '"abstain"', '"tools"'),
        base.replace('"v":1', '"v":1,"v":1') % (cid, '"abstain"', '"tools"'),
        base.replace(',"episode":""', "") % (cid, '"abstain"', '"tools"'),
        base.replace('"episode":""', '"episode":"\\ud800"') % (cid, '"abstain"', '"tools"'),
        (base % (cid, '"abstain"', '"tools"')) + "x",
    ]
    for text in bad:
        with pytest.raises(CommitError.Shape):
            Commit.parse(text.encode())
    with pytest.raises(CommitError.Shape):
        Commit.parse(b"\xff\xfe")


def test_one_path_per_key_and_task():
    assert path("k572x7go", "", "t") == "/memories/by_attester/k572x7go/rlvr/single/t.json"
    assert path("k572x7go", "d", "t") == "/memories/by_attester/k572x7go/rlvr/d/t.json"


# ----------------------------------------------------------------- deck.rs


def deck() -> Deck:
    return Deck(
        v=1,
        family="era5.t2m.nearest_hour",
        band="era5.t2m",
        reader="era5@1",
        cells=[f"cell{i:02}" for i in range(20)],
        per_day=5,
        target_hour=12,
        half_window_s=1_800,
        lead_hours=72,
        form=Form.quantiles([0.1, 0.5, 0.9]),
        reference=Reference.climatology(10, 7),
        scale=1.8,
        seed=7,
    )


def test_a_deck_issues_the_same_valid_tasks_on_any_machine():
    d = deck()
    day = 20_792  # 2026-12-05
    a = d.tasks_for_day(day)
    assert len(a) == 5
    assert a == deck().tasks_for_day(day)
    for t in a:
        t.validate()
        assert t.deck == d.cid()
        assert t.resolution == Resolution.nearest(day * 86_400 + 12 * 3_600)
        assert t.lock == t.window[0] - 72 * 3_600
    assert len({t.cell for t in a}) == 5, "no cell twice in a day"


def test_the_seed_and_the_day_move_the_choice():
    d = deck()

    def cells(dk, day):
        return [t.cell for t in dk.tasks_for_day(day)]

    assert cells(d, 20_792) != cells(d, 20_793)
    other = replace(deck(), seed=8)
    assert cells(d, 20_792) != cells(other, 20_792)
    assert d.cid() != other.cid()


def test_negative_zero_does_not_split_a_deck():
    a = replace(deck(), form=Form.probability(Op.GE, 0.0))
    b = replace(a, form=Form.probability(Op.GE, -0.0))
    assert a.cid() == b.cid()
    assert a.tasks_for_day(9) == b.tasks_for_day(9)
    assert [t.cid() for t in a.tasks_for_day(9)] == [t.cid() for t in b.tasks_for_day(9)]
    # The fold reaches the scale and the levels too, and nothing else moves.
    q = deck()
    assert replace(q, form=Form.quantiles([-0.0, 0.5])).cid() == replace(q, form=Form.quantiles([0.0, 0.5])).cid()
    assert replace(q, scale=-0.0).cid() == replace(q, scale=0.0).cid()
    assert replace(q, scale=1.0).cid() != q.cid()


def test_a_small_list_gives_what_it_has():
    d = replace(deck(), cells=["a", "b", "a"])
    assert len(d.tasks_for_day(1)) == 2


def test_the_pick_is_the_blake3_rank():
    d = deck()
    day = 20_792
    rank = sorted(
        (
            _blake3.blake3(
                b"emem.rlvr.deck.pick.v1" + (7).to_bytes(8, "big") + day.to_bytes(8, "big", signed=True) + c.encode()
            ).digest(),
            c,
        )
        for c in d.cells
    )
    assert [t.cell for t in d.tasks_for_day(day)] == [c for _, c in rank[:5]]
    # A day before 1970 is a negative i64, written in two's complement.
    assert len(d.tasks_for_day(-1)) == 5
