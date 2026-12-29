"""Proper scores, and the reward made from them.

A port of `crates/emem-rlvr/src/score.rs`. A forecast's score S is the
quantile score (twice the mean pinball loss over the levels, the weighted
interval score when the levels pair around 0.5), the Brier score, or for an
ensemble the CRPS of its members' empirical distribution; lower is better. A version 1 task is scored by
`rlvr_reward@1`,

    reward = clip((S_ref - S) / scale, -1, 1)

and a version 2 task by `rlvr_reward@2`, with the floor L its rule names,

    reward = max(L, (S_ref - S) / scale)

or by `rlvr_reward@3`, which is @2 except that quantiles that decrease are
sorted and then scored, where @2 gives them the floor,

The proposed `rlvr_reward@4` (`limited_reward`, named by no deck) holds
every quantile, the reference and the outcome to limits the task names, and
pays (S_ref - S) / scale with no floor and no clip,

with S_ref the reference forecast's score on the same outcome. Abstaining
earns 0 (the reference's reward); a malformed forecast earns -1 under @1
and L under @2 and @3.

Every sum runs in the Rust order (levels in order, from -0.0 as Rust's
`Sum for f64` starts), so the floats here equal the Rust ones bit for bit.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from . import _serde
from ._common import f64, fdiv, text, total_key
from .task import REWARD_2, REWARD_3, REWARD_4, RewardRule, Task, TaskError, _json_f64, _json_f64_list, fmax

__all__ = [
    "Forecast",
    "Scored",
    "MALFORMED",
    "pinball",
    "quantile_score",
    "brier",
    "ensemble_crps",
    "ensemble_levels",
    "MAX_ABS_QUANTILE",
    "floor",
    "recipe",
    "unrevealed",
    "unrevealed_for",
    "raw_reward",
    "bound",
    "is_reward_2",
    "is_reward_3",
    "is_reward_4",
    "hold",
    "share",
    "top",
    "check_limits",
    "limited_reward",
    "UNREVEALED",
    "malformed",
    "score",
    "reward",
    "skill",
    "skill_counts",
]

MALFORMED = -1.0
"""The reward a malformed forecast earns under `rlvr_reward@1`."""

MAX_ABS_QUANTILE = 1e9
"""The largest magnitude a quantile or an ensemble member may have; beyond
it a forecast is malformed, so no score is infinite or not a number."""

UNREVEALED = "unrevealed: the agent sealed this commit itself and did not reveal it before its reveal window closed, so it scores as a malformed forecast"



@dataclass(frozen=True)
class Forecast:
    """What an agent sent: quantiles (one value per level, non-decreasing),
    a probability in [0, 1], or nothing (abstain)."""

    kind: str
    value: Any = None

    def __post_init__(self) -> None:
        if self.kind == "quantiles":
            if isinstance(self.value, (str, bytes)) or self.value is None:
                raise TypeError("quantiles must be a sequence of numbers")
            object.__setattr__(self, "value", tuple(f64(x, "quantile") for x in self.value))
        elif self.kind == "probability":
            object.__setattr__(self, "value", f64(self.value, "probability"))
        elif self.kind == "ensemble":
            if isinstance(self.value, (str, bytes)) or self.value is None:
                raise TypeError("an ensemble must be a sequence of numbers")
            object.__setattr__(self, "value", tuple(f64(x, "member") for x in self.value))
        elif self.kind == "abstain":
            if self.value is not None:
                raise ValueError("an abstention carries no value")
        else:
            raise ValueError(f"unknown forecast {self.kind!r}")

    @classmethod
    def quantiles(cls, values: Iterable[float]) -> "Forecast":
        return cls("quantiles", tuple(values))

    @classmethod
    def probability(cls, p: float) -> "Forecast":
        return cls("probability", p)

    @classmethod
    def ensemble(cls, values: Iterable[float]) -> "Forecast":
        return cls("ensemble", tuple(values))

    @classmethod
    def abstain(cls) -> "Forecast":
        return cls("abstain")

    def to_value(self) -> Any:
        if self.kind == "quantiles":
            return {"quantiles": list(self.value)}
        if self.kind == "probability":
            return {"probability": self.value}
        if self.kind == "ensemble":
            return {"ensemble": list(self.value)}
        return "abstain"

    @classmethod
    def from_value(cls, v: Any) -> "Forecast":
        name, p = _serde.variant(v, "Forecast")
        if name == "quantiles":
            return cls.quantiles(_json_f64_list(_serde.payload(name, p, "Forecast"), "quantiles"))
        if name == "probability":
            return cls.probability(_json_f64(_serde.payload(name, p, "Forecast"), "probability"))
        if name == "ensemble":
            return cls.ensemble(_json_f64_list(_serde.payload(name, p, "Forecast"), "ensemble"))
        if name == "abstain":
            _serde.unit(name, p, "Forecast")
            return cls.abstain()
        raise ValueError(f"unknown variant `{name}`, expected one of quantiles, probability, ensemble, abstain")


@dataclass(frozen=True)
class Scored:
    """The result of scoring one forecast. `status` is one of:

    - "scored": `score`, `reference_score` and `reward` are set;
    - "abstained": scored as the reference, `reference_score` and `reward`;
    - "malformed": `why` and `reward` (MALFORMED under @1, the floor under @2);
    - "void": no outcome in the window, so every other field is None.

    `reward` is None exactly when the task is void, as Rust's
    `Scored::reward()` returns None."""

    status: str
    score: Optional[float] = None
    reference_score: Optional[float] = None
    reward: Optional[float] = None
    why: Optional[str] = None
    counts: Optional[Tuple[float, float]] = field(default=None, compare=False, repr=False)
    """For a malformed forecast whose outcome is known: the (S, S_ref) that
    `skill` counts, S = S_ref - reward * scale, as the server's board does. Not
    part of the signed result, so `to_value` leaves it out."""

    def __post_init__(self) -> None:
        need = {
            "scored": ("score", "reference_score", "reward"),
            "abstained": ("reference_score", "reward"),
            "malformed": ("why", "reward"),
            "void": (),
        }.get(self.status)
        if need is None:
            raise ValueError(f"unknown status {self.status!r}")
        for name in ("score", "reference_score", "reward", "why"):
            v = getattr(self, name)
            if name in need:
                if v is None:
                    raise ValueError(f"a {self.status} result needs {name}")
                if name == "why":
                    text(v, "why")
                else:
                    object.__setattr__(self, name, f64(v, name))
            elif v is not None:
                raise ValueError(f"a {self.status} result has no {name}")

    @classmethod
    def scored(cls, score: float, reference_score: float, reward: float) -> "Scored":
        return cls("scored", score=score, reference_score=reference_score, reward=reward)

    @classmethod
    def abstained(cls, reference_score: float, reward: float) -> "Scored":
        return cls("abstained", reference_score=reference_score, reward=reward)

    @classmethod
    def malformed(cls, why: str, reward: float = MALFORMED, counts: Optional[Tuple[float, float]] = None) -> "Scored":
        return cls("malformed", why=why, reward=reward, counts=counts)

    @classmethod
    def void(cls) -> "Scored":
        return cls("void")

    def to_value(self) -> Any:
        """As serde writes it: internally tagged by `status`."""
        out: dict = {"status": self.status}
        if self.status == "scored":
            out.update(score=self.score, reference_score=self.reference_score, reward=self.reward)
        elif self.status == "abstained":
            out.update(reference_score=self.reference_score, reward=self.reward)
        elif self.status == "malformed":
            out.update(why=self.why, reward=self.reward)
        return out


def pinball(tau: float, q: float, y: float) -> float:
    """Pinball loss of quantile `q` at level `tau` for outcome `y`."""
    if y >= q:
        return tau * (y - q)
    return (1.0 - tau) * (q - y)


def quantile_score(levels: Sequence[float], quantiles: Sequence[float], y: float) -> float:
    """Twice the mean pinball loss over the levels. A point forecast at the
    levels 0.1, 0.5 and 0.9 scores its absolute error."""
    total = -0.0
    for tau, q in zip(levels, quantiles):
        total += pinball(tau, q, y)
    return fdiv(2.0 * total, float(len(levels)))


def ensemble_crps(members: Sequence[float], y: float) -> Optional[float]:
    """The CRPS of an ensemble's empirical distribution for outcome `y`:
    a / m - b / (2 m m), a = sum |x_i - y|, b = sum_i sum_j |x_i - x_j|,
    over the members sorted by value, each sum in that order (i outer, j
    inner). With the members sorted it is the quantile score at the levels
    (i - 1/2) / m, so it is proper for the ensemble sent. The fair CRPS
    (b / (2 m (m - 1))) is not used: two members placed at -1000 and 1000
    score 0 under it at any outcome between them. None for no members."""
    m = len(members)
    if m == 0:
        return None
    x = sorted((float(v) for v in members), key=total_key)
    a = -0.0
    for v in x:
        a += abs(v - y)
    b = -0.0
    for xi in x:
        inner = -0.0
        for xj in x:
            inner += abs(xi - xj)
        b += inner
    mf = float(m)
    return fdiv(a, mf) - fdiv(b, 2.0 * mf * mf)


def ensemble_levels(m: int) -> Tuple[float, ...]:
    """The levels (i - 1/2) / m, i = 1 to m, at which `ensemble_crps` is the
    quantile score of m sorted members."""
    return tuple(fdiv(float(i) - 0.5, float(m)) for i in range(1, m + 1))


def brier(p: float, happened: bool) -> float:
    """Brier score of probability `p` for an event that did or did not happen."""
    o = 1.0 if happened else 0.0
    return (p - o) * (p - o)


def malformed(task: Task, f: Forecast) -> Optional[str]:
    """Why a forecast does not fit the task, if it does not."""
    if f.kind == "abstain":
        return None
    form = task.form
    if form.kind == "quantiles" and f.kind == "quantiles":
        q: Tuple[float, ...] = f.value
        if len(q) != len(form.levels):
            return f"{len(q)} quantiles for {len(form.levels)} levels"
        if not all(math.isfinite(v) for v in q):
            return "a quantile that is not a finite number"
        if any(abs(v) > MAX_ABS_QUANTILE for v in q):
            return "a quantile beyond 1e9 in magnitude"
        if not all(a <= b for a, b in zip(q, q[1:])):
            return "quantiles that decrease"
        return None
    if form.kind == "probability" and f.kind == "probability":
        p = f.value
        if math.isfinite(p) and 0.0 <= p <= 1.0:
            return None
        return "a probability outside [0, 1]"
    if form.kind == "ensemble" and f.kind == "ensemble":
        x: Tuple[float, ...] = f.value
        if len(x) != form.members:
            return f"{len(x)} members for an ensemble of {form.members}"
        if not all(math.isfinite(v) for v in x):
            return "a member that is not a finite number"
        if any(abs(v) > MAX_ABS_QUANTILE for v in x):
            return "a member beyond 1e9 in magnitude"
        return None
    if form.kind == "quantiles":
        return "the task asks for quantiles"
    if form.kind == "ensemble":
        return "the task asks for an ensemble"
    return "the task asks for a probability"


def score(task: Task, f: Forecast, outcome: float) -> Optional[float]:
    """The proper score of a well-formed forecast for `outcome`."""
    form = task.form
    if form.kind == "quantiles" and f.kind == "quantiles":
        return quantile_score(form.levels, f.value, outcome)
    if form.kind == "probability" and f.kind == "probability":
        return brier(f.value, form.op.holds(outcome, form.threshold))  # type: ignore[union-attr,arg-type]
    if form.kind == "ensemble" and f.kind == "ensemble":
        return ensemble_crps(f.value, outcome)
    return None


def floor(task: Task) -> float:
    """What a malformed or unrevealed commit to `task` earns: -1 under
    `rlvr_reward@1`, the task's floor under `rlvr_reward@2` and `@3`."""
    return MALFORMED if task.reward is None else task.reward.floor


def recipe(task: Task) -> str:
    """The recipe that scores `task`."""
    return "rlvr_reward@1" if task.reward is None else task.reward.recipe


def is_reward_2(task: Task) -> bool:
    return task.reward is not None and task.reward.recipe == REWARD_2


def is_reward_3(task: Task) -> bool:
    return task.reward is not None and task.reward.recipe == REWARD_3


def is_reward_4(task: Task) -> bool:
    return task.reward is not None and task.reward.recipe == REWARD_4


def unrevealed() -> "Scored":
    """A seal-only commit not revealed by the outcome read, under @1."""
    return Scored.malformed(UNREVEALED, MALFORMED)


def unrevealed_for(task: Task) -> "Scored":
    """`unrevealed` for any task: the reward is `floor(task)`."""
    return Scored.malformed(UNREVEALED, floor(task))


def _clamp(x: float, lo: float, hi: float) -> float:
    # f64::clamp: a NaN passes through.
    if x < lo:
        x = lo
    if x > hi:
        x = hi
    return x


def reward(task: Task, forecast: Forecast, reference: Forecast, outcome: Optional[float]) -> Scored:
    """Score `forecast` against `outcome` (None: void) and the reference."""
    if is_reward_4(task):
        return limited_reward(task, forecast, reference, outcome)
    if forecast.kind == "quantiles" and is_reward_3(task):
        forecast = Forecast.quantiles(sorted(forecast.value, key=total_key))
    why = malformed(task, forecast)
    if why is not None:
        ref = None if outcome is None else score(task, reference, float(outcome))
        return Scored.malformed(why, floor(task), None if ref is None else (ref - floor(task) * task.scale, ref))
    if outcome is None:
        return Scored.void()
    y = float(outcome)
    s_ref = score(task, reference, y)
    if s_ref is None:
        # A reference that does not fit its own task is the deck's fault, and
        # no forecast is scored against it.
        return Scored.void()
    if forecast.kind == "abstain":
        return Scored.abstained(s_ref, 0.0)
    s = score(task, forecast, y)
    if s is None:
        s = math.inf
    raw = fdiv(s_ref - s, task.scale)
    r = _clamp(raw, -1.0, 1.0) if task.reward is None else fmax(raw, task.reward.floor)
    return Scored.scored(s, s_ref, r)


def hold(x: float, limits: Tuple[float, float]) -> float:
    """`x`, or the limit it is beyond."""
    return _clamp(x, limits[0], limits[1])


def share(levels: Sequence[float]) -> float:
    """Twice the larger of the mean level and 1 less it: 1 for levels that
    pair around 0.5."""
    a = -0.0
    for tau in levels:
        a += tau
    n = float(len(levels))
    return fdiv(2.0 * fmax(a, n - a), n)


def top(levels: Sequence[float], limits: Tuple[float, float], scale: float) -> float:
    """The most a forecast can earn under `rlvr_reward@4`, and lose."""
    return fdiv(share(levels) * (limits[1] - limits[0]), scale)


def check_limits(task: Task) -> None:
    """Raise unless `task` is a whole `rlvr_reward@4` task: quantiles, two
    limits in order, and a floor no higher than the least pay (`-top`), so
    that no outcome makes a commit better hidden than shown. `Task.validate`
    refuses `rlvr_reward@4`: no deck may name a recipe that is only proposed."""
    r = task.reward
    if not is_reward_4(task) or r.limits is None or task.form.kind != "quantiles":  # type: ignore[union-attr]
        raise TaskError.Reward()
    dataclasses.replace(task, reward=RewardRule(REWARD_3, r.floor)).validate()  # type: ignore[union-attr]
    lo, hi = r.limits  # type: ignore[union-attr]
    if not (abs(lo) <= MAX_ABS_QUANTILE and abs(hi) <= MAX_ABS_QUANTILE and lo < hi):
        raise TaskError.Reward()
    if not r.floor <= -top(task.form.levels, r.limits, task.scale):  # type: ignore[union-attr]
        raise TaskError.Reward()


def limited_reward(task: Task, forecast: Forecast, reference: Forecast, outcome: Optional[float]) -> Scored:
    """`rlvr_reward@4`: hold every quantile, the reference's and the outcome
    to the task's limits, then pay (S_ref - S) / scale. A decreasing set
    of quantiles is not malformed: it is sorted before it is scored, as under
    `rlvr_reward@3`, which never lowers what it earns."""
    check_limits(task)
    levels, limits = task.form.levels, task.reward.limits  # type: ignore[union-attr]
    n = len(levels)
    if forecast.kind not in ("quantiles", "abstain"):
        why = "the task asks for quantiles"
    elif forecast.kind == "quantiles" and len(forecast.value) != n:
        why = f"{len(forecast.value)} quantiles for {n} levels"
    elif forecast.kind == "quantiles" and not all(math.isfinite(v) for v in forecast.value):
        why = "a quantile that is not a finite number"
    else:
        why = None

    def held(values: Sequence[float]) -> float:
        return quantile_score(levels, sorted((hold(v, limits) for v in values), key=total_key), hold(float(outcome), limits))  # type: ignore[arg-type]

    fits = reference.kind == "quantiles" and len(reference.value) == n
    if why is not None:
        ref = held(reference.value) if outcome is not None and fits else None
        return Scored.malformed(why, floor(task), None if ref is None else (ref - floor(task) * task.scale, ref))
    if outcome is None or not fits:
        return Scored.void()
    s_ref = held(reference.value)
    if forecast.kind == "abstain":
        return Scored.abstained(s_ref, 0.0)
    s = held(forecast.value)
    return Scored.scored(s, s_ref, fdiv(s_ref - s, task.scale))


def raw_reward(task: Task, scored: Scored) -> Optional[float]:
    """(S_ref - S) / scale for a scored forecast, before the recipe's bound;
    None for anything else. Served beside a signed reward, never signed."""
    if scored.status != "scored":
        return None
    return fdiv(scored.reference_score - scored.score, task.scale)  # type: ignore[operator]


def bound(task: Task, scored: Scored) -> Optional[bool]:
    """Whether the recipe's bound moved the reward: the clip to [-1, 1]
    under @1, the floor under @2 and @3, never under @4. None for anything but a scored forecast."""
    raw = raw_reward(task, scored)
    if raw is None:
        return None
    if task.reward is None:
        return not (-1.0 <= raw <= 1.0)
    if is_reward_4(task):
        return False
    return raw < task.reward.floor


def skill(results: Iterable[Scored]) -> Optional[float]:
    """Skill over a set of scored tasks, for a leaderboard:
    1 - sum(S) / sum(S_ref), each abstention counted as the reference and each
    malformed forecast at the recipe's floor, S = S_ref - floor * scale, as the
    server's board counts it, so a bad forecast sent malformed gains only what
    it lost beyond the floor (one scale under `rlvr_reward@1`). A ratio of sums, not a mean of ratios. None when nothing was scored or the
    reference was perfect throughout. `skill_counts` says how many were counted
    so."""
    return skill_counts(results)[0]


def skill_counts(results: Iterable[Scored]) -> Tuple[Optional[float], int, int]:
    """`skill`, how many malformed forecasts it counts at the floor, and how
    many it had to leave out because the result does not say what the reference
    scored: one read back from JSON, or one never revealed. With any left out,
    the skill is too high: compare on the mean reward."""
    pairs: List[Tuple[float, float]] = []
    at_floor = left_out = 0
    for r in results:
        if r.status == "scored":
            pairs.append((r.score, r.reference_score))  # type: ignore[arg-type]
        elif r.status == "abstained":
            pairs.append((r.reference_score, r.reference_score))  # type: ignore[arg-type]
        elif r.status == "malformed" and r.counts is not None:
            pairs.append(r.counts)
            at_floor += 1
        elif r.status == "malformed":
            left_out += 1
    s, s_ref = 0.0, 0.0
    for a, b in pairs:
        s += a
        s_ref += b
    return (1.0 - s / s_ref if s_ref > 0.0 else None), at_floor, left_out
