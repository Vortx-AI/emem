"""Name the crop of your other fields from a few fields whose crop you know.

You bring about ten fields of each main crop, with their crop. The series
of every field come from ``POST /v1/field_series`` (Sentinel-2 and
Sentinel-1, signed). The naming itself runs here, on your computer. The
outlines go to the server; your crops and your names for the fields do not.

Each call stores a public signed record. It holds the exact box round the
fields of that call and a fingerprint of each outline. A person who has an
outline can confirm it with the fingerprint, and with one field in a call the
box is the box of that field. Anyone who holds the token can read the record,
and it is in the open log. Do not send an outline that must stay private.

    from ememdev import Client
    from ememdev.crops import calls_needed, local_crops, read_fields

    fields = {"f1": polygon, "f2": polygon, ...}      # GeoJSON Polygons
    known = {"f1": "wheat", "f2": "mustard", ...}     # the ones you know
    with Client() as em:
        print(calls_needed(fields), "calls")
        series = read_fields(em, fields, "2025-06-01", "2026-04-30")
    answer = local_crops(series, known)
    print(answer["held_out"])        # how often it was right on your own fields
    print(answer["fields"]["f7"])    # the best guess for a field you did not name

``held_out`` is measured on your named fields: each one is named by a model
that saw neither it nor any named field within 300 m. It says nothing about
another season, or about land far from your named fields.

Tested on open labels in India and Pakistan (28 areas of about 50 km, 2 to 8
labels each): with ten named fields a label, the mean share of other fields
given their right label was 0.73 (0.66 to 0.80). Taking the crop of the
nearest named field gave 0.54, and guessing gives 0.40. For fields more than
2 km from every named field it was 0.70. That test read squares of 3 x 3 pixels
at labelled points. This module reads the median of a whole field, for which
the share is not measured. With three named fields a label it
was 0.67, and ``held_out`` then read 0.06 too low on average.

Only the standard library is used.
"""

from __future__ import annotations

import datetime as _dt
import math
import time
from typing import Any, Iterable, Mapping, Sequence

__all__ = ["INDICES", "calls_needed", "read_fields", "local_crops"]

#: The indices read by default.
INDICES = ("ndvi", "ndmi", "vh")
#: One step of the common calendar, in days.
STEP_DAYS = 10
#: The ridge added to the kernel's diagonal.
RIDGE = 0.3
#: Named fields closer than this are held out together, in metres.
NEAR_M = 300.0
FOLDS = 10
#: Fewer named fields of a crop than this and the crop is not learned.
MIN_PER_CROP = 3
#: Fewest passes a field needs in each index.
MIN_PASSES = 5
#: The widest box one call reads, in metres. The server reads 5,120 m.
BOX_M = 4500.0
MAX_FIELDS = 125
#: The fewest 10 m pixels a field may hold. The test above read nine.
MIN_PIXELS = 9
#: A first read can outlast the server's 40 s. It goes on there, so the same
#: call answers a little later.
RETRIES = 8
RETRY_S = 15.0

Series = Mapping[str, Mapping[str, Sequence[Any]]]


def _ring(geometry: Mapping[str, Any]) -> Sequence[Sequence[float]]:
    g = geometry.get("geometry", geometry)
    if g.get("type") != "Polygon" or not g.get("coordinates"):
        raise ValueError("a field is a GeoJSON Polygon")
    return g["coordinates"][0]


def _box(geometry: Mapping[str, Any]) -> tuple[float, float, float, float]:
    ring = _ring(geometry)
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _windows(boxes: Mapping[str, tuple[float, float, float, float]]) -> list[list[str]]:
    """Fields in groups, each of which fits one call's box."""
    groups: list[tuple[list[str], list[float]]] = []
    for name in sorted(boxes, key=lambda k: (boxes[k][1], boxes[k][0])):
        b = boxes[name]
        for names, box in groups:
            x0, y0 = min(box[0], b[0]), min(box[1], b[1])
            x1, y1 = max(box[2], b[2]), max(box[3], b[3])
            across = (x1 - x0) * 111_320 * math.cos(math.radians((y0 + y1) / 2))
            if len(names) < MAX_FIELDS and across <= BOX_M and (y1 - y0) * 111_320 <= BOX_M:
                names.append(name)
                box[:] = [x0, y0, x1, y1]
                break
        else:
            groups.append(([name], list(b)))
    return [names for names, _ in groups]


def calls_needed(fields: Mapping[str, Mapping[str, Any]], indices: Sequence[str] = INDICES) -> int:
    """How many ``/v1/field_series`` calls :func:`read_fields` makes."""
    return len(_windows({k: _box(g) for k, g in fields.items()})) * len(indices)


def _ask(client: Any, **request: Any) -> Any:
    for left in range(RETRIES, -1, -1):
        try:
            return client.field_series(**request)
        except Exception as error:
            if getattr(error, "status_code", None) not in (502, 503, 504) or not left:
                raise
            time.sleep(RETRY_S)
    raise AssertionError("unreachable")


def read_fields(
    client: Any,
    fields: Mapping[str, Mapping[str, Any]],
    start_date: str,
    end_date: str,
    *,
    indices: Sequence[str] = INDICES,
    max_scenes: int = 96,
) -> dict[str, dict[str, Any]]:
    """The series of every field, ready for :func:`local_crops`.

    One call for each index and each box of about 4.5 km that holds fields,
    so fields far apart cost more calls: :func:`calls_needed` counts them
    first. ``tokens`` in the result names the signed record of each call. That
    record is public: it holds the exact box round the fields of the call and a
    fingerprint of each outline.
    Rows the server marked suspect are left out.
    """
    boxes = {k: _box(g) for k, g in fields.items()}
    out: dict[str, dict[str, Any]] = {
        k: {"at": [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], "tokens": []} for k, b in boxes.items()
    }
    for names in _windows(boxes):
        for index in indices:
            answer = _ask(
                client,
                index=index,
                start_date=start_date,
                end_date=end_date,
                max_scenes=max_scenes,
                min_support_px=MIN_PIXELS,
                # Numbers in place of the caller's names: the signed record is public.
                fields=[
                    {"id": str(i), "geometry": fields[n].get("geometry", fields[n])}
                    for i, n in enumerate(names)
                ],
            )
            block = answer.get("fields") or {}
            col = {c: i for i, c in enumerate(block.get("columns") or [])}
            suspect = col.get("suspect")
            for row in block.get("rows") or []:
                if suspect is not None and row[suspect]:
                    continue
                value = row[col["median"]]
                if value is not None:
                    out[names[int(row[col["id"]])]].setdefault(index, []).append((row[col["date"]], value))
            for n in names:
                out[n].setdefault(index, [])
                if answer.get("token"):
                    out[n]["tokens"].append(answer["token"])
    return out


def _day(date: str) -> int:
    return _dt.date.fromisoformat(date[:10]).toordinal()


def _at(days: Sequence[int], values: Sequence[float], day: float) -> float:
    if day <= days[0]:
        return values[0]
    for i in range(1, len(days)):
        if day <= days[i]:
            t = (day - days[i - 1]) / (days[i] - days[i - 1])
            return values[i - 1] + t * (values[i] - values[i - 1])
    return values[-1]


def _passes(rows: Iterable[Any]) -> tuple[list[int], list[float]]:
    by_day: dict[int, list[float]] = {}
    for date, value in rows:
        if value is not None and math.isfinite(value):
            by_day.setdefault(_day(date), []).append(float(value))
    days = sorted(by_day)
    return days, [sum(by_day[d]) / len(by_day[d]) for d in days]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(map(float.__mul__, a, b))


def _solve(gram: list[list[float]], targets: list[list[float]]) -> list[list[float]]:
    """``X`` with ``gram X = targets``, by Cholesky. ``gram`` is positive definite."""
    n = len(gram)
    low: list[list[float]] = []
    for i in range(n):
        row: list[float] = []
        for j in range(i + 1):
            s = gram[i][j] - _dot(row[:j], low[j][:j] if j < i else row[:j])
            row.append(math.sqrt(s) if i == j else s / low[j][j])
        low.append(row)
    up = [[low[j][i] for j in range(i, n)] for i in range(n)]
    out = []
    for b in targets:
        y: list[float] = []
        for i in range(n):
            y.append((b[i] - _dot(low[i][:i], y)) / low[i][i])
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            x[i] = (y[i] - _dot(up[i][1:], x[i + 1 :])) / up[i][0]
        out.append(x)
    return out


def _learn(gram: list[list[float]], names: Sequence[str], crops: Sequence[str]) -> list[list[float]]:
    """Kernel ridge, one weight vector for each crop. Every crop weighs the same."""
    n = len(names)
    count = {c: names.count(c) for c in crops}  # type: ignore[attr-defined]
    ridge = [RIDGE * count[names[i]] * len(crops) / n for i in range(n)]
    k = [[gram[i][j] + 1.0 + (ridge[i] if i == j else 0.0) for j in range(i + 1)] for i in range(n)]
    return _solve(k, [[1.0 if names[i] == c else -1.0 for i in range(n)] for c in crops])


def _rank(row: Sequence[float], weights: list[list[float]], crops: Sequence[str]) -> list[str]:
    shifted = [v + 1.0 for v in row]
    score = {c: _dot(shifted, w) for c, w in zip(crops, weights)}
    return sorted(crops, key=lambda c: -score[c])


def _metres(a: Sequence[float], b: Sequence[float]) -> float:
    x = (a[0] - b[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(x, a[1] - b[1]) * 111_320


def _groups(places: Sequence[Sequence[float] | None]) -> list[int]:
    """Fields linked by steps of under :data:`NEAR_M` share a number."""
    group = list(range(len(places)))
    for i, a in enumerate(places):
        for j in range(i):
            b = places[j]
            if a is None or b is None or group[i] == group[j]:
                continue
            if _metres(a, b) < NEAR_M:
                old, new = group[i], group[j]
                group = [new if g == old else g for g in group]
    return group


def _wilson(right: float, n: int) -> tuple[float, float]:
    z = 2.576
    p = right / n
    mid = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    d = 1 + z * z / n
    return round(max(0.0, (mid - half) / d), 3), round(min(1.0, (mid + half) / d), 3)


def _features(series: Series, indices: Sequence[str]) -> tuple[dict[str, list[float]], dict[str, str]]:
    passes: dict[str, dict[str, tuple[list[int], list[float]]]] = {}
    skipped: dict[str, str] = {}
    for name, one in series.items():
        got = {i: _passes(one.get(i) or []) for i in indices}
        short = [i for i in indices if len(got[i][0]) < MIN_PASSES]
        if short:
            skipped[name] = f"fewer than {MIN_PASSES} clear passes in {', '.join(short)}"
        else:
            passes[name] = got
    if not passes:
        return {}, skipped
    firsts = sorted(min(p[0][0] for p in got.values()) for got in passes.values())
    lasts = sorted(max(p[0][-1] for p in got.values()) for got in passes.values())
    first, last = firsts[len(firsts) // 2], lasts[len(lasts) // 2]
    steps = range(first, last + 1, STEP_DAYS)
    return {
        name: [_at(*got[i], day) for i in indices for day in steps] for name, got in passes.items()
    }, skipped


def local_crops(series: Series, known: Mapping[str, str]) -> dict[str, Any]:
    """Name the crop of each field of ``series`` that ``known`` does not name.

    ``series`` maps a field to its passes, ``{"ndvi": [(date, value), ...],
    ..., "at": [lng, lat]}``, as :func:`read_fields` returns it. ``known``
    maps some of those fields to their crop.
    """
    unknown = sorted(k for k in known if k not in series)
    if unknown:
        raise ValueError(f"no series for the named fields {', '.join(unknown[:5])}")
    indices = sorted({i for one in series.values() for i in one if i not in ("at", "tokens")})
    if not indices:
        raise ValueError("the series are empty")
    x, skipped = _features(series, indices)
    count: dict[str, int] = {}
    for name, crop in known.items():
        if name in x:
            count[crop] = count.get(crop, 0) + 1
    crops = sorted(c for c, n in count.items() if n >= MIN_PER_CROP)
    too_few = {c: count.get(c, 0) for c in sorted(set(known.values())) if c not in crops}
    if len(crops) < 2:
        raise ValueError(
            f"name at least {MIN_PER_CROP} fields with a full series for each of two crops or more; "
            f"this call has {count}"
        )
    learn = sorted(n for n in x if known.get(n) in crops)
    names = [known[n] for n in learn]

    # One scale for each index, so the shape through the season is kept.
    width = len(next(iter(x.values()))) // len(indices)
    for b in range(len(indices)):
        part = slice(b * width, (b + 1) * width)
        mean = [sum(x[n][k] for n in learn) / len(learn) for k in range(part.start, part.stop)]
        spread = math.sqrt(
            sum((v - m) ** 2 for n in learn for v, m in zip(x[n][part], mean)) / (len(learn) * width)
        )
        scale = 1.0 / ((spread or 1.0) * math.sqrt(width * len(indices)))
        for v in x.values():
            v[part] = [(a - m) * scale for a, m in zip(v[part], mean)]

    gram = [[_dot(x[a], x[b]) for b in learn] for a in learn]
    held = _held_out(gram, learn, names, crops, [series[n].get("at") for n in learn])  # type: ignore[misc]
    weights = _learn(gram, names, crops)
    fields = {}
    for n in sorted(x):
        if n in known:
            continue
        order = _rank([_dot(x[n], x[b]) for b in learn], weights, crops)
        fields[n] = {"best_guess": order[0], "next": order[1]}
    return {
        "method": "ememdev local_crops@1",
        "crops": crops,
        "learned_from": {c: count[c] for c in crops},
        "too_few_to_learn": too_few,
        "indices": list(indices),
        "held_out": held,
        "fields": fields,
        "not_read": skipped,
        "limits": (
            "Every field gets one of the crops you named, also a field that grows something else. "
            "Name fallow land and other crops too, so that they can be told apart. "
            "The held-out accuracy holds for this season and for land near your named fields."
        ),
    }


def _held_out(
    gram: list[list[float]],
    learn: Sequence[str],
    names: Sequence[str],
    crops: Sequence[str],
    places: Sequence[Any],
) -> dict[str, Any]:
    group = _groups(places)
    size: dict[int, int] = {}
    for g in group:
        size[g] = size.get(g, 0) + 1
    # Largest groups first, each to the fold with the fewest fields.
    fold_of: dict[int, int] = {}
    load = [0] * min(FOLDS, len(size))
    for g in sorted(size, key=lambda k: (-size[k], k)):
        f = load.index(min(load))
        fold_of[g] = f
        load[f] += size[g]
    right = {c: 0 for c in crops}
    tested = {c: 0 for c in crops}
    for f in range(len(load)):
        rest = [i for i in range(len(learn)) if fold_of[group[i]] != f]
        out = [i for i in range(len(learn)) if fold_of[group[i]] == f]
        seen = [names[i] for i in rest]
        left = sorted(set(seen))
        if len(left) < 2:
            continue
        weights = _learn([[gram[i][j] for j in rest] for i in rest], seen, left)
        for i in out:
            if names[i] not in left:
                continue
            tested[names[i]] += 1
            right[names[i]] += _rank([gram[i][j] for j in rest], weights, left)[0] == names[i]
    scored = [c for c in crops if tested[c]]
    if not scored:
        return {"recall": None, "why": "the named fields lie too close together to hold any out"}
    recall = sum(right[c] / tested[c] for c in scored) / len(scored)
    n = sum(tested.values())
    low, high = _wilson(recall * n, n)
    return {
        "recall": round(recall, 3),
        "range": [low, high],
        "fields_tested": n,
        "by_crop": {c: {"right": right[c], "tested": tested[c]} for c in crops},
        "not_tested": [c for c in crops if not tested[c]],
        "means": (
            "Mean over your crops of the share of named fields given their right crop, each by a "
            f"model that saw no named field linked to it by steps under {NEAR_M:.0f} m."
        ),
    }
