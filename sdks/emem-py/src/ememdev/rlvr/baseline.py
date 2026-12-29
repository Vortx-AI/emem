"""Reference forecasts, made only from readings valid before the lock.

A port of `crates/emem-rlvr/src/baseline.rs`. Every reference drops every
reading valid at or after the task's lock before looking, so a reference
can never see the outcome it is scored on.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from ._common import fdiv, total_key, trem
from .anchor import days_from_civil
from .score import Forecast
from .task import Reading, Task

__all__ = ["MIN_CLIMATOLOGY", "MOVED_USUAL_FACTOR", "moved_usual", "reference", "quantile7", "shift_years", "civil_from_days"]

MIN_CLIMATOLOGY = 10
"""Fewer past readings than this make no climatology."""

MOVED_USUAL_FACTOR = 0.4
"""The part of the newest anomaly `moved_usual` keeps: the best of 0, 0.05 to
1 by mean reward on the train split of the open practice pack (5,852 tasks,
mean reward 0.091), chosen on no other split. With an older newest reading it
is too much: on era5-t2m-72h-v2, ten days before the target, the rule loses to
the usual weather."""


def moved_usual(usual: Forecast, newest: Optional[float], factor: float = MOVED_USUAL_FACTOR) -> Forecast:
    """The simple rule to beat: the usual weather, every quantile moved by
    `factor` times the newest anomaly (the newest reading minus the usual
    median). With no reading, or a forecast that is not quantiles, it is the
    usual weather as it stands. A model that does not beat it has not learned
    more than one line of arithmetic."""
    if usual.kind != "quantiles" or newest is None:
        return usual
    move = factor * (newest - quantile7(sorted(usual.value), 0.5))
    return Forecast.quantiles([q + move for q in usual.value])


def reference(task: Task, history: Sequence[Reading]) -> Optional[Forecast]:
    """The task's reference forecast, or None when the history cannot make
    one (a deck does not issue such a task)."""
    before = [r for r in history if r.valid < task.lock and math.isfinite(r.value)]
    if task.reference.kind == "persistence":
        return _persistence(task, before)
    if task.reference.kind == "available_persistence":
        by = task.lock - task.reference.latency_s  # type: ignore[operator]
        return _persistence(task, [r for r in before if r.valid < by])
    return _climatology(task, before, task.reference.years, task.reference.half_width_days)  # type: ignore[arg-type]


def _persistence(task: Task, before: List[Reading]) -> Optional[Forecast]:
    if not before:
        return None
    last = max(before, key=lambda r: (r.valid, total_key(r.value)))
    if task.form.kind == "quantiles":
        return Forecast.quantiles([last.value] * len(task.form.levels))
    if task.form.kind == "ensemble":
        return Forecast.ensemble([last.value] * task.form.members)  # type: ignore[operator]
    hit = task.form.op.holds(last.value, task.form.threshold)  # type: ignore[union-attr,arg-type]
    return Forecast.probability(1.0 if hit else 0.0)


def _climatology(task: Task, before: List[Reading], years: int, half_width_days: int) -> Optional[Forecast]:
    centre = task.centre()
    half = half_width_days * 86_400
    values: List[float] = []
    for k in range(1, years + 1):
        c = shift_years(centre, -k)
        values.extend(r.value for r in before if c - half <= r.valid <= c + half)
    if len(values) < MIN_CLIMATOLOGY:
        return None
    values.sort(key=total_key)
    if task.form.kind == "quantiles":
        return Forecast.quantiles([quantile7(values, p) for p in task.form.levels])
    if task.form.kind == "ensemble":
        # Every reading, sorted: its fair CRPS estimates the climatology's
        # CRPS whatever its size.
        return Forecast.ensemble(values)
    op, threshold = task.form.op, task.form.threshold
    hits = sum(1 for v in values if op.holds(v, threshold))  # type: ignore[union-attr,arg-type]
    return Forecast.probability(fdiv(float(hits), float(len(values))))


def _as_usize(h: float) -> int:
    # Rust's `as usize` saturates: NaN and negatives give 0.
    if math.isnan(h) or h <= 0.0:
        return 0
    if math.isinf(h):
        return (1 << 64) - 1
    return min(int(h), (1 << 64) - 1)


def quantile7(sorted_values: Sequence[float], p: float) -> float:
    """The empirical quantile of sorted values, linear between order
    statistics (Hyndman and Fan type 7, numpy's default)."""
    n = len(sorted_values)
    h = float(n - 1) * p
    lo = _as_usize(math.floor(h)) if math.isfinite(h) else _as_usize(h)
    hi = min(lo + 1, n - 1)
    a = sorted_values[lo]
    return a + (h - float(lo)) * (sorted_values[hi] - a)


def shift_years(t: int, k: int) -> int:
    """The same calendar instant `k` years away; 29 February becomes 28
    February in a year without it."""
    days, secs = t // 86_400, t % 86_400
    y, m, d = civil_from_days(days)
    y2 = y + k
    leap = (trem(y2, 4) == 0 and trem(y2, 100) != 0) or trem(y2, 400) == 0
    d2 = 28 if (m == 2 and d == 29 and not leap) else d
    return days_from_civil(y2, m, d2) * 86_400 + secs


def civil_from_days(z: int) -> Tuple[int, int, int]:
    """The proleptic Gregorian date of a day count since 1970-01-01."""
    z = z + 719_468
    era = z // 146_097
    doe = z - era * 146_097
    yoe = (doe - doe // 1_460 + doe // 36_524 - doe // 146_096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    y = yoe + era * 400 + (1 if m <= 2 else 0)
    return (y, m, d)
