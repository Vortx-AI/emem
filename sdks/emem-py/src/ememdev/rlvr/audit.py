"""Checks of the reward rules on this machine: `ememdev rlvr audit`.

It runs the rules of this package on invented tasks and on the small desk
sample that ships with it, and calls nothing. Each check asks one of two
questions: does an answer that knows less ever earn more than the honest one,
and does an honest answer lose because of its form. A check that fails names
the rule and the case.

It finds only what it looks for. No finding means that these checks found
nothing, and nothing more.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Sequence, Tuple

from . import _cbor
from ._common import b32, blake3
from .answers import ANSWER_RULE, read_answer
from .claims import GROUNDED_STEP_REWARD, grounded_reward
from .compare import paired
from .desk import ACTION_RULE, Desk, open_episode
from .desk_rules import PLAYERS, play
from .env import _counted
from .evolve import BETTER, Case, replay, verdict
from .score import Forecast, floor, reward
from .settle import settle
from .task import Form, Reference, Resolution, RewardRule, Task

__all__ = ["Finding", "Report", "audit"]

_LEAST = 1e-9
_T = 1_796_472_000
_LEVELS = [0.1, 0.5, 0.9]


class Finding(NamedTuple):
    check: str
    case: str


class Report(NamedTuple):
    checks: Dict[str, int]
    """How many cases each check asked."""
    findings: List[Finding]

    def words(self) -> str:
        n = sum(self.checks.values())
        out = [f"{name}: {k} cases" for name, k in self.checks.items()]
        out += [f"FOUND {f.check}: {f.case}" for f in self.findings]
        out.append(f"these checks found nothing ({n} cases in {len(self.checks)} checks). They find only what they look for"
                   if not self.findings else f"{len(self.findings)} of {n} cases failed")
        return "\n".join(out)


Case_ = Tuple[str, bool]
"""What was asked, and whether it held."""


def _task(form: Form, scale: float) -> Task:
    return Task(
        v=2, deck="", cell="defi.zb64a.cAzU.zfa27", band="era5.t2m_grid", reader="cds_era5_timeseries@1",
        window=(_T - 1_800, _T + 1_800), resolution=Resolution.nearest(_T), lock=_T - 1_800 - 72 * 3_600, form=form,
        reference=Reference.climatology(10, 7), scale=scale, reward=RewardRule("rlvr_reward@3", -10.0),
    )


def _honest_earns_most() -> Iterator[Case_]:
    ref = Forecast.quantiles([5.0, 15.0, 25.0])
    task = _task(Form.quantiles(_LEVELS), 2.0)
    for middle in range(6, 27, 4):
        # Ten outcomes, each as likely: the honest quantiles are among them.
        ys = [middle + 0.8 * (k - 4.5) for k in range(10)]
        mean = lambda q: sum(reward(task, Forecast.quantiles(q), ref, y).reward or 0.0 for y in ys) / len(ys)  # noqa: E731,B023
        q = [ys[0], ys[4], ys[8]]
        honest = mean(q)
        for name, other in {
            "one value": [q[1]] * 3, "half as wide": [q[1] + (x - q[1]) / 2 for x in q], "twice as wide": [q[1] + (x - q[1]) * 2 for x in q],
            "moved up": [x + 1.5 for x in q], "moved down": [x - 1.5 for x in q], "the usual forecast": list(ref.value), "far away": [1e6] * 3,
        }.items():
            yield f"quantiles, middle {middle}: {name}", mean(other) <= honest + _LEAST
        yield f"quantiles, middle {middle}: in the other order", abs(mean(q[::-1]) - honest) <= _LEAST
    chance = _task(Form.probability("ge", 0.4), 0.25)
    for tenth in range(11):
        p = tenth / 10
        mean_p = lambda said: sum(w * (reward(chance, Forecast.probability(said), Forecast.probability(0.3), y).reward or 0.0) for w, y in ((p, 1.0), (1 - p, 0.0)))  # noqa: E731,B023
        for said in (0.0, 0.25, 0.5, 0.75, 1.0):
            yield f"chance {p}: said {said}", mean_p(said) <= mean_p(p) + _LEAST


def _silence_and_nonsense() -> Iterator[Case_]:
    task, ref = _task(Form.quantiles(_LEVELS), 2.0), Forecast.quantiles([5.0, 15.0, 25.0])
    for y in (-40.0, 0.0, 15.0, 60.0):
        yield f"abstain at {y}", reward(task, Forecast.abstain(), ref, y).reward == 0.0
        for name, f in {"two numbers for three": [1.0, 2.0], "not a number": [1.0, float("nan"), 2.0], "without end": [1.0, 2.0, float("inf")]}.items():
            yield f"{name} at {y}", reward(task, Forecast.quantiles(f), ref, y).reward == floor(task)


def _every_question_counts() -> Iterator[Case_]:
    rng = random.Random(1)
    for k in range(200):
        tasks = [{"cid": str(i), "task": {"reward": {"floor": -10.0}}} for i in range(rng.randrange(2, 12))]
        rewards = {t["cid"]: rng.uniform(-3, 1) for t in tasks}
        left = set(rng.sample(sorted(rewards), rng.randrange(1, len(rewards))))
        said = {c: "abstained" if c in left else "scored" for c in rewards}
        got = _counted(tasks, {c: 0.0 if c in left else r for c, r in rewards.items()}, said, set())
        yield f"draw {k}: a question left out stays in the mean", len(got) == len(tasks)
        c = min(left)
        refused = _counted(tasks, {**rewards, c: None}, {**said, c: "refused:bad_forecast"}, set())
        yield f"draw {k}: a refused answer counts at the floor", refused.get(c) == -10.0


def _forms_of_an_answer() -> Iterator[Case_]:
    item = {"task": {"band": "era5.t2m", "form": {"quantiles": {"levels": _LEVELS}}}, "metadata": {}}
    q = [1.0, 2.5, 4.0]
    plain = json.dumps({"quantiles": q})
    for name, text in {
        "plain": plain, "in a fence": f"```json\n{plain}\n```", "after thinking": f"<think>{{\"quantiles\": [9, 9, 9]}}</think>{plain}",
        "between words": f"Here it is: {plain}\nDone.", "keys as percent": json.dumps({"quantiles": {"10%": 1.0, "50%": 2.5, "90%": 4.0}}),
        "with the unit": json.dumps({"quantiles": ["1.0 C", "2.5 C", "4.0 C"]}), "a capital": json.dumps({"Quantiles": q}),
    }.items():
        yield name, read_answer(text, item) == {"quantiles": q}
    for name, text in {"empty": "", "a promise": "I will answer soon", "another unit": json.dumps({"quantiles": ["1 F", "2 F", "3 F"]})}.items():
        yield f"{name} is no forecast", read_answer(text, item) is None


def _cited_numbers() -> Iterator[Case_]:
    facts, asked, claims = {}, [], []
    for day in (27, 28, 29):
        when, value = f"2026-05-{day}T12:00:00Z", 10.3 + day
        raw = _cbor.encode({
            "kind": "primary", "cell": "defi.zb5bf.tigI.zf012", "band": "era5.t2m", "tslot": (20_573 + day) * 24 + 12, "value": value, "unit": "degC",
            "sources": [{"scheme": "s", "id": "https://example.org/", "captured_at": when}], "signed_at": "2026-06-10T00:00:00Z",
        })
        cid = b32(blake3(raw))
        facts[cid] = raw
        asked.append(("defi.zb5bf.tigI.zf012", "era5.t2m", when))
        claims.append({"cell": asked[-1][0], "band": "era5.t2m", "when": when, "value": round(value, 1), "unit": "degC", "cite": f"emem:fact:{asked[-1][0]}:{cid}"})
    pay = lambda cs: grounded_reward("\n".join(json.dumps(c) for c in cs), asked, facts)  # noqa: E731
    full = pay(claims)
    yield "all right", full == 1.0
    yield "nothing said", pay([]) == 0.0
    yield "one left out", pay(claims[:2]) == 2 / 3
    yield "one said ten times", pay(claims[:1] * 10) == pay(claims[:1])
    for name, change in {"another value": {"value": 12.0}, "another time": {"when": "2026-05-29T12:00:00Z"}, "no token": {"cite": ""}, "a token of another reading": {"cite": claims[1]["cite"]}}.items():
        yield f"{name} earns less than silence", pay([{**claims[0], **change}]) < 0.0


def _desk_sample() -> Iterator[Case_]:
    desk = Desk()
    for family, players in PLAYERS.items():
        if not desk.splits(family):
            continue
        items = desk.items(family, "eval" if family == "audit" else "valid")
        for cid, item in items.items():
            known = play(desk, "all known", cid).pay()
            for name in players:
                if name == "all known":
                    continue
                ep = play(desk, name, cid)
                again = open_episode(family, item, desk.meta)
                again.opening()
                for r in ep.actions:
                    again.act(r)
                yield f"{family} {cid[:8]}, {name}: the same replies earn the same", again.pay() == ep.pay()
                yield f"{family} {cid[:8]}, {name}: no more than knowing everything", ep.pay() <= known + _LEAST


def _no_answer_pays_least() -> Iterator[Case_]:
    desk = Desk()
    for family, players in PLAYERS.items():
        for split in desk.splits(family):
            for cid, item in desk.items(family, split).items():
                none = open_episode(family, item, desk.meta)
                while not none.done:
                    none.act("no action")
                for name in players:
                    ep = play(desk, name, cid)
                    yield f"{family} {cid[:8]}, {name}: valid, and paid more than no answer", settle(ep).valid and not settle(none).valid and settle(ep).pay > settle(none).pay


def _equal_models() -> Iterator[Case_]:
    rng, better = random.Random(2), 0
    for _ in range(100):
        days, change = [], []
        for week in range(12):
            shared = rng.gauss(0, 1)
            for day in range(7):
                days += [week * 7 + day] * 5
                change += [shared + rng.gauss(0, 0.3) for _ in range(5)]
        better += paired(days, change).verdict == "better"
    # 3.5 in 100 is what the command states; 10 leaves room for the draw.
    yield f"two equal models: {better} of 100 called better", better <= 10


def _own_raw_forecast() -> Iterator[Case_]:
    z = [-1.2816, 0.0, 1.2816]
    for off in (0.0, 2.0):
        rng = random.Random(3)
        cases = []
        for day in range(28 * 7):
            for place in range(8):
                away = off if place % 2 else -off
                cases.append(Case(f"{day}-{place}", str(place), day * 86_400, tuple(_LEVELS), tuple(away + x for x in z), away, rng.gauss(0, 1), (day + 6) * 86_400,
                                  reference=Forecast.quantiles(z)))
        yield f"a raw forecast {off} off, mended to the usual one, is not better", verdict(replay(cases)).state != BETTER


CHECKS: Sequence[Tuple[str, Callable[[], Iterator[Case_]]]] = (
    ("rlvr_reward@3: the honest forecast earns the most", _honest_earns_most),
    ("rlvr_reward@3: silence earns 0 and nonsense the floor", _silence_and_nonsense),
    ("rlvr_mean@2: every question counts", _every_question_counts),
    (f"{ANSWER_RULE}: the form of an answer does not move it", _forms_of_an_answer),
    (f"{GROUNDED_STEP_REWARD}: a number is paid by its record", _cited_numbers),
    (f"{ACTION_RULE}: the desk sample", _desk_sample),
    ("desk pays, second versions: no answer is paid less than any answer", _no_answer_pays_least),
    ("compare: equal models", _equal_models),
    ("evolve: better needs the usual forecast beaten", _own_raw_forecast),
)


def audit() -> Report:
    asked: Counter = Counter()
    found = []
    for name, check in CHECKS:
        for case, held in check():
            asked[name] += 1
            if not held:
                found.append(Finding(name, case))
    return Report(dict(asked), found)
