"""A replay pack as a UK AISI Inspect task, scored by emem's recipe.

Written against inspect-ai 0.3.293 (PyPI, 1 December 2026): `Task(dataset,
solver, scorer)`, `MemoryDataset` of `Sample(input, target, id, metadata)`,
`generate()`, and a scorer made with `@scorer(metrics=[mean(), stderr()])`
whose `async def score(state, target)` returns a `Score`. The scorer reads
the model's reply (`state.output.completion`) by a fixed rule and scores it
with `rlvr_replay_reward@1` from the pack: no model grades anything.

    # emem_task.py
    from inspect_ai import task
    from ememdev.rlvr.adapters.inspect_task import replay_task

    @task
    def emem_replay(pack: str = "pack/", split: str = "test"):
        return replay_task(pack, split)

    # inspect eval emem_task.py --model <provider/model>

Needs inspect-ai (Python 3.11 or later); ememdev does not depend on it.
Replay is leak-limited: a model trained past a task's lock may hold its
outcome, so report each task's lock beside the model's training cutoff.
"""

from __future__ import annotations

from typing import Any, Optional

from ..claims import grounded_reward
from ..desk import PAY, SYSTEM, Desk, open_episode
from ..pack import Pack
from .core import forecast_part, score_reply

__all__ = ["desk_task", "emem_scorer", "replay_task"]


def _pack(pack: Any) -> Pack:
    return pack if isinstance(pack, Pack) else Pack(pack)


def emem_scorer(pack: Any, cite: bool = False) -> Any:
    """An Inspect scorer: the reward of the reply, at least the task's floor
    (-1, or -10 in the open practice pack)."""
    from inspect_ai.scorer import Score, mean, scorer, stderr

    p = _pack(pack)

    @scorer(metrics=[mean(), stderr()])
    def emem_replay_reward() -> Any:
        async def score(state: Any, target: Any) -> Any:
            cid = (getattr(state, "metadata", None) or {}).get("task") or target.text
            reply = state.output.completion
            r = score_reply(p, cid, forecast_part(reply) if cite else reply)
            return Score(
                value=float(r.reward) if r.reward is not None else 0.0,
                answer=reply,
                explanation=f"{r.status} by rlvr_replay_reward@1, read by {r.answer_rule}" + (f": {r.why}" if r.why else ""),
                metadata={
                    "task": cid,
                    "status": r.status,
                    "answer_rule": r.answer_rule,
                    "forecast": r.forecast,
                    "score": r.score,
                    "reference_score": r.reference_score,
                    **({"grounded": grounded_reward(reply, p.asked(cid), p)} if cite else {}),
                },
            )

        return score

    return emem_replay_reward()


def replay_task(pack: Any, split: Optional[str] = "test", limit: Optional[int] = None, usual: bool = False, cite: bool = False) -> Any:
    """An Inspect Task over the resolved tasks of one split. With `cite`, the
    score's metadata also holds `grounded`, the reward of the cited readings."""
    from inspect_ai import Task
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.solver import generate

    p = _pack(pack)
    cids = p.task_ids(split=split)[: limit or None]
    samples = [
        Sample(
            input=p.prompt(cid, usual=usual, cite=cite),
            target=cid,
            id=cid,
            metadata={"task": cid, "split": p.by_task[cid]["split"], "lock": p.by_task[cid]["lock"]},
        )
        for cid in cids
    ]
    return Task(dataset=MemoryDataset(samples), solver=generate(), scorer=emem_scorer(p, cite))


def desk_task(desk: Any = None, family: str = "watch", split: str = "valid", limit: Optional[int] = None) -> Any:
    """An Inspect Task over the desk tasks (`ememdev.rlvr.desk`): the solver
    plays the episode turn by turn, and the scorer is the family's recipe."""
    from inspect_ai import Task
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.model import ChatMessageSystem, ChatMessageUser
    from inspect_ai.scorer import Score, mean, scorer, stderr
    from inspect_ai.solver import solver

    d = desk if isinstance(desk, Desk) else Desk(desk)
    items = dict(list(d.items(family, split).items())[: limit or None])

    @solver
    def emem_desk_play() -> Any:
        async def solve(state: Any, generate: Any) -> Any:
            ep = open_episode(family, items[state.metadata["task"]], d.meta)
            state.messages = [ChatMessageSystem(content=SYSTEM[family]), ChatMessageUser(content=ep.opening())]
            while not ep.done:
                state = await generate(state)
                message = ep.act(state.output.completion)
                state.messages.append(ChatMessageUser(content=message))
                if state.completed and not ep.done:
                    break
            state.metadata["pay"], state.metadata["finished"] = ep.pay(), ep.done
            state.metadata["refused"], state.metadata["valid"] = len(ep.refused), not ep.no_answer()
            return state

        return solve

    @scorer(metrics=[mean(), stderr()])
    def emem_desk_pay() -> Any:
        async def score(state: Any, target: Any) -> Any:
            m = state.metadata
            return Score(value=float(m["pay"]), explanation=f"by {PAY[family]}; {m['refused']} replies not used",
                         metadata={k: m[k] for k in ("task", "finished", "refused", "valid")})

        return score

    return Task(
        dataset=MemoryDataset([Sample(input=cid, target=cid, id=cid, metadata={"task": cid, "split": split}) for cid in items]),
        solver=emem_desk_play(),
        scorer=emem_desk_pay(),
    )
