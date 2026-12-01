"""Proper scores, and the reward made from them.

A port of `crates/emem-rlvr/src/score.rs`. A forecast's score S is the
quantile score (twice the mean pinball loss over the levels) or the Brier
score; lower is better. The reward is

    reward = clip((S_ref - S) / scale, -1, 1)

with S_ref the reference forecast's score on the same outcome. Abstaining
earns 0 (the reference's reward); a malformed forecast earns -1.

Every sum runs in the Rust order (levels in order, from -0.0 as Rust's
`Sum for f64` starts), so the floats here equal the Rust ones bit for bit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence, Tuple

from . import _serde
from ._common import f64, fdiv, text
from .task import Task, _json_f64, _json_f64_list

__all__ = [
    "Forecast",
    "Scored",
    "MALFORMED",
    "pinball",
    "quantile_score",
    "brier",
    "malformed",
    "score",
    "reward",
    "skill",
]

MALFORMED = -1.0
"""The reward a malformed forecast earns."""

MAX_ABS_QUANTILE = 1.0e9
"""The largest quantile magnitude a forecast may hold, as the server's
`MAX_ABS_QUANTILE`; a larger one makes the forecast malformed."""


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
    def abstain(cls) -> "Forecast":
        return cls("abstain")

    def to_value(self) -> Any:
        if self.kind == "quantiles":
            return {"quantiles": list(self.value)}
        if self.kind == "probability":
            return {"probability": self.value}
        return "abstain"

    @classmethod
    def from_value(cls, v: Any) -> "Forecast":
        name, p = _serde.variant(v, "Forecast")
        if name == "quantiles":
            return cls.quantiles(_json_f64_list(_serde.payload(name, p, "Forecast"), "quantiles"))
        if name == "probability":
            return cls.probability(_json_f64(_serde.payload(name, p, "Forecast"), "probability"))
        if name == "abstain":
            _serde.unit(name, p, "Forecast")
            return cls.abstain()
        raise ValueError(f"unknown variant `{name}`, expected one of quantiles, probability, abstain")


@dataclass(frozen=True)
class Scored:
    """The result of scoring one forecast. `status` is one of:

    - "scored": `score`, `reference_score` and `reward` are set;
    - "abstained": scored as the reference, `reference_score` and `reward`;
    - "malformed": `why` and `reward` (always MALFORMED);
    - "void": no outcome in the window, so every other field is None.

    `reward` is None exactly when the task is void, as Rust's
    `Scored::reward()` returns None."""

    status: str
    score: Optional[float] = None
    reference_score: Optional[float] = None
    reward: Optional[float] = None
    why: Optional[str] = None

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
    def malformed(cls, why: str, reward: float = MALFORMED) -> "Scored":
        return cls("malformed", why=why, reward=reward)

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
    if form.kind == "quantiles":
        return "the task asks for quantiles"
    return "the task asks for a probability"


def score(task: Task, f: Forecast, outcome: float) -> Optional[float]:
    """The proper score of a well-formed forecast for `outcome`."""
    form = task.form
    if form.kind == "quantiles" and f.kind == "quantiles":
        return quantile_score(form.levels, f.value, outcome)
    if form.kind == "probability" and f.kind == "probability":
        return brier(f.value, form.op.holds(outcome, form.threshold))  # type: ignore[union-attr,arg-type]
    return None


def _clamp(x: float, lo: float, hi: float) -> float:
    # f64::clamp: a NaN passes through.
    if x < lo:
        x = lo
    if x > hi:
        x = hi
    return x


def reward(task: Task, forecast: Forecast, reference: Forecast, outcome: Optional[float]) -> Scored:
    """Score `forecast` against `outcome` (None: void) and the reference."""
    why = malformed(task, forecast)
    if why is not None:
        return Scored.malformed(why, MALFORMED)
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
    r = _clamp(fdiv(s_ref - s, task.scale), -1.0, 1.0)
    return Scored.scored(s, s_ref, r)


def skill(results: Iterable[Scored]) -> Optional[float]:
    """Skill over a set of scored tasks, for a leaderboard:
    1 - sum(S) / sum(S_ref), each abstention counted as the reference. A ratio
    of sums, not a mean of ratios. None when nothing was scored or the
    reference was perfect throughout."""
    s, s_ref = 0.0, 0.0
    for r in results:
        if r.status == "scored":
            s += r.score  # type: ignore[operator]
            s_ref += r.reference_score  # type: ignore[operator]
        elif r.status == "abstained":
            s += r.reference_score  # type: ignore[operator]
            s_ref += r.reference_score  # type: ignore[operator]
    if s_ref > 0.0:
        return 1.0 - s / s_ref
    return None
