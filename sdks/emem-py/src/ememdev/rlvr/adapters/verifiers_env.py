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

from ..answers import ANSWER_RULE
from ..claims import grounded_reward
from ..desk import ACTION_RULE, PAY, SYSTEM as DESK_SYSTEM, USE, Desk, open_episode, replay
from ..pack import Pack
from .core import forecast_part, score_reply

__all__ = ["desk_reward", "desk_rows", "desk_turn", "grounded_reward_fn", "reward_fn", "rows"]

SYSTEM = (
    "You forecast a physical quantity at a place. Answer with JSON only: "
    '{"quantiles": [...]} for the levels asked, or the word abstain.'
)
SYSTEM_CITE = (
    "You forecast a physical quantity at a place. Answer with one JSON object only: "
    '{"claims": [...], "quantiles": [...]} for the readings and the levels asked. '
    "Cite for each reading the token printed beside it."
)


def _pack(pack: Any) -> Pack:
    return pack if isinstance(pack, Pack) else Pack(pack)


def rows(pack: Any, split: Optional[str] = "train", usual: bool = False, cite: bool = False) -> List[Dict[str, Any]]:
    """One row per resolved task of `split`: `id`, `prompt` (chat messages),
    `answer` (empty: the reward reads the pack, not a string) and `info`
    (the task's cid and split). With `cite` the prompt carries each reading's
    token and asks for the newest readings with theirs; score those with
    `grounded_reward_fn`."""
    p = _pack(pack)
    return [
        {
            "id": cid,
            "prompt": [
                {"role": "system", "content": SYSTEM_CITE if cite else SYSTEM},
                {"role": "user", "content": p.prompt(cid, usual=usual, cite=cite)},
            ],
            "answer": "",
            "info": {"task": cid, "split": p.by_task[cid]["split"], "recipe": "rlvr_replay_reward@1", "answer_rule": ANSWER_RULE},
        }
        for cid in p.task_ids(split=split)
    ]


def reward_fn(pack: Any, cite: bool = False) -> Callable[[str, Mapping[str, Any]], Awaitable[float]]:
    """An async reward: `await reward(reply_text, info)` is the pack's
    `rlvr_replay_reward@1` for the task `info["task"]` names. A reply that
    does not parse scores -1 (a version 2 task: its floor); a void task scores
    0.0 (it has no reward, and a trainer needs a number). With `cite` the
    reply's `claims` are set aside before the forecast is read."""
    p = _pack(pack)

    async def reward(reply: str, info: Mapping[str, Any]) -> float:
        r = score_reply(p, str(info["task"]), (forecast_part(reply) if cite else reply) or "")
        return float(r.reward) if r.reward is not None else 0.0

    return reward


def grounded_reward_fn(pack: Any) -> Callable[[str, Mapping[str, Any]], Awaitable[float]]:
    """A second async reward, for `rows(..., cite=True)`: does each reading the
    reply states cite a record of the pack that supports it? It is
    `grounded_step_reward@2` over the readings `Pack.asked` names. Keep it a
    reward of its own; how you weigh it against the forecast is your choice."""
    p = _pack(pack)

    async def grounded(reply: str, info: Mapping[str, Any]) -> float:
        r = grounded_reward(reply or "", p.asked(str(info["task"])), p)
        return 0.0 if r is None else r

    return grounded


def _desk(desk: Any) -> Desk:
    return desk if isinstance(desk, Desk) else Desk(desk)


def desk_rows(desk: Any = None, family: str = "watch", split: str = "train") -> List[Dict[str, Any]]:
    """One row per desk task: the system text, the first message, and `info`.
    A desk task has many turns: `desk_turn` gives the message that follows."""
    d = _desk(desk)
    return [
        {
            "id": cid,
            "prompt": [
                {"role": "system", "content": DESK_SYSTEM[family]},
                {"role": "user", "content": open_episode(family, item, d.meta).opening()},
            ],
            "answer": "",
            "info": {"task": cid, "family": family, "split": split, "recipe": PAY[family], "action_rule": ACTION_RULE, "use": USE[family]},
        }
        for cid, item in d.items(family, split).items()
    ]


def desk_turn(desk: Any = None) -> Callable[[Mapping[str, Any], List[str]], Awaitable[Optional[str]]]:
    """An async user: `await turn(info, replies)` is the message that answers
    the policy's replies so far, or None when the episode is over. It keeps no
    state, so any number of rollouts can share it."""
    d = _desk(desk)

    async def turn(info: Mapping[str, Any], replies: List[str]) -> Optional[str]:
        t = replay(d, str(info["task"]), replies)
        return None if t.done else t.message

    return turn


def desk_reward(desk: Any = None) -> Callable[[List[str], Mapping[str, Any]], Awaitable[float]]:
    """An async reward: `await reward(replies, info)` plays the policy's
    replies again and gives the pay by the family's recipe. A rollout that
    stopped early is paid for what it did; a scout that named no place gets
    -1 less its prices."""
    d = _desk(desk)

    async def reward(replies: List[str], info: Mapping[str, Any]) -> float:
        family, _, item = d.item(str(info["task"]))
        ep = open_episode(family, item, d.meta, str(info.get("action_rule", ACTION_RULE)))
        for r in replies:
            if ep.done:
                break
            ep.act(r)
        return ep.pay()

    return reward
