"""Named players of the desk tasks: floor, simple rule, planner, ceiling.

A model's pay means little alone. `play(desk, name, cid)` plays a task by a
fixed rule, and `ROLE` says what each one is for. The planner sees what an
agent sees and no more. It holds a weather field fitted on 2012 to 2017: how
alike two places are by distance, and two days by lag. `all known` reads the
sealed outcomes: no agent can reach it for sure. The planner of `look` is told
the kind and the days of the question, and no reading: the gap from the simple
rule to it is the worth of understanding the words.
"""

from __future__ import annotations

import datetime as dt
import math
import random
import re
from operator import mul
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .desk import LOOK_REQUESTS, SCOUT_ZERO_TENTHS, WINDOW, Audit, Desk, Episode, Look, Scout, Watch, open_episode

__all__ = ["PLAYERS", "ROLE", "play", "stronger_rule"]

KM, NEAR = 950.0, 0.97
"""Places: 0.97 exp(-distance / 950 km), and 0.03 of their own."""
SAMPLES = 150


def _lag(k: int) -> float:
    return 0.45 * 0.2**k + 0.55 * 0.86**k


def _alike(km: float) -> float:
    return NEAR * math.exp(-km / KM) + (1 - NEAR if km == 0 else 0.0)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(map(mul, a, b))


def _cholesky(a: Sequence[Sequence[float]], ridge: float) -> List[List[float]]:
    out: List[List[float]] = []
    for i, row in enumerate(a):
        r: List[float] = []
        for j in range(i):
            r.append((row[j] - _dot(r, out[j])) / out[j][j])
        r.append(math.sqrt(max(row[i] + ridge - _dot(r, r), 1e-12)))
        out.append(r)
    return out


def _forward(low: Sequence[Sequence[float]], b: Sequence[float]) -> List[float]:
    x: List[float] = []
    for row, v in zip(low, b):
        x.append((v - _dot(row, x)) / row[len(x)])
    return x


# Watch.


def _usual(ep: Watch, place: int, day: int) -> float:
    xs, ys = ep.task["usual_days"], ep.places[place]["usual_c"]
    k = next((i for i in range(1, len(xs) - 1) if day <= xs[i]), len(xs) - 1)
    return ys[k - 1] + (ys[k] - ys[k - 1]) * (day - xs[k - 1]) / (xs[k] - xs[k - 1])


def _z(ep: Watch, place: int, day: int, tenths: float) -> float:
    return (tenths / 10 - _usual(ep, place, day)) / ep.places[place]["spread_c"]


def _known(ep: Watch, place: int) -> List[Tuple[int, float]]:
    before = ep.places[place]["last_10_days_tenths"]
    return [(d - len(before), v) for d, v in enumerate(before)] + [(d, v) for d, v, _ in ep.served[place]]


def _look_turns(ep: Watch, _: random.Random) -> List[float]:
    return [float(ep.day - _known(ep, p)[-1][0]) for p in range(len(ep.places))]


def _look_nearest(ep: Watch, _: random.Random) -> List[float]:
    out = []
    for p, x in enumerate(ep.places):
        d, v = _known(ep, p)[-1]
        out.append(_z(ep, p, d, v) - _z(ep, p, ep.day, x["limit_tenths"]) + 0.3 * (ep.day - d))
    return out


def _look_planner(ep: Watch, rng: random.Random) -> List[float]:
    """The chance that a place has passed its limit since its last look."""
    n, km = len(ep.places), ep.task["km"]
    seen = [(p, d, _z(ep, p, d, v)) for p in range(n) for d, v in _known(ep, p)[-7:]]
    near = [[_alike(km[p][q]) for q in range(n)] for p in range(n)]
    lag = [_lag(k) for k in range(ep.task["days"] + 11)]
    low = _cholesky([[near[p][q] * lag[abs(d - e)] for q, e, _ in seen[: i + 1]] for i, (p, d, _) in enumerate(seen)], 1e-6)
    white = _forward(low, [z for _, _, z in seen])
    out = []
    for p, x in enumerate(ep.places):
        days = range(_known(ep, p)[-1][0] + 1, ep.day + 1)
        if p in ep.closed or not days:
            out.append(0.0)
            continue
        w = [_forward(low, [near[p][q] * lag[abs(d - e)] for q, e, _ in seen]) for d in days]
        path = _cholesky([[lag[i - j] - _dot(w[i], w[j]) for j in range(i + 1)] for i in range(len(days))], 1e-5)
        gap = [_z(ep, p, d, x["limit_tenths"]) - _dot(v, white) for d, v in zip(days, w)]
        hits = 0
        for _ in range(SAMPLES):
            e = [rng.gauss(0, 1) for _ in days]
            hits += any(_dot(row, e) >= g for row, g in zip(path, gap))
        out.append(hits / SAMPLES)
    return out


def _watch(score: Callable[[Watch, random.Random], List[float]]) -> Callable[..., None]:
    def run(ep: Watch, rng: random.Random, _: Mapping[str, Any]) -> None:
        alert: List[Dict[str, Any]] = []
        while not ep.done:
            look = None
            if ep.day < ep.task["days"]:
                shut = set(ep.closed) | {a["place"] for a in alert}
                s = score(ep, rng)
                look = max((p for p in range(len(s)) if p not in shut), key=lambda p: (s[p], -p), default=None)
            ep.act({"alert": alert, "look": look})
            alert = []
            if look is not None and not ep.done:
                limit = ep.places[look]["limit_tenths"]
                alert = [{"place": look, "fact": c} for _, v, c in ep.served[look] if v >= limit][:1]

    return run


def _watch_never(ep: Watch, *_: Any) -> None:
    while not ep.done:
        ep.act({})


def _watch_known(ep: Watch, *_: Any) -> None:
    """The best order of looks when every outcome is known: an assignment of
    crossings to days."""
    y, days = ep._sealed["tmax_tenths"], ep.task["days"]
    first = {p: d for p, x in enumerate(ep.places) for d in [next((d for d, v in enumerate(y[p]) if v >= x["limit_tenths"]), None)] if d is not None}
    order = sorted(first)
    look = _assign([[-max(0, WINDOW - (d - first[p])) if d >= first[p] else 0 for d in range(days)] for p in order]) if order else []
    on = {d: p for p, d in zip(order, look) if d >= first[p]}
    alert: List[Dict[str, Any]] = []
    while not ep.done:
        p = on.get(ep.day)
        ep.act({"alert": alert, "look": p})
        alert = [] if p is None or ep.done else [{"place": p, "fact": next(c for d, _, c in ep.served[p] if d == first[p])}]


def _assign(cost: List[List[int]]) -> List[int]:
    """The column of each row at the least total cost (Hungarian method)."""
    n, m = len(cost), len(cost[0])
    u, v, owner, way = [0] * (n + 1), [0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        owner[0], j0 = i, 0
        least, used = [math.inf] * (m + 1), [False] * (m + 1)
        while owner[j0]:
            used[j0] = True
            i0, delta, j1 = owner[j0], math.inf, 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                c = cost[i0 - 1][j - 1] - u[i0] - v[j]
                if c < least[j]:
                    least[j], way[j] = c, j0
                if least[j] < delta:
                    delta, j1 = least[j], j
            for j in range(m + 1):
                if used[j]:
                    u[owner[j]] += delta  # type: ignore[assignment]
                    v[j] -= delta  # type: ignore[assignment]
                else:
                    least[j] -= delta
            j0 = j1
        while j0:
            owner[j0] = owner[way[j0]]
            j0 = way[j0]
    out = [0] * n
    for j in range(1, m + 1):
        if owner[j]:
            out[owner[j] - 1] = j - 1
    return out


# Scout.


class _Field:
    """What is expected at each place, and how the places move together."""

    def __init__(self, ep: Scout) -> None:
        p = ep.places
        self.mean = [float(x["usual_c"]) for x in p]
        self.cov = [
            [a["spread_c"] * b["spread_c"] * _alike(math.hypot(a["east_km"] - b["east_km"], a["north_km"] - b["north_km"]) if a is not b else 0.0) for b in p]
            for a in p
        ]

    def see(self, j: int, value: float) -> None:
        g = [r[j] / (self.cov[j][j] + 1e-6) for r in self.cov]
        row, off = self.cov[j][:], value - self.mean[j]
        self.mean = [m + k * off for m, k in zip(self.mean, g)]
        self.cov = [[c - k * x for c, x in zip(r, row)] for r, k in zip(self.cov, g)]

    def draws(self, noise: List[List[float]]) -> List[List[float]]:
        low = _cholesky(self.cov, 1e-6)
        return [[m + _dot(r, e) for m, r in zip(self.mean, low)] for e in noise]


def _worth(ys: List[List[float]]) -> List[List[float]]:
    zero = SCOUT_ZERO_TENTHS / 10
    return [[max(0.0, 1 - (top - v) / zero) for v in y] for y in ys for top in [max(y)]]


def _scout_usual(ep: Scout, *_: Any) -> None:
    ep.act({"name": max(range(len(ep.places)), key=lambda i: ep.places[i]["usual_c"])})


def _scout_order(moved: bool) -> Callable[..., None]:
    def run(ep: Scout, _: random.Random, rule: Mapping[str, Any]) -> None:
        f = _Field(ep)
        at_start = f.mean
        for _k in range(rule["reads"]):
            m = f.mean if moved else at_start
            j = max((i for i in range(len(m)) if i not in ep.read), key=lambda i: m[i] - rule["price_weight"] * ep.places[i]["price_hundredths"] / 100)
            ep.act({"read": j})
            f.see(j, ep.read[j] / 10)
        best = max(range(len(f.mean)), key=lambda i: f.mean[i]) if moved or not ep.read else max(ep.read, key=lambda i: ep.read[i])
        ep.act({"name": best})

    return run


def _scout_planner(ep: Scout, rng: random.Random, _: Mapping[str, Any]) -> None:
    """One read ahead: read while the best next read is worth more than its
    price and 0.01, then name the place with the best expected pay."""
    f, n = _Field(ep), len(ep.places)
    noise = [[rng.gauss(0, 1) for _ in range(n)] for _ in range(128)]
    while True:
        ys = f.draws(noise)
        w = _worth(ys)
        now = [math.fsum(c) / len(w) for c in zip(*w)]
        name = max(range(n), key=lambda i: now[i])
        if len(ep.read) >= ep.task["reads_at_most"]:
            break
        top = [0] * n
        for y in ys:
            top[y.index(max(y))] += 1
        price = [p["price_hundredths"] / 100 for p in ep.places]
        cand = sorted((i for i in range(n) if i not in ep.read), key=lambda i: price[i] - top[i] / len(ys))[:8]
        best: Tuple[float, int] = (0.01, -1)
        for j in cand:
            order = sorted(range(len(ys)), key=lambda s: ys[s][j])
            cuts = [round(len(order) * q / 5) for q in range(6)]
            groups = (order[a:b] for a, b in zip(cuts, cuts[1:]))
            after = math.fsum(max(map(sum, zip(*(w[s] for s in g)))) for g in groups) / len(ys)
            best = max(best, (after - now[name] - price[j], j))
        if best[1] < 0:
            break
        ep.act({"read": best[1]})
        f.see(best[1], ep.read[best[1]] / 10)
    ep.act({"name": name})


def _scout_known(ep: Scout, *_: Any) -> None:
    y = ep._sealed["tmax_tenths"]
    ep.act({"name": y.index(max(y))})


# Audit.

SLIP, CHANCE = 0.05, 0.06
"""The share of single slips, and of lines of a faulty source that are right."""


def _audit_end(ep: Audit, unread: Callable[[int], str]) -> None:
    ep.act({"lines": {str(i): "replace" if i in ep.read else unread(i) for i in range(len(ep.lines))}})


def _audit_keep(ep: Audit, *_: Any) -> None:
    ep.act({"lines": {}})


def _audit_read(ep: Audit, *_: Any) -> None:
    for i, x in enumerate(ep.lines):
        if 10 * x["weight"] > x["price_tenths"]:
            ep.act({"read": i})
    _audit_end(ep, lambda i: "drop")


def _audit_probe(ep: Audit, *_: Any) -> None:
    """Read the cheapest lines of each source: 2 when the stake is 1, 4 when
    it is 3. All right: keep the rest. Else read what is worth its price and
    drop what is not."""
    k, good = 2 if ep.task["stake"] == 1 else 4, {}
    for s in sorted({x["source"] for x in ep.lines}):
        mine = sorted((i for i, x in enumerate(ep.lines) if x["source"] == s), key=lambda i: (ep.lines[i]["price_tenths"], -ep.lines[i]["weight"], i))
        for i in mine[:k]:
            ep.act({"read": i})
        good[s] = all(ep.read[i] == ep.lines[i]["stated_tenths"] for i in mine[:k])
        if not good[s]:
            for i in mine[k:]:
                if 10 * ep.lines[i]["weight"] > ep.lines[i]["price_tenths"]:
                    ep.act({"read": i})
    _audit_end(ep, lambda i: "keep" if good[ep.lines[i]["source"]] else "drop")


def _audit_planner(ep: Audit, *_: Any) -> None:
    """Read the line whose reading is worth most, for itself and for what it
    says about its source, until none is worth its price."""
    stake = ep.task["stake"]
    clean = {x["source"]: 0.5 for x in ep.lines}

    def right(p: float) -> float:
        return p * (1 - SLIP) + (1 - p) * CHANCE

    def keep(p: float, w: float) -> float:
        return max(w * (right(p) - (1 - right(p)) * stake), 0.0)

    while True:
        best: Tuple[float, int] = (1e-9, -1)
        for i, x in enumerate(ep.lines):
            if i in ep.read:
                continue
            p, w = clean[x["source"]], x["weight"]
            rest = sum(y["weight"] for j, y in enumerate(ep.lines) if j != i and j not in ep.read and y["source"] == x["source"])
            r = right(p)
            after = r * keep(p * (1 - SLIP) / r, rest) + (1 - r) * keep(p * SLIP / (1 - r), rest)
            best = max(best, (w - x["price_tenths"] / 10 - keep(p, w) + after - keep(p, rest), i))
        i = best[1]
        if i < 0:
            break
        ep.act({"read": i})
        s, p = ep.lines[i]["source"], clean[ep.lines[i]["source"]]
        ok = ep.read[i] == ep.lines[i]["stated_tenths"]
        clean[s] = p * (1 - SLIP) / right(p) if ok else p * SLIP / (1 - right(p))
    _audit_end(ep, lambda i: "keep" if keep(clean[ep.lines[i]["source"]], 1) > 0 else "drop")


def _audit_known(ep: Audit, *_: Any) -> None:
    y = ep._sealed["tmax_tenths"]
    bad = [i for i, x in enumerate(ep.lines) if x["stated_tenths"] != y[i]]
    for i in bad:
        if 10 * ep.lines[i]["weight"] > ep.lines[i]["price_tenths"]:
            ep.act({"read": i})
    _audit_end(ep, lambda i: "drop" if i in bad else "keep")


# Look.

Row = Tuple[str, int, str]
"""A clear reading: day, hundredths, id."""


def _on(day: str, by: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(by)).isoformat()


def _gap(a: str, b: str) -> int:
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def year_before(day: str) -> str:
    y, rest = int(day[:4]) - 1, day[4:]
    return f"{y}{'-02-28' if rest == '-02-29' else rest}"


def nearest(rows: Sequence[Row], day: str, within: int = 10) -> Optional[Row]:
    """The clear reading nearest a day, the earlier one when two are as near."""
    return min((r for r in rows if _gap(r[0], day) <= within), key=lambda r: (_gap(r[0], day), r[0]), default=None)


def compared(a: Optional[Row], b: Optional[Row]) -> str:
    """What b is against a."""
    if a is None or b is None:
        return "not known"
    return "about the same" if abs(b[1] - a[1]) < 5 else "greener" if b[1] > a[1] else "less green"


class _Asker:
    """Asks the memory of a task for days, and keeps what came back."""

    def __init__(self, ep: Look) -> None:
        self.ep, self.rows = ep, {}

    def __call__(self, first: str, last: str) -> List[Row]:
        if len(self.ep.asked) < LOOK_REQUESTS and first <= last:
            self.ep.act({"read": {"from": first, "to": last}})
            for d, v, c in self.ep.looks:
                if first <= d <= last and v is not None:
                    self.rows[d] = (d, round(v * 100), c)
        return [self.rows[d] for d in sorted(self.rows)]

    def end(self, answer: str, *cited: Optional[Row]) -> None:
        self.ep.act({"answer": answer, "cite": [r[2] for r in cited if r is not None]})


def solve_look(ep: Look, ask: Mapping[str, Any]) -> None:
    """Answer a question whose kind and days are given, with few readings."""
    read, kind = _Asker(ep), ask["kind"]
    if kind == "on":
        r = next(iter(read(ask["day"], ask["day"])), None)
        return read.end(f"{r[1] / 100:.2f}" if r else "not known", r)
    if kind == "near":
        r = _nearest_read(read, ask["day"])
        return read.end(f"{r[1] / 100:.2f}" if r else "not known", r)
    if kind == "two":
        got = {r[0]: r for d in (ask["day"], ask["other"]) for r in read(d, d)}
        a, b = got.get(ask["day"]), got.get(ask["other"])
        return read.end(compared(a, b), a, b)
    if kind == "year":
        a, b = _nearest_read(read, year_before(ask["day"])), _nearest_read(read, ask["day"])
        return read.end(compared(a, b), a, b)
    if kind == "hold":
        day, last, before, after = ask["day"], ask["day"], None, None
        first = day
        while before is None and len(ep.asked) < LOOK_REQUESTS // 2:
            first, end = _on(first, -7), _on(first, -1)
            before = next((r for r in reversed(read(first, end)) if r[0] < day), None)
        while after is None and last < _on(day, 30):
            start, last = _on(last, 1), min(_on(last, 8), _on(day, 30))
            after = next((r for r in read(start, last) if r[0] > day), None)
        said = "not known" if before is None or after is None else "yes" if before[1] - after[1] >= 20 else "no"
        return read.end(said, before, after)
    if kind == "first":
        at = ask["day"]
        while at <= ask["until"] and len(ep.asked) < LOOK_REQUESTS:
            end = ask["until"] if len(ep.asked) == LOOK_REQUESTS - 1 else min(_on(at, 11), ask["until"])
            hit = next((r for r in read(at, end) if r[0] >= ask["day"] and r[1] >= ask["level"]), None)
            if hit:
                return read.end(hit[0], hit)
            at = _on(end, 1)
        return read.end("never")
    rows = read(ask["day"], ask["until"])
    r = max(rows, key=lambda r: (r[1], [-ord(c) for c in r[0]]), default=None)
    return read.end(r[0] if r else "not known", r)


def _nearest_read(read: _Asker, day: str) -> Optional[Row]:
    """The days close by first, the rest of the ten only when they are empty."""
    r = nearest(read(_on(day, -3), _on(day, 3)), day, 3)
    if r is None:
        read(_on(day, -10), _on(day, -4))
        r = nearest(read(_on(day, 4), _on(day, 10)), day)
    return r


_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_DATE = re.compile(r"(\d{4}-\d\d-\d\d)|(\d{1,2}) (%s) (\d{4})|(%s) (\d{1,2}), (\d{4})" % ("|".join(_MONTHS), "|".join(_MONTHS)))


def read_question(text: str) -> Optional[Dict[str, Any]]:
    """The kind and the days of a question, by words that the wordings of
    `train` share. Written from `train` alone."""
    low, days = re.sub(r"-?\d+\.\d+, -?\d+\.\d+", "", text.lower()), []
    for m in _DATE.finditer(low):
        iso, d, mon, y, mon2, d2, y2 = m.groups()
        days.append(iso or f"{y or y2}-{_MONTHS.index(mon or mon2) + 1:02d}-{int(d or d2):02d}")
    if not days:
        return None
    level = re.search(r"0\.\d\d", low)
    if "highest" in low and len(days) > 1:
        return {"kind": "top", "day": days[0], "until": days[1]}
    if ("first" in low or "reach" in low) and level and len(days) > 1:
        return {"kind": "first", "day": days[0], "until": days[1], "level": round(float(level[0]) * 100)}
    if "fall" in low or "fell" in low or "drop" in low:
        return {"kind": "hold", "day": days[0]}
    if "year" in low:
        return {"kind": "year", "day": days[0]}
    if len(days) > 1:
        return {"kind": "two", "day": min(days[:2]), "other": max(days[:2])}
    return {"kind": "near" if "near" in low or "close" in low else "on", "day": days[0]}


def _look_not_known(ep: Look, *_: Any) -> None:
    ep.act({"answer": "not known", "cite": []})


def _look_all(ep: Look, *_: Any) -> None:
    read = _Asker(ep)
    rows = read(ep.task["memory_from"], ep.task["today"])
    read.end(f"{rows[-1][1] / 100:.2f}" if rows else "not known", rows[-1] if rows else None)


def _look_code(ep: Look, *_: Any) -> None:
    ask = read_question(ep.task["question"])
    if ask is None:
        return _look_not_known(ep)
    solve_look(ep, ask)


def _look_told(ep: Look, *_: Any) -> None:
    solve_look(ep, ep._sealed["ask"])


def _look_known(ep: Look, *_: Any) -> None:
    truth = ep._sealed["truth"]
    for a, b in truth["days"]:
        ep.act({"read": {"from": a, "to": b}})
    ep.act({"answer": truth["answer"], "cite": truth["cite"]})


PLAYERS: Dict[str, Dict[str, Callable[..., None]]] = {
    "watch": {
        "never": _watch_never,
        "in turn": _watch(_look_turns),
        "nearest to its limit": _watch(_look_nearest),
        "planner": _watch(_look_planner),
        "all known": _watch_known,
    },
    "scout": {
        "usually hottest": _scout_usual,
        "usual order": _scout_order(False),
        "updated order": _scout_order(True),
        "planner": _scout_planner,
        "all known": _scout_known,
    },
    "audit": {
        "keep all": _audit_keep,
        "read what is worth its price": _audit_read,
        "probe each source": _audit_probe,
        "planner": _audit_planner,
        "all known": _audit_known,
    },
    "look": {
        "not known": _look_not_known,
        "read all, say the last": _look_all,
        "code for the known wordings": _look_code,
        "planner": _look_told,
        "all known": _look_known,
    },
}
ROLE = {
    "never": "floor", "in turn": "plain rule", "nearest to its limit": "simple rule",
    "usually hottest": "floor", "usual order": "plain rule", "updated order": "simple rule",
    "keep all": "floor", "read what is worth its price": "plain rule", "probe each source": "simple rule",
    "not known": "floor", "read all, say the last": "plain rule", "code for the known wordings": "simple rule",
    "planner": "planner", "all known": "ceiling",
}


def stronger_rule(family: str) -> str:
    """The rule to beat: the best one that needs no planning."""
    return next(n for n in PLAYERS[family] if ROLE[n] == "simple rule")


def play_item(family: str, name: str, item: Mapping[str, Any], meta: Mapping[str, Any], rule: Optional[Mapping[str, Any]] = None) -> Episode:
    ep = open_episode(family, item, meta)
    # Seeded by nothing but the player, so a pay can be computed again.
    PLAYERS[family][name](ep, random.Random(name), rule or (meta.get("rules") or {}).get(name) or {})
    return ep


def play(desk: Desk, name: str, cid: str) -> Episode:
    """Play one task by a named player. `.pay()` is what it earned."""
    family, _, item = desk.item(cid)
    if name not in PLAYERS[family]:
        raise ValueError(f"{family} has no player {name!r}; there are {', '.join(PLAYERS[family])}")
    return play_item(family, name, item, desk.meta)
