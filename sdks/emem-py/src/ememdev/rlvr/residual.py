"""A forecast's error, for keeping a learned simulator in step with the
outcomes: the residual and the probability integral transform (PIT).

A port of `emem_rlvr::residual` (rule `emem.rlvr.pit.v1`), which the
release 7.1 engine serves on training lines. Neither value is part of a
reward or of any signed record; both come from the forecast and the outcome
a reward already cites, so anyone can compute them again.

- Residual: for a quantile forecast, the outcome minus the forecast's
  median; for a probability forecast, 1 if the event happened, else 0,
  minus the probability.
- PIT: for a quantile forecast, the forecast's cumulative probability at
  the outcome. A probability forecast has no PIT.

The quantile function is the straight lines through (level, quantile). The
median is its value at 0.5. When 0.5 is outside the levels there is no
median, and `residual` returns None, so no PIT is given either. The PIT is
the level at which the function reaches the outcome. Below the lowest
quantile `pit_range` is [0, lowest level], above the highest [highest
level, 1], and where several quantiles equal the outcome [first, last of
their levels]; `pit` is then the midpoint of `pit_range`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from .score import Forecast, malformed
from .task import Task

__all__ = ["PIT_RULE", "Residual", "quantile_at", "pit_range", "residual"]

PIT_RULE = "emem.rlvr.pit.v1"


@dataclass(frozen=True)
class Residual:
    residual: float
    median: Optional[float]
    pit: Optional[float]
    pit_range: Optional[Tuple[float, float]]

    def to_value(self) -> dict:
        return {
            "residual": self.residual,
            "median": self.median,
            "pit": self.pit,
            "pit_range": list(self.pit_range) if self.pit_range is not None else None,
            "pit_rule": PIT_RULE,
        }


def quantile_at(levels: Sequence[float], q: Sequence[float], tau: float) -> Optional[float]:
    """The quantile function through (levels[i], q[i]) at level `tau`, or
    None when `tau` is outside the levels."""
    if len(levels) != len(q) or not levels:
        return None
    for i, lv in enumerate(levels):
        if lv == tau:
            return q[i]
    for i in range(len(levels) - 1):
        l0, l1 = levels[i], levels[i + 1]
        if l0 < tau < l1:
            q0, q1 = q[i], q[i + 1]
            return q0 + (q1 - q0) * (tau - l0) / (l1 - l0)
    return None


def pit_range(levels: Sequence[float], q: Sequence[float], y: float) -> Optional[Tuple[float, float]]:
    """The levels at which the quantile function reaches `y`, with the
    tails as the module says. `q` is non-decreasing and as long as `levels`."""
    n = len(q)
    if n == 0 or len(levels) != n or not math.isfinite(y):
        return None
    if y < q[0]:
        return (0.0, levels[0])
    if y > q[-1]:
        return (levels[-1], 1.0)
    hits = [i for i, v in enumerate(q) if v == y]
    if hits:
        return (levels[hits[0]], levels[hits[-1]])
    for i in range(n - 1):
        if q[i] < y < q[i + 1]:
            p = levels[i] + (levels[i + 1] - levels[i]) * (y - q[i]) / (q[i + 1] - q[i])
            return (p, p)
    return None


def residual(task: Task, f: Forecast, outcome: float) -> Optional[Residual]:
    """The residual and PIT of a well-formed forecast for `outcome`; None
    for an abstention, a malformed forecast or an outcome that is not a
    number."""
    if outcome is None or not math.isfinite(outcome) or malformed(task, f) is not None:
        return None
    form = task.form
    if form.kind == "quantiles" and f.kind == "quantiles":
        median = quantile_at(form.levels, f.value, 0.5)
        rng = pit_range(form.levels, f.value, outcome)
        if median is None or rng is None:
            return None
        return Residual(outcome - median, median, (rng[0] + rng[1]) / 2.0, rng)
    if form.kind == "probability" and f.kind == "probability":
        happened = 1.0 if form.op.holds(outcome, form.threshold) else 0.0  # type: ignore[union-attr,arg-type]
        return Residual(happened - f.value, None, None, None)
    return None
