"""Learn from checked outcomes, and find out whether it was worth it.

An agent gives a raw forecast. Settings move it before you use it: how far to
trust it, how wide its range should be, and a small offset for each place.
They are watched first: use your own forecast until the verdict is better.
Once a week the settings are fitted again on the outcomes that have arrived.
No model is trained and no model judges.

Every question gets three copies, all made from the one raw forecast:

- `frozen`: the raw forecast as the agent gave it;
- `learned`: the raw forecast moved by the learned settings;
- `scrambled`: the same, with settings that were fitted on the same outcomes
  given to the wrong questions. It can learn to be careful. It cannot learn
  anything about the places.

The learned copy is also set beside a rival that the agent cannot move: the
usual forecast that the task pins, its base rate or its climatology.

`verdict` reads the weekly differences at weeks 8, 12, 26 and 52 and says one
of five things: better, better than your own raw forecast, worse, only more
careful, or cannot tell yet. `better` alone needs all three: above the raw
forecast, above the scrambled copy and above the usual forecast. Four looks give four chances of a lucky one, so each look uses a quarter of the
5 percent (`LOOKS`). `tools/practice_pack/evolve_rate.py` measures how often
it says better when there was nothing to learn.

    ememdev rlvr evolve run loop/ --pack train-2022-03-01      # past tasks, offline
    ememdev rlvr evolve report loop/

    ememdev rlvr evolve run loop/ --deck my-river --forecasts raw.json --commit
    ememdev rlvr evolve fit loop/                              # once a week
    ememdev rlvr evolve report loop/

The folder holds `answers.jsonl` (the three copies, written before the
outcome), `outcomes.jsonl` and `settings.json` (every setting that was in
force). With `--commit` the raw forecast goes to your private deck, so emem's
log fixes its time. The other two copies are arithmetic on it: `report`
makes them again from the raw forecast and the settings, and refuses a folder
where they differ.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import NormalDist
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .score import Forecast, Scored, quantile_score
from .score import reward as score_reward
from .task import Task

__all__ = [
    "BETTER", "BETTER_OWN", "CANNOT_TELL", "CAREFUL", "COPIES", "LOOKS", "WORSE", "Case", "Folder", "Look", "Settings", "Verdict",
    "fit", "learn", "pack_cases", "replay", "scramble", "summary", "verdict", "words", "advice",
]

COPIES = ("frozen", "learned", "scrambled")
BETTER, WORSE, CAREFUL, CANNOT_TELL = "better", "worse", "only more careful", "cannot tell yet"
BETTER_OWN = "better than your own raw forecast"

LOOKS: Dict[int, float] = {8: 3.335, 12: 2.981, 26: 2.692, 52: 2.589}
"""Weeks of outcomes at each look, and the point of Student's t it uses: two
sided, 1.25 percent, one degree of freedom fewer than weeks."""

WEEK_S = 7 * 86_400
WORTH = 200.0
"""The raw forecast counts as much as this many outcomes, so a few outcomes
move it a little and many move it far."""
LEAST = 20
"""Outcomes needed before anything is learned."""
MOST_TRUST = 1.5
REPORT_SCHEMA = "emem.rlvr.evolve_report.v2"
"""Version 1 said better without the comparison with the usual forecast."""
SETTINGS_SCHEMA = "emem.rlvr.evolve_settings.v1"
NOTE_PREFIX = "/memories/rlvr/evolve/"
_Z = NormalDist()


@dataclass(frozen=True)
class Settings:
    trust: float = 1.0
    """How far the forecast moves from the usual value towards the raw one."""
    width: float = 1.0
    """The range of the forecast is made this many times as wide."""
    offsets: Mapping[str, float] = field(default_factory=dict)
    """Added to the forecast, by place."""
    cases: int = 0
    """How many outcomes it was fitted on."""

    def to_value(self) -> Dict[str, Any]:
        return {"trust": self.trust, "width": self.width, "offsets": dict(sorted(self.offsets.items())), "cases": self.cases}

    @classmethod
    def from_value(cls, v: Mapping[str, Any]) -> "Settings":
        return cls(float(v["trust"]), float(v["width"]), {str(k): float(x) for k, x in v["offsets"].items()}, int(v["cases"]))

    @property
    def id(self) -> str:
        """The settings' own name: the start of the SHA-256 of their JSON."""
        return hashlib.sha256(json.dumps(self.to_value(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]

    def apply(self, case: "Case") -> Tuple[float, ...]:
        """The raw forecast of `case`, moved by these settings."""
        centre = case.usual + self.trust * (case.middle - case.usual) + self.offsets.get(case.place, 0.0)
        return tuple(centre + self.width * (q - case.middle) for q in case.raw)


START = Settings()


@dataclass(frozen=True)
class Case:
    """One question with its raw forecast and, once it is known, its outcome."""

    id: str
    place: str
    asked: int
    """When it was asked, Unix seconds."""
    levels: Tuple[float, ...]
    raw: Tuple[float, ...]
    usual: float
    """The usual value there, as known when it was asked. Without one, give
    the raw middle: trust is then not learned from this question."""
    outcome: Optional[float] = None
    known: Optional[int] = None
    """When the outcome could be read, Unix seconds."""
    void: bool = False
    """It has no outcome and never will."""
    task: Optional[Task] = field(default=None, compare=False, repr=False)
    reference: Optional[Forecast] = field(default=None, compare=False, repr=False)
    """The usual forecast that the task pins, at the same levels."""
    middle: float = field(init=False, compare=False)
    spread: float = field(init=False, compare=False)
    """The standard deviation of the bell curve with this range."""

    def __post_init__(self) -> None:
        raw = tuple(sorted(float(q) for q in self.raw))
        if len(raw) != len(self.levels) or not all(map(math.isfinite, raw)):
            raise ValueError(f"question {self.id}: give one number for each of the levels {list(self.levels)}")
        if raw[0] == raw[-1]:
            raise ValueError(f"question {self.id}: give a range, not one number")
        wide = _Z.inv_cdf(self.levels[-1]) - _Z.inv_cdf(self.levels[0])
        object.__setattr__(self, "raw", raw)
        object.__setattr__(self, "middle", _centre(self.levels, raw))
        object.__setattr__(self, "spread", (raw[-1] - raw[0]) / wide)


def _centre(levels: Sequence[float], q: Sequence[float]) -> float:
    """The value at level 0.5, on the line between the levels around it."""
    for i in range(1, len(levels)):
        if levels[i - 1] <= 0.5 <= levels[i]:
            return q[i - 1] + (q[i] - q[i - 1]) * (0.5 - levels[i - 1]) / (levels[i] - levels[i - 1])
    return q[-1] if levels[-1] < 0.5 else q[0]


def _limit(x: float, low: float, high: float) -> float:
    return max(low, min(high, x))


def fit(cases: Sequence[Case], worth: float = WORTH, most_trust: float = MOST_TRUST) -> Settings:
    """Settings from checked outcomes, pulled towards the raw forecast."""
    n = len(cases)
    if not n:
        return START
    x = [c.middle - c.usual for c in cases]
    y = [c.outcome - c.usual for c in cases]  # type: ignore[operator]
    xx = math.fsum(a * a for a in x)
    trust = _limit(1.0 + math.fsum(a * (b - a) for a, b in zip(x, y)) / (xx + worth * (xx / n + 1e-9)), 0.0, most_trust)
    left = [b - trust * a for a, b in zip(x, y)]
    by: Dict[str, List[float]] = {}
    for c, e in zip(cases, left):
        s = by.setdefault(c.place, [0.0, 0.0])
        s[0] += e
        s[1] += 1.0
    pull = worth / 5.0
    # A question leaves its own error out of its place's offset, so that the
    # range is not made to look better than it is.
    errors = math.fsum(
        ((e - (by[c.place][0] - e) / (by[c.place][1] - 1.0 + pull)) / c.spread) ** 2 for c, e in zip(cases, left)
    )
    return Settings(trust, math.sqrt((errors + worth) / (n + worth)), {p: s / (k + pull) for p, (s, k) in by.items()}, n)


def _surprise(s: Settings, cases: Sequence[Case]) -> float:
    """How badly the settings did, by the log score of a bell curve."""
    total = 0.0
    for c in cases:
        sd = c.spread * s.width
        centre = c.usual + s.trust * (c.middle - c.usual) + s.offsets.get(c.place, 0.0)
        total += math.log(sd) + 0.5 * ((c.outcome - centre) / sd) ** 2  # type: ignore[operator]
    return total / len(cases)


def learn(present: Settings, before: Sequence[Case], new: Sequence[Case], **how: float) -> Settings:
    """The settings after the outcomes `new` arrived on top of `before`. A
    change is taken only when, fitted without the new outcomes, it would have
    done better on them than the present settings."""
    if len(before) + len(new) < LEAST or not new:
        return present
    if before:
        tried, on = fit(before, **how), new
    else:
        days = sorted({c.asked // 86_400 for c in new})
        cut = days[len(days) // 2]
        first, on = [c for c in new if c.asked // 86_400 < cut], [c for c in new if c.asked // 86_400 >= cut]
        if len(first) < LEAST // 2:
            return present
        tried = fit(first, **how)
    if _surprise(tried, on) >= _surprise(present, on):
        return present
    return fit([*before, *new], **how)


def scramble(cases: Sequence[Case], seed: str) -> List[Case]:
    """The same questions with the outcomes given to the wrong ones: how far
    each outcome was from the usual value goes to another question."""
    far = [c.outcome - c.usual for c in cases]  # type: ignore[operator]
    random.Random(seed).shuffle(far)
    return [replace(c, outcome=c.usual + d) for c, d in zip(cases, far)]


@dataclass
class State:
    """What has been learned so far."""

    learned: Settings = START
    scrambled: Settings = START
    seen: List[str] = field(default_factory=list)
    tries: int = 0

    def step(self, cases: Sequence[Case], at: int, seed: str, **how: float) -> bool:
        """Learn from the outcomes known by `at`. False: none are new."""
        old = set(self.seen)
        ready = [c for c in cases if c.outcome is not None and c.known is not None and c.known <= at]
        ready.sort(key=lambda c: (c.asked, c.id))
        new = [c for c in ready if c.id not in old]
        if not new or len(ready) < LEAST:
            return False
        before = [c for c in ready if c.id in old]
        self.learned = learn(self.learned, before, new, **how)
        mixed = {c.id: c for c in scramble(ready, f"{seed}|{self.tries}")}
        self.scrambled = learn(self.scrambled, [mixed[c.id] for c in before], [mixed[c.id] for c in new], **how)
        self.seen = [c.id for c in ready]
        self.tries += 1
        return True


@dataclass(frozen=True)
class Answer:
    case: Case
    copies: Mapping[str, Tuple[float, ...]]
    settings: Mapping[str, str]
    counts: bool
    """Something could have been learned by then, so the week counts."""


def answer(case: Case, state: State) -> Answer:
    return Answer(
        case,
        {"frozen": case.raw, "learned": state.learned.apply(case), "scrambled": state.scrambled.apply(case)},
        {"learned": state.learned.id, "scrambled": state.scrambled.id},
        state.tries > 0,
    )


def replay(cases: Iterable[Case], seed: str = "evolve", state: Optional[State] = None,
           took: Optional[Callable[[int, State], None]] = None, **how: float) -> List[Answer]:
    """Live through past questions in order. At the start of each week the
    settings learn from the outcomes that were known by then, and only those."""
    todo = sorted(cases, key=lambda c: (c.asked, c.id))
    state = state or State()
    out: List[Answer] = []
    if not todo:
        return out
    first = todo[0].asked
    week = -1
    for c in todo:
        w = (c.asked - first) // WEEK_S
        if w != week:
            week = w
            at = first + w * WEEK_S
            if state.step(todo, at, seed, **how) and took:
                took(at, state)
        out.append(answer(c, state))
    return out


def earned(case: Case, quantiles: Sequence[float]) -> Optional[float]:
    """What a copy earns: the reward of the task's own recipe, or the error
    below 0 when the case has no task."""
    if case.outcome is None:
        return None
    if case.task is None or case.reference is None:
        return -quantile_score(case.levels, quantiles, case.outcome)
    got: Scored = score_reward(case.task, Forecast.quantiles(quantiles), case.reference, case.outcome)
    return got.reward


def earned_by_usual(case: Case) -> Optional[float]:
    """What the usual forecast earns there, on the scale of `earned`: 0 where a
    task pays, for the reward is measured from it. None when it is not known."""
    if case.outcome is None or case.reference is None or case.reference.kind != "quantiles":
        return None
    if case.task is None:
        return -quantile_score(case.levels, case.reference.value, case.outcome)
    return score_reward(case.task, Forecast.abstain(), case.reference, case.outcome).reward


@dataclass(frozen=True)
class Look:
    weeks: int
    state: str
    over_frozen: Tuple[float, float, float]
    """The mean weekly gain, and its lower and upper limit."""
    over_scrambled: Tuple[float, float, float]
    over_usual: Optional[Tuple[float, float, float]] = None
    """None when a question does not say what the usual forecast was."""


@dataclass(frozen=True)
class Verdict:
    state: str
    weeks: int
    """Finished weeks that count."""
    next_look: Optional[int]
    looks: Tuple[Look, ...]
    series: Tuple[Mapping[str, float], ...]
    """Mean earnings of each copy, by week that counts."""


def _limits(x: Sequence[float], t: float) -> Tuple[float, float, float]:
    n = len(x)
    m = math.fsum(x) / n
    h = t * math.sqrt(math.fsum((v - m) ** 2 for v in x) / (n - 1) / n)
    return m, m - h, m + h


def state_of(over_frozen: Sequence[float], over_scrambled: Sequence[float], over_usual: Optional[Sequence[float]]) -> str:
    if over_frozen[2] < 0:
        return WORSE
    if over_frozen[1] <= 0:
        return CANNOT_TELL
    if over_scrambled[1] <= 0:
        return CAREFUL
    return BETTER if over_usual is not None and over_usual[1] > 0 else BETTER_OWN


def verdict(answers: Sequence[Answer], pay: Callable[[Case, Sequence[float]], Optional[float]] = earned,
            usual: Callable[[Case], Optional[float]] = earned_by_usual) -> Verdict:
    """The answer at the newest look. A week is finished when each of its
    questions has an outcome or never will; a week that is not holds back the
    ones after it, so that late outcomes cannot choose the weeks."""
    if not answers:
        return Verdict(CANNOT_TELL, 0, min(LOOKS), (), ())
    first = min(a.case.asked for a in answers)
    weeks: Dict[int, List[Answer]] = {}
    for a in answers:
        weeks.setdefault((a.case.asked - first) // WEEK_S, []).append(a)
    series: List[Dict[str, float]] = []
    rival: List[Optional[float]] = []
    for w in sorted(weeks):
        got = weeks[w]
        if any(a.case.outcome is None and not a.case.void for a in got):
            break
        both = [([pay(a.case, a.copies[k]) for k in COPIES], usual(a.case)) for a in got if a.counts and not a.case.void]
        rows = [r for r, _ in both if None not in r]
        if rows:
            beside = [u for r, u in both if None not in r]
            rival.append(None if None in beside else math.fsum(beside) / len(beside))  # type: ignore[arg-type]
            series.append({k: math.fsum(r[i] for r in rows) / len(rows) for i, k in enumerate(COPIES)})  # type: ignore[misc]
    looks = []
    for n, t in LOOKS.items():
        if len(series) < n:
            break
        a = _limits([s["learned"] - s["frozen"] for s in series[:n]], t)
        b = _limits([s["learned"] - s["scrambled"] for s in series[:n]], t)
        known = None not in rival[:n]
        c = _limits([s["learned"] - u for s, u in zip(series, rival[:n])], t) if known else None  # type: ignore[operator]
        looks.append(Look(n, state_of(a, b, c), a, b, c))
    return Verdict(
        looks[-1].state if looks else CANNOT_TELL, len(series), next((n for n in LOOKS if n > len(series)), None),
        tuple(looks), tuple(series),
    )


SAYS = {
    BETTER: "The learned settings did better than your agent as it was, better than settings learned from scrambled outcomes, and "
            "better than the usual forecast.",
    BETTER_OWN: "The learned settings did better than your agent as it was, and better than settings learned from scrambled outcomes. "
                "Nothing shows yet that they do better than the usual forecast, which needs no agent.",
    WORSE: "The learned settings did worse than your agent as it was.",
    CAREFUL: "The learned settings did better than your agent as it was, but not better than settings learned from scrambled "
             "outcomes. So far the gain comes from a more careful range, not from knowing your places better.",
    CANNOT_TELL: "The difference is still within chance.",
}

KEEP = "Keep using your own forecast. The learned copy is only watched."
ADVICE = {
    BETTER: "You may use the learned forecast now: `run` gives it with --use-learned. Nothing switches by itself.",
    BETTER_OWN: "Do not switch yet. The learned copy is only watched until it is also better than the usual forecast.",
    WORSE: "Stop using the learned forecast if you do. Use your own forecast. The learned copy is only watched.",
    CAREFUL: KEEP,
    CANNOT_TELL: KEEP,
}
PRACTICE = "This was practice on past tasks. Keep using your own forecast until a loop on your live questions says better."
"""What to do now. Learning from few outcomes makes an agent that was already
right a little worse, so the raw forecast stays in use until `better`."""


def advice(state: str, practice: bool = False) -> str:
    return PRACTICE if practice else ADVICE[state]


# ---------------------------------------------------------------- the pack --


def pack_cases(packs: Sequence[Any], agent: str = "newest", forecasts: Optional[Mapping[str, Any]] = None) -> Tuple[List[Case], int]:
    """The past tasks of offline packs as cases, each with the raw forecast of
    `forecasts` (by task cid) or of a simple rule; and how many were left out."""
    out: Dict[str, Case] = {}
    left = 0
    for p in packs:
        for cid in p.task_ids(status=None):
            t = p.task(cid)
            ref = p.reference(cid)
            got = forecasts.get(cid) if forecasts is not None else p.simple_rules(cid).get(agent)
            f = got if got is None or isinstance(got, Forecast) else Forecast.from_value({"quantiles": got["quantiles"]})
            if ref is None or f is None or f.kind != "quantiles" or t.form.kind != "quantiles":
                left += 1
                continue
            y = p.outcome(cid)
            known = max((r["available"] for r in p.readings_of(cid, "outcome") if r["value"] is not None), default=t.window[1])
            try:
                c = Case(cid, p.by_task[cid]["place_id"] or t.cell, t.lock, tuple(t.form.levels), f.value, 0.0, y, known, y is None, t, ref)
            except ValueError:
                left += 1
                continue
            out[cid] = replace(c, usual=_centre(c.levels, ref.value))
    return list(out.values()), left


# --------------------------------------------------------------- the folder --


def _lines(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


class Folder:
    """A loop on disk. `answers.jsonl` only grows: an answer is never
    changed after it is written."""

    def __init__(self, path: Any) -> None:
        self.path = Path(path)
        self.file = self.path / "settings.json"
        self.info: Dict[str, Any] = json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else {}
        if self.info and self.info.get("v") != SETTINGS_SCHEMA:
            raise ValueError(f"{self.file} is not the settings of a loop")

    @property
    def answers(self) -> List[Dict[str, Any]]:
        return _lines(self.path / "answers.jsonl")

    def start(self, **info: Any) -> None:
        if self.info or self.answers:
            raise ValueError(f"{self.path} already holds a loop. Use another folder")
        self.path.mkdir(parents=True, exist_ok=True)
        self.info = {"v": SETTINGS_SCHEMA, **info, "started": int(time.time()), "tries": 0, "seen": [], "history": []}
        self.keep(int(info.get("first") or time.time()), State())

    def state(self) -> State:
        h = self.info["history"][-1]
        return State(Settings.from_value(h["learned"]), Settings.from_value(h["scrambled"]), list(self.info["seen"]), self.info["tries"])

    def keep(self, at: int, s: State) -> None:
        self.info.update(tries=s.tries, seen=list(s.seen))
        self.info["history"].append({"at": at, "learned": s.learned.to_value(), "scrambled": s.scrambled.to_value()})

    def save(self) -> None:
        part = self.file.with_suffix(".part")
        part.write_text(json.dumps(self.info, indent=1), encoding="utf-8")
        os.replace(part, self.file)

    def add(self, name: str, rows: Iterable[Mapping[str, Any]]) -> None:
        with open(self.path / name, "a", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, separators=(",", ":")) + "\n")

    def add_answers(self, got: Iterable[Answer]) -> None:
        self.add("answers.jsonl", (
            {
                "task": a.case.id, "place": a.case.place, "asked": a.case.asked, "levels": a.case.levels, "raw": a.case.raw,
                "usual": a.case.usual, "copies": a.copies, "settings": a.settings, "counts": a.counts,
                "task_json": a.case.task.to_value() if a.case.task else None,
            }
            for a in got
        ))

    def add_outcomes(self, cases: Iterable[Case]) -> None:
        self.add("outcomes.jsonl", (
            {"task": c.id, "outcome": c.outcome, "known": c.known, "void": c.void,
             "reference": c.reference.to_value() if c.reference else None}
            for c in cases if c.outcome is not None or c.void
        ))

    def load(self) -> List[Answer]:
        """The answers with their outcomes. Raises ValueError when a copy is
        not what the raw forecast and the settings give."""
        outcomes = {r["task"]: r for r in _lines(self.path / "outcomes.jsonl")}
        made = {}
        for h in self.info.get("history", []):
            for k in ("learned", "scrambled"):
                s = Settings.from_value(h[k])
                made[s.id] = s
        out = []
        for r in self.answers:
            o = outcomes.get(r["task"]) or {}
            case = Case(
                r["task"], r["place"], r["asked"], tuple(r["levels"]), tuple(r["raw"]), r["usual"], o.get("outcome"), o.get("known"),
                bool(o.get("void")), Task.from_value(r["task_json"]) if r.get("task_json") else None,
                Forecast.from_value(o["reference"]) if o.get("reference") else None,
            )
            copies = {k: tuple(r["copies"][k]) for k in COPIES}
            for k in COPIES:
                s = START if k == "frozen" else made.get(r["settings"][k])
                if s is None or not all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9) for a, b in zip(copies[k], s.apply(case))):
                    raise ValueError(f"question {r['task']}: its {k} copy is not what the raw forecast and the settings give")
            out.append(Answer(case, copies, r["settings"], bool(r["counts"])))
        return out


def summary(folder: Folder) -> Dict[str, Any]:
    """The report as one JSON object. It names no place."""
    answers = folder.load()
    v = verdict(answers)
    done = [a for a in answers if a.case.outcome is not None and a.counts]
    mean = lambda f: math.fsum(f) / len(done) if done else None  # noqa: E731
    now = folder.state()
    return {
        "v": REPORT_SCHEMA,
        "made_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "practice": folder.info.get("source") == "pack",
        "deck": folder.info.get("deck"),
        "state": v.state,
        "says": SAYS[v.state],
        "advice": advice(v.state, folder.info.get("source") == "pack"),
        "answer_rule": folder.info.get("answer_rule"),
        "weeks": v.weeks,
        "next_look": v.next_look,
        "looks": [{"weeks": x.weeks, "state": x.state, "over_frozen": x.over_frozen, "over_scrambled": x.over_scrambled, "over_usual": x.over_usual} for x in v.looks],
        "questions": len(answers),
        "with_outcome": sum(a.case.outcome is not None for a in answers),
        "waiting": sum(a.case.outcome is None and not a.case.void for a in answers),
        "error": {k: mean(quantile_score(a.case.levels, a.copies[k], a.case.outcome) for a in done) for k in COPIES},  # type: ignore[arg-type]
        "reward": {k: mean(earned(a.case, a.copies[k]) or 0.0 for a in done) for k in COPIES},
        "series": [dict(s) for s in v.series[-52:]],
        "settings": {"trust": now.learned.trust, "width": now.learned.width, "places_with_offset": len(now.learned.offsets),
                     "learned_from": now.learned.cases, "id": now.learned.id},
        # Those with an entry of their own; one in a batch cannot be counted.
        "log_entries": sum(not r.get("batched") for r in _lines(folder.path / "commits.jsonl")),
    }


def _over_usual(c: Optional[Sequence[float]]) -> str:
    return "over usual not known" if c is None else f"over usual {c[0]:+.3f} ({c[1]:+.3f} to {c[2]:+.3f})"


def words(s: Mapping[str, Any]) -> str:
    """The report in words. The last line is the answer."""
    out = [f"{s['questions']} questions, {s['with_outcome']} with an outcome, {s['waiting']} still waiting"]
    if s["practice"]:
        out.append("practice on past tasks, not your live agent")
    if s["error"]["frozen"] is not None:
        out.append("mean error, lower is better: " + ", ".join(f"{k} {s['error'][k]:.3f}" for k in COPIES))
    k = s["settings"]
    if k["learned_from"]:
        out.append(f"settings now: trust {k['trust']:.2f}, range times {k['width']:.2f}, offsets for {k['places_with_offset']} places, "
                   f"learned from {k['learned_from']} outcomes")
    else:
        out.append("nothing learned yet: the settings leave the raw forecast as it is")
    for x in s["looks"]:
        a, b = x["over_frozen"], x["over_scrambled"]
        out.append(f"week {x['weeks']}: over frozen {a[0]:+.3f} ({a[1]:+.3f} to {a[2]:+.3f}), "
                   f"over scrambled {b[0]:+.3f} ({b[1]:+.3f} to {b[2]:+.3f}), " + _over_usual(x.get("over_usual")) + f": {x['state']}")
    out.append(f"{s['weeks']} finished weeks" + (f"; the next look is at week {s['next_look']}" if s["next_look"] else "; every look is done"))
    if s["looks"] or s["state"] != CANNOT_TELL:
        out.append(s["says"])
        c = s["looks"][-1].get("over_usual") if s["looks"] else None
        own, usual = s["state"] in (BETTER, BETTER_OWN, CAREFUL), c is not None and c[1] > 0
        out.append(f"better than your own raw forecast: {'yes' if own else 'not shown'}. Better than the usual forecast: "
                   + ("yes" if usual else "not shown" if c is not None else "not known, a question lacks it"))
    if s["answer_rule"]:
        out.append(f"answers read by {s['answer_rule']}")
    out.append(s["advice"])
    out.append(f"evolve: {s['state']}")
    return "\n".join(out)


# ----------------------------------------------------------------- the runs --

LOG_WORDS = (
    "emem's public log keeps a salted trace of your private forecasts, for good. emem logs one entry for everybody's private "
    "forecasts together, also when there were none, so nobody can count yours or see when you made them. A server older than "
    "that logs one entry for each forecast, and those can be counted. No entry names a place, value, deck or account, and nobody "
    "can tie one to you without the salts emem keeps for you. Deleting the deck does not delete it."
)


def run_packs(folder: Folder, packs: Sequence[Any], agent: str = "newest", forecasts: Optional[Mapping[str, Any]] = None,
              answer_rule: Optional[str] = None) -> int:
    """Live through the packs' past tasks in time order and write the loop
    down. Returns how many tasks were left out."""
    cases, left = pack_cases(packs, agent, forecasts)
    if not cases:
        raise ValueError("no task of these packs has a forecast that is a range")
    folder.start(source="pack", deck=None, agent=agent if forecasts is None else "your forecasts", answer_rule=answer_rule,
                 first=min(c.asked for c in cases))
    state = State()
    folder.add_answers(replay(cases, "pack", state, folder.keep))
    folder.add_outcomes(cases)
    folder.save()
    return left


def questions(deck: str, *, org: Optional[str] = None, day: Optional[str] = None, http: Any = None) -> List[Dict[str, Any]]:
    """The open tasks of a private deck, each with its prompt under `input`."""
    from . import evals

    return evals.eval_set(deck, visibility="private", org=org, day=day, http=http)


def ask(folder: Folder, items: Sequence[Mapping[str, Any]], forecasts: Mapping[str, Any], now: Optional[int] = None) -> List[Answer]:
    """The three copies for each open question that has a raw forecast:
    `{task cid: {"quantiles": [...], "usual": 12.3}}`. `usual` is what the
    place usually reads then. Without it, trust stays as it is."""
    state = folder.state() if folder.info else State()
    old = {a["task"] for a in folder.answers}
    out = []
    for it in items:
        f = forecasts.get(it["id"])
        if f is None or it["id"] in old:
            continue
        t = Task.from_value(it["task"])
        if t.form.kind != "quantiles":
            raise ValueError("this deck asks for a probability; the settings need a deck that asks for a range")
        if t.lock <= (time.time() if now is None else now):
            continue
        c = Case(it["id"], t.cell, t.lock, tuple(t.form.levels), tuple(f["quantiles"]), 0.0, task=t)
        out.append(answer(replace(c, usual=float(f["usual"]) if f.get("usual") is not None else c.middle), state))
    return out


def same_rule(folder: Folder, rule: Optional[str]) -> None:
    """One loop, one way to read the agent's text: the way alone can move the
    forecasts, and the copies would then differ for another reason."""
    had = folder.info.get("answer_rule")
    if folder.info and rule != had:
        raise ValueError(f"this loop's answers were read by {had or 'a rule it does not name'} and these by {rule or 'a rule the file does not name'}. "
                         "Read them the same way, or start a new loop in another folder")


def send(folder: Folder, items: Sequence[Mapping[str, Any]], got: Sequence[Answer], http: Any = None) -> List[Dict[str, Any]]:
    """Write the answers down, then commit each raw forecast in private. An
    answer whose commit did not go through is sent again on the next run."""
    from . import evals

    folder.add_answers(got)
    raw = {a["task"]: a["raw"] for a in folder.answers}
    sent = {r["task"] for r in _lines(folder.path / "commits.jsonl")}
    out = []
    for it in items:
        if it["id"] in sent or it["id"] not in raw:
            continue
        r = evals.commit(it, {"quantiles": list(raw[it["id"]])}, http=http)
        row = {"task": it["id"], "at": int(time.time()), "lock": r.get("lock")}
        if (r.get("public_log") or {}).get("status") == "waiting":
            row["batched"] = True
        folder.add("commits.jsonl", [row])
        out.append(row)
    return out


def take(folder: Folder, rows: Sequence[Mapping[str, Any]], now: Optional[int] = None, pubkey_b32: Optional[str] = None) -> Dict[str, Any]:
    """Learn from settled rows of `export.export_private`. Each row is checked
    offline first; a row that fails stops the whole step. Settings change at
    most once a week."""
    from . import export

    now = int(time.time()) if now is None else now
    asked = {a["task"]: a for a in folder.answers}
    have = {r["task"] for r in _lines(folder.path / "outcomes.jsonl")}
    fresh = [r for r in rows if r["task"] in asked and r["task"] not in have]
    for v in export.verify(fresh, pubkey_b32=pubkey_b32):
        if v.failed():
            raise ValueError(f"the row of task {v.task} does not hold: {v.failed()[0].detail}")
    new = []
    for r in fresh:
        a = asked[r["task"]]
        if r.get("outcome") is not None and list((r.get("forecast") or {}).get("quantiles") or []) != list(a["raw"]):
            raise ValueError(f"task {r['task']}: the committed forecast is not the raw forecast in this folder")
        new.append({"task": r["task"], "outcome": r.get("outcome"), "known": now, "void": r.get("outcome") is None, "reference": r.get("reference")})
    folder.add("outcomes.jsonl", new)
    last = folder.info["history"][-1]["at"]
    due = last + WEEK_S if folder.info["tries"] else 0
    learned = False
    if now >= due:
        state = folder.state()
        learned = state.step([a.case for a in folder.load()], now, str(folder.info.get("deck")))
        if learned:
            folder.keep(now, state)
            folder.save()
    return {"new": len(new), "learned": learned, "next": None if now >= due else due}


def save_note(s: Mapping[str, Any], http: Any) -> str:
    """Keep the report as a private note of the account, where the page
    "Your agent" reads it. It holds no place and no single forecast."""
    name = "practice" if s["practice"] else hashlib.sha256(str(s["deck"]).encode()).hexdigest()[:16]
    path = f"{NOTE_PREFIX}{name}.md"
    first = f"{'Practice of an agent' if s['practice'] else 'Your agent'}: {s['state']}, {s['weeks']} finished weeks. The RLVR page reads the lines below."
    text = first + "\n\n" + json.dumps(s, indent=1) + "\n"
    http.call_tool("/mcp", "emem_memory_create", {"path": path, "file_text": text}, retry_network=True)
    return path
