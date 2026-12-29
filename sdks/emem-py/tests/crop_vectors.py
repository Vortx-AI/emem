"""Writes the made-up fields and the answers that hold the Map's copy of
``ememdev.crops`` to this one: ``python3 sdks/emem-py/tests/crop_vectors.py``.
``test_crops.py`` fails when the file is not what this writes."""

from __future__ import annotations

import datetime as dt
import json
import math
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from ememdev import crops  # noqa: E402

#: Absent where the SDK is tested away from the repository.
FILE = HERE.parents[2] / "web/app/src/features/map/crops.vectors.json"
PEAK = {"chickpea": 95, "mustard": 75, "wheat": 125}


def _field(crop: str, seed: int) -> dict:
    rng = random.Random(seed)
    start = dt.date(2025, 10, 1)
    peak = PEAK[crop] + rng.gauss(0, 12)
    days = sorted(rng.sample(range(0, 200), 14))
    # Two passes on one day, as overlapping orbits give.
    days.append(days[-1])

    def curve(low: float, high: float, noise: float) -> list:
        return [
            [
                (start + dt.timedelta(d)).isoformat(),
                round(low + (high - low) * math.exp(-(((d - peak) / 30) ** 2)) + rng.gauss(0, noise), 4),
            ]
            for d in days
        ]

    return {
        "ndvi": curve(0.2, 0.8, 0.09),
        "ndmi": curve(-0.1, 0.4, 0.09),
        "vh": curve(-20, -15, 1.2),
        # Some fields lie within 300 m of the one before.
        "at": [round(75 + 0.004 * (seed - seed % 3) + 0.001 * (seed % 3), 6), 26.0],
    }


def _case(name: str, series: dict, known: dict) -> dict:
    out = crops.local_crops(series, known)
    return {"name": name, "known": known, "answer": {k: out[k] for k in (
        "crops", "learned_from", "too_few_to_learn", "held_out", "fields", "not_read")}}


def build() -> dict:
    order = sorted(PEAK)
    truth = {f"f{i:02d}": order[(i * 7 // 3) % 3] for i in range(45)}
    series = {n: _field(c, i) for i, (n, c) in enumerate(truth.items())}
    series["f44"]["ndvi"] = series["f44"]["ndvi"][:3]
    names = sorted(truth)
    few = {n: truth[n] for n in names[:27]}
    few["f30"] = few["f31"] = "onion"
    rng = random.Random(5)
    boxes = {}
    for i in range(80):
        x, y = round(75 + rng.random() / 8, 6), round(26 + rng.random() / 8, 6)
        boxes[f"b{i:02d}"] = [x, y, round(x + 0.001, 6), round(y + 0.001, 6)]
    return {
        "series": series,
        "cases": [
            _case("three crops", series, {n: truth[n] for n in names[:30]}),
            _case("a crop with two fields", series, few),
            _case("labels at random", series, {n: rng.choice(order) for n in names[:30]}),
        ],
        "boxes": boxes,
        "windows": crops._windows({k: tuple(b) for k, b in boxes.items()}),
    }


def text() -> str:
    return json.dumps(build(), separators=(",", ":"), sort_keys=True) + "\n"


if __name__ == "__main__":
    FILE.write_text(text(), encoding="utf-8")
