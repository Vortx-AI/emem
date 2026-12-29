"""The framework-neutral part of the adapters: one replay task per episode,
from a pack, scored by the pack's own recipe."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from ..answers import ANSWER_RULE, read_answer
from ..claims import grounded_reward
from ..notice import say_notice
from ..pack import Pack
from ..score import Forecast, Scored, floor

__all__ = ["PackEnv", "StepResult", "forecast_part", "score_reply"]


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
    answer_rule: Optional[str] = None
    """The rule that read the text. None: the answer was no text."""
    info: Dict[str, Any] = field(default_factory=dict)
    grounded: Optional[float] = None
    """With `cite`: `grounded_step_reward@2` of the claims in the reply. It is
    reported beside `reward` and never added to it."""


def forecast_part(answer: Any) -> Any:
    """A reply to a prompt with `cite`, without its `claims`: what
    `rlvr_answer@1` reads as the forecast too. Anything else is returned as
    it is."""
    if not isinstance(answer, str) or '"claims"' not in answer:
        return answer
    try:
        j = json.loads(answer)
    except (ValueError, RecursionError):
        return answer
    if not isinstance(j, dict) or "claims" not in j:
        return answer
    del j["claims"]
    return json.dumps(j)


def _forecast_of(pack: Pack, cid: str, answer: Any, rule: str) -> Optional[Forecast]:
    """A forecast from a reply: a forecast value as it is, else text read by
    the fixed rule `rule`. None: the reply is no forecast."""
    if isinstance(answer, Forecast):
        return answer
    if isinstance(answer, str):
        answer = read_answer(answer, pack.item(cid), rule)
    if answer is None:
        return None
    # The reply is the policy's own: whatever it holds, it is scored.
    try:
        return Forecast.from_value(answer)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def score_reply(pack: Pack, cid: str, answer: Any, rule: str = ANSWER_RULE) -> StepResult:
    """Score a reply (text or a forecast value) to task `cid`.

    A reply that holds no forecast scores -1, as a forecast that does not fit
    the task does (a version 2 task's floor), unless the task is void (no
    reward either way). No reply raises. `rule` names the rule that reads
    text; `rlvr_answer@1` repeats a result made before ememdev 2.5.3."""
    read_by = rule if isinstance(answer, str) else None
    f = _forecast_of(pack, cid, answer, rule)
    if f is None:
        s: Scored = pack.reward(cid, "abstain")
        if s.status == "void":
            return StepResult(cid, None, "void", None, answer_rule=read_by)
        return StepResult(
            cid, floor(pack.task(cid)), "unparsed", None, why="the reply holds no forecast this task's form reads",
            answer_rule=read_by,
        )
    s = pack.reward(cid, f)
    return StepResult(cid, s.reward, s.status, f.to_value(), s.score, s.reference_score, s.why, read_by)


class PackEnv:
    """One replay task per episode, drawn from one split of a pack.

    `reset(seed=n)` draws a task by a seeded draw, or takes `task=<cid>`,
    which must be one of the env's own tasks. With neither, the env walks its
    tasks in order from a random start. The observation is `Pack.observation` plus the `prompt` text. `step`
    takes a reply and ends the episode with its reward. Nothing here calls
    emem: the reward is the pack's `rlvr_replay_reward@1`. With `usual`, the
    prompt also states the usual range and the reward rule. With `cite`, each
    reading in the prompt carries its token, the prompt also asks for the
    newest readings with their tokens, and the result's `grounded` is the
    reward of those claims."""

    def __init__(
        self, pack: Any, split: Optional[str] = "train", tasks: Optional[List[str]] = None, usual: bool = False, cite: bool = False
    ) -> None:
        self.usual = usual
        self.cite = cite
        self.pack = pack if isinstance(pack, Pack) else Pack(pack)
        mine = self.pack.task_ids(split=split)
        self.tasks = list(tasks) if tasks is not None else mine
        if not self.tasks:
            raise ValueError(f"the pack holds no resolved task in split {split!r}")
        if not set(self.tasks) <= set(mine):
            raise ValueError(f"a task given is not a resolved task of split {split!r}")
        self.split = split
        say_notice(self.pack.by_task[self.tasks[0]].get("deck"))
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
        obs["prompt"] = self.pack.prompt(task, usual=self.usual, cite=self.cite)
        return obs

    def step(self, answer: Any) -> StepResult:
        if self.current is None:
            raise RuntimeError("step before reset")
        r = score_reply(self.pack, self.current, forecast_part(answer) if self.cite else answer)
        if self.cite:
            r.grounded = grounded_reward(answer if isinstance(answer, str) else "", self.pack.asked(self.current), self.pack)
        self.steps += 1
        self.current = None
        return r

    def rows(self) -> List[Mapping[str, Any]]:
        """One row per task: id, prompt and the task, for a dataset."""
        return [{"id": c, "prompt": self.pack.prompt(c, usual=self.usual, cite=self.cite), "task": c, "split": self.split, "answer_rule": ANSWER_RULE} for c in self.tasks]
