"""Pay a model for each reading it states with a token that supports it.

`grounded` below has the shape TRL's GRPOTrainer calls: the completions, then
each dataset column by name. It opens every cited `emem:fact:` token in the
pack and compares place, band, time and value. No model judges and nothing is
sent to emem.

    python examples/rlvr_grounded_step_trl.py pack/                 # shows the rewards, needs no TRL
    pip install trl datasets
    python examples/rlvr_grounded_step_trl.py pack/ --train <model> --steps 50

What it catches: an invented or mistyped token, a token of another place, day
or band, a changed number, sign or unit. What it does not show: that the
forecast used the reading. A log of tool results that you keep yourself, with
the same check, does as well. We have not trained a model on this reward, so
we do not say that training on it helps. Run a supervised arm and an arm with
shuffled rewards beside it.
"""

from __future__ import annotations

import argparse
import json

from ememdev.rlvr import grounded_reward
from ememdev.rlvr.pack import Pack


def text_of(completion) -> str:
    """A completion is text, or a list of chat messages."""
    return completion if isinstance(completion, str) else completion[-1]["content"]


def make_reward(pack: Pack):
    def grounded(completions, asked, **_):
        return [grounded_reward(text_of(c), [tuple(q) for q in a], pack) for c, a in zip(completions, asked)]

    return grounded


def make_rows(pack: Pack, split: str):
    return [
        {"prompt": [{"role": "user", "content": pack.prompt(t, cite=True)}], "asked": [list(q) for q in pack.asked(t)]}
        for t in pack.task_ids(split=split)
        if pack.asked(t)
    ]


def show(pack: Pack, split: str) -> None:
    task = next(t for t in pack.task_ids(split=split) if pack.asked(t))
    asked = pack.asked(task)
    o = pack.observation(task)
    good = [
        {"cell": o["cell"], "band": o["band"], "when": c["valid_iso"], "value": c["value"], "unit": "degC",
         "cite": f"emem:fact:{o['cell']}:{c['fact']}"}
        for c in o["context"][-len(asked):]
    ]
    replies = {
        "every reading right": good,
        "one left out": good[1:],
        "one number changed": [{**good[0], "value": good[0]["value"] + 1}, *good[1:]],
        "tokens swapped": [{**c, "cite": good[i - 1]["cite"]} for i, c in enumerate(good)],
        "nothing stated": [],
    }
    pay = make_reward(pack)(
        completions=[json.dumps({"claims": c}) for c in replies.values()], asked=[asked] * len(replies)
    )
    for name, r in zip(replies, pay):
        print(f"{name:22s}{r:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pack")
    ap.add_argument("--split", default="train")
    ap.add_argument("--train", metavar="MODEL", help="train this model with TRL")
    ap.add_argument("--steps", type=int, default=50)
    args = ap.parse_args()
    pack = Pack(args.pack)
    if not args.train:
        show(pack, args.split)
        return 0

    from datasets import Dataset
    from trl import GRPOConfig, GRPOTrainer

    GRPOTrainer(
        model=args.train,
        reward_funcs=make_reward(pack),
        # TRL passes `asked` on to the reward only when it keeps the column.
        args=GRPOConfig(output_dir="grounded", max_steps=args.steps, remove_unused_columns=False),
        train_dataset=Dataset.from_list(make_rows(pack, args.split)),
    ).train()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
