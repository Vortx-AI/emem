"""The framework-neutral part of the adapters: one replay task per episode,
from a pack, scored by the pack's own recipe."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from ..evals import parse_answer
from ..pack import Pack
from ..score import Forecast, Scored, floor

__all__ = ["PackEnv", "StepResult", "score_reply"]


@dataclass
class StepResult:
    """One scored answer."""

    task: str
    reward: Optional[float]
    """None for a void task: no observation fell in its window."""
    status: str
    forecast: Any
    score: Optional[float] = None
    reference_score: Optional[float] = None
    why: Optional[str] = None
    info: Dict[str, Any] = field(default_factory=dict)


def _forecast_of(pack: Pack, cid: str, answer: Any) -> Optional[Forecast]:
    """A forecast from a reply: a forecast value as it is, else text read by
    `evals.parse_answer`'s fixed rule. None: the reply is no forecast."""
    if isinstance(answer, Forecast):
        return answer
    if isinstance(answer, str):
        s = answer.strip()
        answer = "abstain" if s.lower() == "abstain" else parse_answer(s, pack.item(cid))
    if answer is None:
        return None
    # The reply is the policy's own: whatever it holds, it is scored.
    try:
        return Forecast.from_value(answer)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def score_reply(pack: Pack, cid: str, answer: Any) -> StepResult:
    """Score a reply (text or a forecast value) to task `cid`.

    A reply that holds no forecast scores -1, as a forecast that does not fit
    the task does (a version 2 task's floor), unless the task is void (no
    reward either way). No reply raises."""
    f = _forecast_of(pack, cid, answer)
    if f is None:
        s: Scored = pack.reward(cid, "abstain")
        if s.status == "void":
            return StepResult(cid, None, "void", None)
        return StepResult(
            cid, floor(pack.task(cid)), "unparsed", None, why="the reply holds no forecast this task's form reads"
        )
    s = pack.reward(cid, f)
    return StepResult(cid, s.reward, s.status, f.to_value(), s.score, s.reference_score, s.why)


class PackEnv:
    """One replay task per episode, drawn from one split of a pack.

    `reset(seed=n)` draws a task by a seeded draw, or takes `task=<cid>`,
    which must be one of the env's own tasks. With neither, the env walks its
    tasks in order from a random start. The observation is `Pack.observation` plus the `prompt` text. `step`
    takes a reply and ends the episode with its reward. Nothing here calls
    emem: the reward is the pack's `rlvr_replay_reward@1`."""

    def __init__(self, pack: Any, split: Optional[str] = "train", tasks: Optional[List[str]] = None) -> None:
        self.pack = pack if isinstance(pack, Pack) else Pack(pack)
        mine = self.pack.task_ids(split=split)
        self.tasks = list(tasks) if tasks is not None else mine
        if not self.tasks:
            raise ValueError(f"the pack holds no resolved task in split {split!r}")
        if not set(self.tasks) <= set(mine):
            raise ValueError(f"a task given is not a resolved task of split {split!r}")
        self.split = split
        self._start = random.randrange(len(self.tasks))
        self.current: Optional[str] = None
        self.steps = 0

    def reset(self, seed: Optional[int] = None, task: Optional[str] = None) -> Dict[str, Any]:
        if task is None:
            at = (self._start + self.steps) % len(self.tasks)
            task = random.Random(seed).choice(self.tasks) if seed is not None else self.tasks[at]
        if task not in self.tasks:
            raise KeyError(f"task {task} is not one of this env's tasks (split {self.split!r})")
        self.current = task
        obs = self.pack.observation(task)
        obs["prompt"] = self.pack.prompt(task)
        return obs

    def step(self, answer: Any) -> StepResult:
        if self.current is None:
            raise RuntimeError("step before reset")
        r = score_reply(self.pack, self.current, answer)
        self.steps += 1
        self.current = None
        return r

    def rows(self) -> List[Mapping[str, Any]]:
        """One row per task: id, prompt and the task, for a dataset."""
        return [{"id": c, "prompt": self.pack.prompt(c), "task": c, "split": self.split} for c in self.tasks]
