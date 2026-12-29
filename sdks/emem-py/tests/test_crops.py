"""Naming fields from a few named ones, on made-up series. No network."""

from __future__ import annotations

import datetime as dt
import json
import math
import random

import pytest

from ememdev import crops


def _series(peak: int, seed: int, at: tuple[float, float]) -> dict:
    """A field whose NDVI peaks ``peak`` days after 1 October."""
    rng = random.Random(seed)
    start = dt.date(2025, 10, 1)
    days = sorted(rng.sample(range(0, 210), 30))

    def curve(low: float, high: float) -> list[tuple[str, float]]:
        return [
            (
                (start + dt.timedelta(d)).isoformat(),
                low + (high - low) * math.exp(-(((d - peak) / 30) ** 2)) + rng.gauss(0, 0.02),
            )
            for d in days
        ]

    return {"ndvi": curve(0.2, 0.8), "vh": curve(-20, -14), "at": list(at), "tokens": ["t"]}


def _farm(n: int = 24) -> tuple[dict, dict]:
    series, truth = {}, {}
    for i in range(n):
        crop, peak = (("early", 60), ("late", 130))[i % 2]
        name = f"f{i:02d}"
        series[name] = _series(peak + i % 5, i, (75.0 + 0.01 * i, 20.0))
        truth[name] = crop
    return series, truth


def test_names_the_other_fields_and_says_how_often_it_was_right():
    series, truth = _farm()
    known = {k: truth[k] for k in sorted(truth)[:12]}
    out = crops.local_crops(series, known)
    assert out["learned_from"] == {"early": 6, "late": 6}
    assert set(out["fields"]) == set(truth) - set(known)
    assert all(v["best_guess"] == truth[k] for k, v in out["fields"].items())
    held = out["held_out"]
    assert held["recall"] == 1.0 and held["fields_tested"] == 12
    low, high = held["range"]
    assert low < 0.75 and high == 1.0, "twelve fields do not prove a perfect reader"
    json.dumps(out)


def test_wrong_labels_give_a_low_held_out_figure():
    series, truth = _farm(48)
    names = sorted(truth)
    mixed = {k: ("early", "late")[(i // 2) % 2] for i, k in enumerate(names[:24])}
    assert crops.local_crops(series, mixed)["held_out"]["recall"] <= 0.65


def test_near_fields_are_held_out_together():
    # Fields 100 m apart in a row are one group, so nothing can be held out.
    series, truth = _farm(12)
    for i, one in enumerate(series.values()):
        one["at"] = [75.0 + 0.0009 * i, 20.0]
    held = crops.local_crops(series, truth)["held_out"]
    assert held["recall"] is None and "close together" in held["why"]


def test_a_crop_with_two_fields_is_not_learned_and_is_named():
    series, truth = _farm(14)
    known = dict(list(truth.items())[:10])
    known["f10"], known["f11"] = "onion", "onion"
    out = crops.local_crops(series, known)
    assert out["too_few_to_learn"] == {"onion": 2} and out["crops"] == ["early", "late"]


def test_one_crop_or_a_missing_series_is_refused():
    series, truth = _farm(8)
    with pytest.raises(ValueError, match="two crops"):
        crops.local_crops(series, {k: v for k, v in truth.items() if v == "early"})
    with pytest.raises(ValueError, match="no series"):
        crops.local_crops(series, {"elsewhere": "early"})


def test_a_field_with_few_passes_is_listed_not_named():
    series, truth = _farm(14)
    series["f13"]["ndvi"] = series["f13"]["ndvi"][:3]
    out = crops.local_crops(series, dict(list(truth.items())[:12]))
    assert "f13" not in out["fields"] and "ndvi" in out["not_read"]["f13"]


def _square(lng: float, lat: float) -> dict:
    d = 0.0005
    return {
        "type": "Polygon",
        "coordinates": [[[lng, lat], [lng + d, lat], [lng + d, lat + d], [lng, lat + d], [lng, lat]]],
    }


class _Busy(Exception):
    status_code = 504


class _Server:
    def __init__(self, busy: int = 0) -> None:
        self.calls: list[dict] = []
        self.busy = busy

    def field_series(self, **request):
        if self.busy:
            self.busy -= 1
            raise _Busy
        self.calls.append(request)
        rows = [[f["id"], "2025-11-01", 0.5, False] for f in request["fields"]]
        rows += [[f["id"], "2025-11-06", 0.1, True] for f in request["fields"]]
        return {
            "token": f"emem:fact:{len(self.calls)}",
            "fields": {"columns": ["id", "date", "median", "suspect"], "rows": rows},
        }


def test_reading_groups_near_fields_and_sends_no_names(monkeypatch):
    monkeypatch.setattr(crops.time, "sleep", lambda s: None)
    fields = {"North plot, A. Farmer": _square(75, 20), "b": _square(75.01, 20.01), "far": _square(76, 21)}
    server = _Server(busy=1)
    out = crops.read_fields(server, fields, "2025-10-01", "2026-04-30", indices=("ndvi", "vh"))
    assert len(server.calls) == crops.calls_needed(fields, ("ndvi", "vh")) == 4
    assert "Farmer" not in json.dumps(server.calls)
    one = out["North plot, A. Farmer"]
    assert one["ndvi"] == [("2025-11-01", 0.5)], "a suspect row is left out"
    assert len(one["tokens"]) == 2


def test_every_window_fits_one_call():
    rng = random.Random(1)
    fields = {str(i): _square(75 + rng.random() / 5, 20 + rng.random() / 5) for i in range(200)}
    boxes = {k: crops._box(g) for k, g in fields.items()}
    groups = crops._windows(boxes)
    assert sorted(n for g in groups for n in g) == sorted(fields)
    for g in groups:
        lat = [boxes[n][k] for n in g for k in (1, 3)]
        lng = [boxes[n][k] for n in g for k in (0, 2)]
        assert (max(lat) - min(lat)) * 111_320 <= crops.BOX_M
        assert (max(lng) - min(lng)) * 111_320 * math.cos(math.radians(20.1)) <= crops.BOX_M * 1.01


def test_the_solver_solves():
    gram = [[4.0, 1.0, 0.5], [1.0, 3.0, 0.2], [0.5, 0.2, 2.0]]
    (x,) = crops._solve(gram, [[1.0, 2.0, 3.0]])
    assert [round(sum(a * b for a, b in zip(row, x)), 9) for row in gram] == [1.0, 2.0, 3.0]


def test_the_map_page_is_held_to_these_answers():
    from . import crop_vectors

    if not crop_vectors.FILE.exists():
        pytest.skip("the web app is not here")
    assert json.loads(crop_vectors.FILE.read_text(encoding="utf-8")) == json.loads(crop_vectors.text())
