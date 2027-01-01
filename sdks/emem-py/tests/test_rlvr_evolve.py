"""`ememdev rlvr evolve`: learn from checked outcomes, and say whether it helped.

The station cases are two real questions about 19 weather stations in 2019
(`tools/practice_pack/evolve_stations.py`). A: tomorrow, from today's reading.
B: three days ahead, from yesterday's reading. In A there is something to
learn about how far to trust the reading. In B nearly all of the gain is a
wider range, which the scrambled copy finds too.
"""

from __future__ import annotations

import datetime as dt
import gzip
import importlib.util
import json
import random
from dataclasses import replace
from pathlib import Path

import pytest

try:
    import blake3  # noqa: F401

    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

from ememdev.__main__ import main
from ememdev.rlvr import evolve as ev
from ememdev.rlvr.score import Forecast

HERE = Path(__file__).resolve().parent
PACK = HERE / "vectors" / "rlvr" / "pack"
DAY = 86_400
LEVELS = (0.1, 0.5, 0.9)


def stations(lead: int, old: int) -> list:
    d = json.loads(gzip.decompress((HERE / "vectors" / "rlvr" / "evolve_stations.json.gz").read_bytes()))
    first = (dt.date.fromisoformat(d["first_day"]) - dt.date(1970, 1, 1)).days
    out = []
    for place, seen, usual in zip(d["places"], d["tenths"], d["usual_hundredths"]):
        far = sorted(s / 10 - u / 100 for s, u in zip(seen, usual) if None not in (s, u))
        # The usual forecast: 0 off, as wide as this place's year was.
        ref = Forecast.quantiles([far[int(p * (len(far) - 1))] for p in LEVELS])
        for i in range(1, 1 + 7 * 55):
            now, then = i - old, i + lead
            if None in (seen[now], seen[then], usual[now], usual[then]):
                continue
            x = seen[now] / 10 - usual[now] / 100
            y = seen[then] / 10 - usual[then] / 100
            asked = (first + i) * DAY
            out.append(ev.Case(f"{place}-{i}", place, asked, LEVELS, (x - 2.563, x, x + 2.563), 0.0, y, asked + (lead + 3) * DAY, reference=ref))
    return out


def test_something_was_learned_in_a_and_only_care_in_b():
    a = ev.verdict(ev.replay(stations(1, 0)))
    b = ev.verdict(ev.replay(stations(3, 1)))
    assert [x.weeks for x in a.looks] == [8, 12, 26, 52]
    assert a.state == ev.BETTER
    # B: a clear gain over the frozen copy at every look, and the scrambled copy has it as well.
    assert [x.state for x in b.looks] == [ev.CAREFUL] * 4
    assert all(x.over_frozen[1] > 0 > x.over_scrambled[1] for x in b.looks)


def rate_tool():
    spec = importlib.util.spec_from_file_location("evolve_rate", HERE.parents[2] / "tools" / "practice_pack" / "evolve_rate.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_better_is_rare_when_there_is_nothing_to_learn():
    """A short run of tools/practice_pack/evolve_rate.py, which runs 1,000 worlds of each kind."""
    if not (HERE.parents[2] / "tools" / "practice_pack" / "evolve_rate.py").exists():
        pytest.skip("only in the repository")
    m = rate_tool()
    for world in ("right", "empty"):
        assert m.rates(world, 12)["ever"].get(ev.BETTER, 0) <= 2, world
    assert m.rates("real", 3)["last"] == {ev.BETTER: 3}


def test_the_rate_tool_can_let_weather_last_for_weeks():
    if not (HERE.parents[2] / "tools" / "practice_pack" / "evolve_rate.py").exists():
        pytest.skip("only in the repository")
    m = rate_tool()

    def kept(memory):
        """How much of the hidden weather of one place is left after a week. In the world `empty` the outcome is that weather alone."""
        by_day = {(c.asked // DAY, c.place): c.outcome for c in m.cases("empty", random.Random(5), days=6000, places=1, a_day=1, memory=memory)}
        y = [by_day[d, "0"] for d in range(6000)]
        return sum(a * b for a, b in zip(y, y[7:])) / sum(a * a for a in y)

    assert abs(kept(None) - 0.7 ** 7) < 0.08
    assert abs(kept(0.3) - 0.3) < 0.1
    assert abs(kept(0.7) - 0.7) < 0.1
    # The published worlds stay as they were: 0.7 a day is the same as 0.7 ** 7 a week.
    old, new = m.cases("right", random.Random(1), days=30), m.cases("right", random.Random(1), days=30, memory=0.7 ** 7)
    assert [c.outcome for c in old] == pytest.approx([c.outcome for c in new])
    for bad in (-0.1, 1, 1.5, float("nan")):
        with pytest.raises(ValueError):
            m.cases("right", random.Random(1), days=1, memory=bad)


def case(i: int, y=None, known=None, **k) -> ev.Case:
    return ev.Case(str(i), k.pop("place", "p"), i * DAY // 4, LEVELS, k.pop("raw", (-1.0, 0.0, 1.0)), 0.0, y, known, **k)


def test_an_answer_never_uses_an_outcome_from_its_future():
    rng = random.Random(3)
    cs = [ev.Case(str(i), str(i % 5), i * DAY // 4, LEVELS, (x - 1, x, x + 1), 0.0, 0.4 * x + rng.gauss(0, 1), (i // 4 + 3) * DAY)
          for i in range(400) for x in [rng.gauss(0, 3)]]
    whole = ev.replay(cs)
    cut = 40 * DAY
    changed = ev.replay([replace(c, outcome=c.outcome + 50) if c.known > cut else c for c in cs])
    before = [i for i, a in enumerate(whole) if a.case.asked < cut]
    assert len(before) > 100
    assert all(whole[i].copies == changed[i].copies for i in before)
    assert whole[-1].copies != changed[-1].copies


def test_settings_pull_towards_the_raw_forecast_and_change_its_range():
    c = case(1, raw=(9.0, 10.0, 12.0))
    s = ev.Settings(0.5, 2.0, {"p": 1.0}, 40)
    assert s.apply(c) == pytest.approx((4.0, 6.0, 10.0))
    assert ev.Settings().apply(c) == c.raw
    assert ev.Settings.from_value(json.loads(json.dumps(s.to_value()))).id == s.id
    few = ev.fit([case(i, 5.0, raw=(9.0, 10.0, 11.0)) for i in range(5)])
    many = ev.fit([case(i, 5.0, raw=(9.0, 10.0, 11.0)) for i in range(5000)])
    assert 0.9 < few.trust < 1.0 and 0.5 < many.trust < 0.55


def test_scrambling_moves_outcomes_and_loses_none():
    cs = [replace(case(i, float(i)), usual=float(i % 3)) for i in range(50)]
    mixed = ev.scramble(cs, "x")
    far = lambda q: sorted(c.outcome - c.usual for c in q)  # noqa: E731
    assert far(mixed) == pytest.approx(far(cs)) and mixed != cs
    assert ev.scramble(cs, "x") == mixed


def test_a_point_forecast_is_refused():
    with pytest.raises(ValueError, match="give a range"):
        case(1, raw=(2.0, 2.0, 2.0))


def weeks(gain, over, n, seed=1, noise=0.02):
    """`n` weeks in which the learned copy earns `gain` more than the frozen one and `over` more than the scrambled one."""
    rng = random.Random(seed)
    out = []
    for w in range(n):
        for d in range(3):
            c = ev.Case(f"{w}-{d}", "p", (7 * w + d) * DAY, LEVELS, (-1.0, 0.0, 1.0), 0.0, 0.0, 0)
            out.append(ev.Answer(c, {"frozen": (0.0,), "learned": (gain + rng.gauss(0, noise),), "scrambled": (gain - over,)}, {}, True))
    return out


@pytest.mark.parametrize("gain,over,n,state,following", [
    (0.1, 0.1, 8, ev.BETTER, 12), (-0.1, 0.0, 8, ev.WORSE, 12), (0.1, 0.0, 26, ev.CAREFUL, 52), (0.0, 0.0, 12, ev.CANNOT_TELL, 26),
    (0.1, 0.1, 7, ev.CANNOT_TELL, 8), (0.1, 0.1, 60, ev.BETTER, None),
])
def test_the_four_answers(gain, over, n, state, following):
    v = ev.verdict(weeks(gain, over, n), pay=lambda c, q: q[0], usual=lambda c: -0.05)
    assert (v.state, v.weeks, v.next_look) == (state, n, following)
    assert set(ev.SAYS) == set(ev.ADVICE) == {ev.BETTER, ev.BETTER_OWN, ev.WORSE, ev.CAREFUL, ev.CANNOT_TELL}
    assert "Stop using" in ev.ADVICE[ev.WORSE] and "--use-learned" in ev.ADVICE[ev.BETTER]
    assert all("own forecast" in ev.ADVICE[k] for k in (ev.WORSE, ev.CAREFUL, ev.CANNOT_TELL))


def shifted_worlds(seed, shift, sigma, weeks=28):
    """The raw forecast is `shift` off at each place, up or down, and says no
    usual value. The best forecast has a spread of 1 and the usual weather one
    of `sigma`."""
    rng = random.Random(seed)
    z = [-1.6449, 0.0, 1.6449]
    off = [rng.choice((-1, 1)) * shift for _ in range(8)]
    known = (sigma ** 2 - 1) ** 0.5
    out = []
    for d in range(weeks * 7):
        for p in range(8):
            m = rng.gauss(0, known)
            raw = tuple(m + off[p] + x for x in z)
            out.append(ev.Case(f"{d}-{p}", str(p), d * DAY, (0.05, 0.5, 0.95), raw, raw[1], m + rng.gauss(0, 1), (d + 6) * DAY,
                               reference=Forecast.quantiles([sigma * x for x in z])))
    return out


def test_better_alone_needs_the_usual_forecast_beaten_too():
    # It moves back to about the usual forecast and no further.
    v = ev.verdict(ev.replay(shifted_worlds(0, 2.0, 1.0)))
    assert v.state == ev.BETTER_OWN and v.looks[-1].over_usual[1] <= 0 < v.looks[-1].over_frozen[1]
    # The same move where the agent knows more than the usual forecast.
    v = ev.verdict(ev.replay(shifted_worlds(0, 2.0, 3.0)))
    assert v.state == ev.BETTER and v.looks[-1].over_usual[1] > 0
    # With no usual forecast to read, it is never better alone.
    bare = [replace(c, reference=None) for c in shifted_worlds(0, 2.0, 3.0)]
    v = ev.verdict(ev.replay(bare))
    assert v.state == ev.BETTER_OWN and v.looks[-1].over_usual is None
    # Better than the usual forecast says nothing when the raw one was as good.
    v = ev.verdict(ev.replay(shifted_worlds(0, 0.0, 3.0)))
    assert v.state in (ev.CANNOT_TELL, ev.WORSE) and v.looks[-1].over_usual[1] > 0


def test_a_week_with_a_missing_outcome_holds_back_the_ones_after_it():
    got = weeks(0.1, 0.1, 10)
    got[9] = replace(got[9], case=replace(got[9].case, outcome=None))
    assert ev.verdict(got, pay=lambda c, q: q[0]).weeks == 3
    got[9] = replace(got[9], case=replace(got[9].case, void=True))
    assert ev.verdict(got, pay=lambda c, q: q[0]).weeks == 10


@pytest.mark.skipif(not HAVE, reason="needs blake3")
def test_a_pack_runs_offline_and_a_changed_answer_is_refused(tmp_path, capsys):
    loop = tmp_path / "loop"
    assert main(["rlvr", "evolve", "run", str(loop), "--pack", str(PACK)]) == 0
    said = capsys.readouterr().out
    assert ev.PRACTICE in said and "practice on past tasks" in said and said.strip().endswith("evolve: cannot tell yet")
    assert main(["rlvr", "evolve", "run", str(loop), "--pack", str(PACK)]) == 1
    assert "already holds a loop" in capsys.readouterr().out
    assert main(["rlvr", "evolve", "fit", str(loop)]) == 1
    capsys.readouterr()
    assert main(["rlvr", "evolve", "report", str(loop), "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["practice"] is True and got["questions"] == 2 and got["state"] == ev.CANNOT_TELL
    assert not any(a["place"] in json.dumps(got) for a in ev.Folder(loop).answers)
    rows = [json.loads(x) for x in (loop / "answers.jsonl").read_text().splitlines()]
    rows[0]["copies"]["learned"][0] -= 1
    (loop / "answers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert main(["rlvr", "evolve", "report", str(loop)]) == 1
    assert "not what the raw forecast and the settings give" in capsys.readouterr().out
