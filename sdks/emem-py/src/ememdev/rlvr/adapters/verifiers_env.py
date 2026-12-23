"""A replay pack for Prime Intellect's `verifiers`: the thin part only.

verifiers 0.4.1 (PyPI, 3 November 2026, "Beta") moved its whole API to
`verifiers.v1` (Taskset, Task, TaskData and the `@vf.reward` decorator, a
reward reading `trace.last_reply`), and its package root no longer exports
the earlier SingleTurnEnv, Rubric or load_environment. The format changed
this year and is not stable, so this module gives only what does not depend
on it: the rows (a chat prompt per task) and an async reward that scores a
reply with `rlvr_replay_reward@1` from the pack. Wiring them into a v1
Taskset is a few lines (docs/train-and-evaluate.md shows them); that code is
not run here, because verifiers is not installed on the machine these
adapters were tested on.

    from ememdev.rlvr.adapters.verifiers_env import rows, reward_fn
    data = rows("pack/", split="train")         # [{"id", "prompt", "info"}]
    reward = reward_fn("pack/")
    r = await reward("{\\"quantiles\\": [21.0, 23.5, 26.0]}", data[0]["info"])
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional

from ..pack import Pack
from .core import score_reply

__all__ = ["rows", "reward_fn"]

SYSTEM = (
    "You forecast a physical quantity at a place. Answer with JSON only: "
    '{"quantiles": [...]} for the levels asked, or the word abstain.'
)


def _pack(pack: Any) -> Pack:
    return pack if isinstance(pack, Pack) else Pack(pack)


def rows(pack: Any, split: Optional[str] = "train") -> List[Dict[str, Any]]:
    """One row per resolved task of `split`: `id`, `prompt` (chat messages),
    `answer` (empty: the reward reads the pack, not a string) and `info`
    (the task's cid and split)."""
    p = _pack(pack)
    return [
        {
            "id": cid,
            "prompt": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": p.prompt(cid)}],
            "answer": "",
            "info": {"task": cid, "split": p.by_task[cid]["split"], "recipe": "rlvr_replay_reward@1"},
        }
        for cid in p.task_ids(split=split)
    ]


def reward_fn(pack: Any) -> Callable[[str, Mapping[str, Any]], Awaitable[float]]:
    """An async reward: `await reward(reply_text, info)` is the pack's
    `rlvr_replay_reward@1` for the task `info["task"]` names. A reply that
    does not parse scores -1 (a version 2 task: its floor); a void task scores
    0.0 (it has no reward, and a trainer needs a number)."""
    p = _pack(pack)

    async def reward(reply: str, info: Mapping[str, Any]) -> float:
        r = score_reply(p, str(info["task"]), reply or "")
        return float(r.reward) if r.reward is not None else 0.0

    return reward
