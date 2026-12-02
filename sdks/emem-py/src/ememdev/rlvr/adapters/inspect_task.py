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

from ..pack import Pack
from .core import score_reply

__all__ = ["replay_task", "emem_scorer"]


def _pack(pack: Any) -> Pack:
    return pack if isinstance(pack, Pack) else Pack(pack)


def emem_scorer(pack: Any) -> Any:
    """An Inspect scorer: the reward of the reply, in [-1, 1]."""
    from inspect_ai.scorer import Score, mean, scorer, stderr

    p = _pack(pack)

    @scorer(metrics=[mean(), stderr()])
    def emem_replay_reward() -> Any:
        async def score(state: Any, target: Any) -> Any:
            cid = (getattr(state, "metadata", None) or {}).get("task") or target.text
            reply = state.output.completion
            r = score_reply(p, cid, reply)
            return Score(
                value=float(r.reward) if r.reward is not None else 0.0,
                answer=reply,
                explanation=f"{r.status} by rlvr_replay_reward@1" + (f": {r.why}" if r.why else ""),
                metadata={
                    "task": cid,
                    "status": r.status,
                    "forecast": r.forecast,
                    "score": r.score,
                    "reference_score": r.reference_score,
                },
            )

        return score

    return emem_replay_reward()


def replay_task(pack: Any, split: Optional[str] = "test", limit: Optional[int] = None) -> Any:
    """An Inspect Task over the resolved tasks of one split."""
    from inspect_ai import Task
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.solver import generate

    p = _pack(pack)
    cids = p.task_ids(split=split)[: limit or None]
    samples = [
        Sample(
            input=p.prompt(cid),
            target=cid,
            id=cid,
            metadata={"task": cid, "split": p.by_task[cid]["split"], "lock": p.by_task[cid]["lock"]},
        )
        for cid in cids
    ]
    return Task(dataset=MemoryDataset(samples), solver=generate(), scorer=emem_scorer(p))
