"""Compare two models on the same past tasks: better, worse or cannot tell.

    from ememdev.rlvr import compare
    from ememdev.rlvr.pack import Pack

    pack = Pack("test-2026-06-07")
    got = compare.compare(before, after, [pack])   # {task cid: reward}, twice
    print(compare.report(got))

The two models are compared task by task, so a day that was hard for both
does not count for either. Tasks on near days share weather, so the days are
cut into blocks of `BLOCK_DAYS` or more and the spread between blocks gives the
interval: Student's t with one degree of freedom fewer than blocks. When two
models are equal, 5 to 7 comparisons in 100 still say better or worse: 5 for
errors that are new each day, up to 7 for errors that last for days.
tools/practice_pack/compare_rate.py measures that, and how often a true gain
is found, on the open practice pack.

The rate holds for one comparison that was chosen before the scores were
seen. The best of 20 checkpoints is not such a comparison: choose it on the
development split, then compare it here once.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from .pack import Pack
from .score import floor

__all__ = ["BLOCK_DAYS", "MAX_BLOCKS", "MIN_BLOCKS", "Comparison", "Paired", "compare", "paired", "report"]

BLOCK_DAYS = 10
MAX_BLOCKS = 25
"""A longer span is cut into longer blocks, not more of them: what lasts a
week or two then counts once."""
MIN_BLOCKS = 6
"""Fewer blocks than this say nothing: the answer is `cannot tell`."""
_LEEWAY = 1e-6
BETTER, WORSE, CANNOT_TELL = "better", "worse", "cannot tell"

# Student's t: the two-sided 95 % point and the one-sided 80 % point, for 1
# to 30 degrees of freedom. Above 30 the row for 30 is used, which is wider.
_T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)
_T80 = (1.376, 1.061, 0.978, 0.941, 0.920, 0.906, 0.896, 0.889, 0.883, 0.879, 0.876, 0.873, 0.870, 0.868, 0.866,
        0.865, 0.863, 0.862, 0.861, 0.860, 0.859, 0.858, 0.858, 0.857, 0.856, 0.856, 0.855, 0.855, 0.854, 0.854)


@dataclass(frozen=True)
class Paired:
    """The mean change over the tasks, with its 95 % interval."""

    tasks: int
    blocks: int
    block_days: int
    change: float
    low: Optional[float]
    high: Optional[float]
    seen: Optional[float]
    """A true change of about this size is found 8 times in 10."""

    @property
    def verdict(self) -> str:
        if self.low is None or self.high is None:
            return CANNOT_TELL
        return BETTER if self.low > 0 else WORSE if self.high < 0 else CANNOT_TELL


@dataclass(frozen=True)
class Comparison:
    before: float
    after: float
    change: Paired
    rules: Dict[str, Tuple[float, Paired]] = field(default_factory=dict)
    """By simple rule: its mean reward, and the model after minus the rule."""
    left_out: int = 0
    """Tasks with no reward: no outcome was observed."""


def paired(days: Sequence[int], changes: Sequence[float]) -> Paired:
    """The mean of `changes`, one a task, and its interval from the spread
    between blocks of `days` (the UTC day of each task's target)."""
    if not changes or len(days) != len(changes):
        raise ValueError("one day for each change, and at least one")
    first = min(days)
    block_days = max(BLOCK_DAYS, math.ceil((max(days) - first + 1) / MAX_BLOCKS))
    blocks: Dict[int, List[float]] = defaultdict(lambda: [0.0, 0.0])
    for day, x in zip(days, changes):
        b = blocks[(day - first) // block_days]
        b[0] += x
        b[1] += 1
    n, k = len(changes), len(blocks)
    mean = math.fsum(changes) / n
    if k < MIN_BLOCKS:
        return Paired(n, k, block_days, mean, None, None, None)
    se = math.sqrt(k / (k - 1) * math.fsum((s - mean * c) ** 2 for s, c in blocks.values())) / n
    df = min(k - 1, len(_T95)) - 1
    return Paired(n, k, block_days, mean, mean - _T95[df] * se, mean + _T95[df] * se, (_T95[df] + _T80[df]) * se)


def _reward(v: object) -> Optional[float]:
    if v is None:
        return None
    x = float(v)  # type: ignore[arg-type]
    if not math.isfinite(x):
        raise ValueError("a reward is not a number")
    return x


def _in_bounds(pack: Pack, cid: str, x: float) -> None:
    """Refuse a reward that no forecast can earn on this task: under its floor,
    or above what a perfect forecast earns, S_ref / scale."""
    t = pack.task(cid)
    s_ref = pack.reward(cid, "abstain").reference_score
    if s_ref is None:
        raise ValueError(f"task {cid} has a reward, and the pack holds no outcome for it")
    low, high = floor(t), s_ref / t.scale
    if not low - _LEEWAY * max(1.0, abs(low)) <= x <= high + _LEEWAY * max(1.0, high):
        raise ValueError(f"task {cid}: no forecast earns {x:g} there, only {low:g} to {high:g}. Score the answers again")


def compare(before: Mapping[str, Optional[float]], after: Mapping[str, Optional[float]], packs: Sequence[Pack]) -> Comparison:
    """Compare two sets of rewards by task cid, both of them on the same
    tasks of `packs`, and set the second beside the simple rules."""
    if set(before) != set(after):
        raise ValueError("the two files hold different tasks: score both models on the same ones")
    of: Dict[str, Pack] = {cid: p for p in packs for cid in p.by_task}
    unknown = [c for c in before if c not in of]
    if unknown:
        raise ValueError(f"{len(unknown)} tasks are not in the pack, the first is {unknown[0]}")
    rows = [(c, _reward(before[c]), _reward(after[c])) for c in sorted(before)]
    for c, a, b in rows:
        for x in (a, b):
            if x is not None:
                _in_bounds(of[c], c, x)
    if any((a is None) != (b is None) for _, a, b in rows):
        raise ValueError("a task has a reward in one file and none in the other")
    kept = [(c, a, b) for c, a, b in rows if a is not None and b is not None]
    if not kept:
        raise ValueError("no task has a reward")
    days = [of[c].task(c).centre() // 86_400 for c, _, _ in kept]
    n = len(kept)
    rules: Dict[str, Tuple[float, Paired]] = {}
    by_rule: Dict[str, List[float]] = defaultdict(list)
    for c, _, _ in kept:
        for name, f in of[c].simple_rules(c).items():
            r = of[c].reward(c, f).reward
            if r is not None:
                by_rule[name].append(r)
    for name, rewards in by_rule.items():
        if len(rewards) == n:
            gap = [b - r for (_, _, b), r in zip(kept, rewards)]
            rules[name] = (math.fsum(rewards) / n, paired(days, gap))
    return Comparison(
        before=math.fsum(a for _, a, _ in kept) / n,
        after=math.fsum(b for _, _, b in kept) / n,
        change=paired(days, [b - a for _, a, b in kept]),
        rules=rules,
        left_out=len(rows) - n,
    )


def _range(p: Paired) -> str:
    return "no interval" if p.low is None else f"95 % interval {p.low:+.3f} to {p.high:+.3f}"


def report(c: Comparison) -> str:
    """The comparison in words. The last line is the answer."""
    d = c.change
    out = [f"{d.tasks} tasks in {d.blocks} blocks of {d.block_days} days" + (f"; {c.left_out} with no outcome left out" if c.left_out else "")]
    out.append(f"mean reward before {c.before:+.3f}, after {c.after:+.3f}")
    out.append(f"change {d.change:+.3f}, {_range(d)}")
    if c.rules:
        out.append("the model after, beside rules that need no training:")
        for name, (mean, p) in c.rules.items():
            out.append(f"  {RULES[name]}: {mean:+.3f}; the model is {p.change:+.3f} from it, {_range(p)}: {p.verdict}")
    if d.seen is None:
        out.append(f"{MIN_BLOCKS} blocks are the least for an answer. Score more days.")
    elif d.verdict == CANNOT_TELL:
        out.append(f"these tasks show a true change of about {d.seen:.3f} 8 times in 10; a smaller one needs more days")
    out.append(f"two equal models are called different 5 to 7 times in 100, for one comparison chosen beforehand")
    out.append(f"after training: {d.verdict}")
    return "\n".join(out)


RULES = {
    "usual": "the usual weather",
    "newest": "the newest reading, with the usual spread",
    "moved_usual": "the usual weather, moved by part of the newest anomaly",
}
