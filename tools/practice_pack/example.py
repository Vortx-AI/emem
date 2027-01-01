"""Evolve a small forecaster on signed rewards, offline. Needs only ememdev.
Usage: python example.py <folder of packs>"""
import random
import sys
from pathlib import Path

from ememdev.rlvr.pack import Pack

random.seed(0)
packs = {s: [Pack(p) for p in sorted(Path(sys.argv[1]).glob(f"{s}-*"))] for s in ("train", "valid", "test")}


def forecast(obs, reference, w):
    """The usual weather, moved by how unusual the last reading and the last month were (w[0], w[1]) and made wider or narrower (w[2])."""
    seen = [r["value"] for r in obs["context"] if r["value"] is not None]
    mid = reference.value[3]
    near, month = (sum(x) / len(x) - mid if x else 0.0 for x in (seen[-1:], seen))
    return {"quantiles": [mid + w[0] * near + w[1] * month + w[2] * (q - mid) for q in reference.value]}


def tasks(split):
    return [(p, c, p.observation(c), p.reference(c)) for p in packs[split] for c in p.task_ids(split=split)]


def mean_reward(items, w):
    return sum(p.reward(c, forecast(o, r, w)).reward for p, c, o, r in items) / len(items)


train, w = tasks("train"), [0.0, 0.0, 1.0]
for step in range(300):  # keep a random change when a batch of rewards goes up
    batch = random.sample(train, min(400, len(train)))
    trial = [x + random.gauss(0, 0.05) for x in w]
    trial[2] = max(trial[2], 0.0)  # a negative width would put the quantiles out of order
    if mean_reward(batch, trial) > mean_reward(batch, w):
        w = trial
print("weights", [round(x, 3) for x in w])
for split in packs:
    print(split, "mean reward", round(mean_reward(tasks(split), w), 4), "(the usual weather is 0)")
