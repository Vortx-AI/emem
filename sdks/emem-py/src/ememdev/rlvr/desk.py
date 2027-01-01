"""Desk tasks: an agent with few reads decides what to look at, many turns long.

    from ememdev.rlvr.desk import Desk, DeskEnv

    desk = Desk()                       # the small sample in this package, or Desk("folder/")
    env = DeskEnv(desk, "watch", "train")
    turn = env.reset(seed=7)            # turn.message: what the agent reads
    turn = env.step('{"alert": [], "look": 3}')
    while not turn.done: ...
    turn.pay                            # by watch_desk_pay@1

Three families in this package, all on daily highs that thermometers measured (NOAA
GHCN-Daily, public domain), all in the past:

- `watch`: 12 places, 28 days, one look a day. Say which place passed its
  limit, and cite the reading. Paid by `watch_desk_pay@1`.
- `scout`: an exercise, with no room shown over the simple rule. 40 places,
  each reading has a price. Name the hottest one. Paid by `scout_pay@1`.
- `audit`: 24 lines of a report from three sources, some of them wrong. Keep,
  drop or replace each. Paid by `audit_pay@1`. For evaluation only: the
  planner is level with a simple rule.

A fourth family comes with a folder of its own, not with this package:

- `look`: a question in plain words about one field, and a memory of what
  Sentinel-2 saw there. Ask the memory for days, each reading at a price, then
  answer and cite, or say "not known". Paid by `look_desk_pay@1`.

Whether a run gave an answer at all is `info["valid"]` of its last turn, never
to be read off the pay. `ememdev.rlvr.settle` holds a second version of each
pay, in which a run without an answer is paid less than any answer.

A pay is a rule over readings, never a model's opinion. An agent sees no
station name, no date and no year. The outcomes lie in the same files, so an
agent under test must hold neither the files nor a network.

These tasks do not show that RL is needed. `desk_rules` holds simple rules and
a planner for each family. On `valid` the planner beats the simple rule in
`watch` and not in `scout`. A planner can also teach by example.
"""

from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import _cbor
from ._common import b32, blake3
from .answers import _spoken
from .compare import _T95

__all__ = [
    "ACTION_RULE", "ACTION_RULES", "EVALUATION_ONLY", "FAMILIES", "PAY", "Desk", "DeskEnv", "Episode", "Mean", "Turn", "by_month", "fact_bytes",
    "USE", "open_episode", "parse_action", "recognition_prompt", "replay", "task_cid",
]

FORMAT = "emem.rlvr.desk.v1"
USE = {"watch": "train and evaluate", "scout": "an exercise: no room shown over the simple rule", "audit": "evaluation only",
       "look": "train and evaluate reading, asking and dates: a rule in code solves the wordings it knows"}
FIRST_ACTION_RULE = "desk_action@1"
ACTION_RULE = "desk_action@2"
"""How a model's text becomes an action, for new runs. A result names it, and
pays under two rules are not to be compared. Both take the same JSON object
(`parse_action`). `desk_action@2` also reads:

- a place or a line as `"7"` or `7.0`;
- on the watch desk, the look and each alert by itself: one that cannot be
  read is not used and the others are, and a look of `none` or -1 is no look;
- on the audit desk, a decision in any case and with blanks around it, and the
  decisions as a list of `{"line": 0, "do": "drop"}`. A word that is no
  decision, or one line with two, makes the whole reply unused."""
ACTION_RULES = (FIRST_ACTION_RULE, ACTION_RULE)
_NO_LOOK = ("", "none", "null", "-1")
_NO_WORD = ("", "none", "null", "nan", "inf", "-inf", "infinity", "-infinity")
PAY = {"watch": "watch_desk_pay@1", "scout": "scout_pay@1", "audit": "audit_pay@1", "look": "look_desk_pay@1"}
FAMILIES = tuple(PAY)
EVALUATION_ONLY = frozenset({"audit"})
SAMPLE = Path(__file__).with_name("desk_sample")

WINDOW = 7
"""watch_desk_pay@1: an alert this many days after the first crossing pays 0."""
SCOUT_ZERO_TENTHS = 50
"""scout_pay@1: a named place this far below the hottest pays 0."""
STRIKES = 3
"""Unreadable replies in a row of reads after which a scout, audit or look ends."""
LOOK_PRICE_HUNDREDTHS = 1
"""look_desk_pay@1: what a request costs, and each clear reading it returns."""
LOOK_REQUESTS = 12
"""look_desk_pay@1: requests at most in one task."""
_TEXT_READ = 20_000
_TRIES = 200


def task_cid(task: Mapping[str, Any]) -> str:
    return b32(blake3(_cbor.encode(dict(task))))


def fact_bytes(item: Mapping[str, Any], place: int, day: int, meta: Mapping[str, Any]) -> bytes:
    """The canonical CBOR of one reading, the same bytes as the practice
    pack's fact for that station and date. Its cid is what an agent cites."""
    import datetime as dt

    s = item["sealed"]
    if "first_day" in s:
        d0, tenths, flags = s["first_day"], s["tmax_tenths"][place][day], s["flags"][place]
        flags = flags if isinstance(flags, str) else flags[day]
    else:
        d0, tenths, flags = s["days"][place], s["tmax_tenths"][place], s["flags"][place]
        day = 0
    date = dt.date.fromisoformat(d0) + dt.timedelta(day)
    st = s["stations"][place]
    m, q, src = (c.strip() for c in flags)
    year = str(date.year)
    return _cbor.encode({
        "cell": st["cell"], "band": meta["band"], "tslot": (date - dt.date(1970, 1, 1)).days * 24 + 12, "reader": meta["reader"],
        "source": {"file": f"by_year/{year}.csv.gz", "blake3": meta["source_files"][year]},
        "row": {"station": st["id"], "date": date.isoformat(), "tenths_c": tenths, "m": m, "q": q, "s": src},
        "kind": "primary", "value": tenths / 10, "unit": "degC",
    })


# The replies.


def parse_action(reply: Any) -> Optional[Dict[str, Any]]:
    """The JSON object of a reply, by `desk_action@1`: an object as it is, or
    the last one in a text, its thinking left out as `rlvr_answer@3` does. That
    rule itself reads forecasts only, so it would find no action. None when
    there is no object. No reply raises."""
    if isinstance(reply, Mapping):
        return dict(reply)
    if not isinstance(reply, str):
        return None
    text, at, last = _spoken(reply[-_TEXT_READ:]), 0, None
    read = json.JSONDecoder().raw_decode
    for _ in range(_TRIES):
        at = text.find("{", at)
        if at < 0:
            break
        try:
            last, at = read(text, at)
        except (ValueError, RecursionError):
            at += 1
    return last


def _index(v: Any, n: int, rule: str = FIRST_ACTION_RULE) -> Optional[int]:
    if rule != FIRST_ACTION_RULE:
        if isinstance(v, str) and _WHOLE.fullmatch(v.strip()):
            v = int(v)
        elif type(v) is float and v.is_integer():
            v = int(v)
    return v if type(v) is int and 0 <= v < n else None


_WHOLE = re.compile(r"[0-9]{1,4}")


def _c(tenths: float) -> str:
    return f"{tenths / 10:.1f}"


# The episodes. What an agent may know is public; what starts with an
# underscore is sealed until the episode is over.


class Episode:
    """One task under way. `act` takes a reply and returns the next message."""

    family = ""

    def __init__(self, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> None:
        if rule not in ACTION_RULES:
            raise ValueError(f"the action rule is one of {', '.join(ACTION_RULES)}")
        self.rule = rule
        self.task: Mapping[str, Any] = item["task"]
        self._item, self._meta, self._sealed = item, meta, item["sealed"]
        self.done = False
        self.refused: List[str] = []
        """Why a reply was not used, one line each."""
        self.actions: List[Any] = []
        """The replies so far."""

    def opening(self) -> str:
        raise NotImplementedError

    def act(self, reply: Any) -> str:
        if self.done:
            raise RuntimeError("the episode is over")
        self.actions.append(reply)
        return self._act(parse_action(reply))

    def _act(self, a: Optional[Dict[str, Any]]) -> str:
        raise NotImplementedError

    def pay(self) -> float:
        """The pay of the episode. Before its end: of what was done so far."""
        raise NotImplementedError

    def no_answer(self) -> str:
        """Why the run gave no answer that can be read, or "" when it did. The
        pay does not say it: ask this. An answer may still be wrong."""
        if not self.done:
            return "it stops before the end"
        return "too many replies in a row could not be used" if self._strikes >= STRIKES else ""

    _strikes = 0

    def _index(self, v: Any, n: int) -> Optional[int]:
        return _index(v, n, self.rule)

    def _cid(self, place: int, day: int = 0) -> str:
        return b32(blake3(fact_bytes(self._item, place, day, self._meta)))

    def token(self, place: int, day: int = 0) -> str:
        """The full token of a reading. It names the cell, so it is given only
        after the end."""
        if not self.done:
            raise RuntimeError("a full token names the place, so it is shown after the end")
        return f"emem:fact:{self._sealed['stations'][place]['cell']}:{self._cid(place, day)}"


class Watch(Episode):
    """Turn k: the alerts count for day k - 1, which ends; then day k begins
    and the look is taken. The turn after the last day takes only alerts."""

    family = "watch"

    def __init__(self, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> None:
        super().__init__(item, meta, rule)
        self.day = 0
        self.places: Sequence[Mapping[str, Any]] = self.task["places"]
        self.served: List[List[Tuple[int, int, str]]] = [[] for _ in self.places]
        """For each place, the readings shown so far: day, tenths of a degree C, cid."""
        self.closed: Dict[int, int] = {}
        """Alerted place -> its share of the pay: 7 less the delay, or -7."""

    def opening(self) -> str:
        t = self.task
        rows = [
            f"place {p['place']}: limit {_c(p['limit_tenths'])}; usual highs on days {', '.join(map(str, t['usual_days']))}: "
            f"{', '.join(map(str, p['usual_c']))}; usual spread {p['spread_c']}; highs of the 10 days before: "
            f"{', '.join(_c(v) for v in p['last_10_days_tenths'])}"
            for p in self.places
        ]
        return "\n".join([
            f"You watch {len(rows)} places for {t['days']} days, day 0 to day {t['days'] - 1}. All numbers are daily high temperatures in degrees C.",
            *rows,
            "Kilometres between the places, row by row:",
            *(" ".join(map(str, r)) for r in t["km"]),
            f"Day 0 begins. Which place do you look at? {WATCH_FORMAT}",
        ])

    def _act(self, a: Optional[Dict[str, Any]]) -> str:
        days, n = self.task["days"], len(self.places)
        why, look, alerts = self._read(a, n)
        if why:
            self.refused.append(f"day {self.day}: {why}")
        shares: Dict[int, int] = {}
        for place, fact in alerts:
            if place in self.closed:
                continue
            day = next((d for d, _, cid in self.served[place] if cid == fact), None)
            limit = self.places[place]["limit_tenths"]
            values = self._sealed["tmax_tenths"][place]
            if day is None or values[day] < limit:
                share = -WINDOW
            else:
                first = next(d for d, v in enumerate(values) if v >= limit)
                share = max(0, WINDOW - (self.day - 1 - first))
            # Two alerts for one place in one reply count as the worse one, in
            # any order.
            shares[place] = min(share, shares.get(place, share))
        self.closed.update(shares)
        if self.day >= days or len(self.closed) == n:
            self.done = True
            return f"The watch is over. Pay {self.pay():.3f}."
        first = self.rule == FIRST_ACTION_RULE
        out = [f"Your reply was not used: {why}." if first else f"Not used: {why}."] if why else []
        if look is not None:
            seen = self.served[look]
            start = seen[-1][0] + 1 if seen else 0
            new = [(d, self._sealed["tmax_tenths"][look][d], self._cid(look, d)) for d in range(start, self.day + 1)]
            seen.extend(new)
            out.append(f"Day {self.day}, place {look}, limit {_c(self.places[look]['limit_tenths'])}:")
            out.extend(f"  day {d}: {_c(v)}, fact {cid}" for d, v, cid in new)
        else:
            out.append(f"Day {self.day}: no look.")
        self.day += 1
        if self.day < days:
            out.append(f"Day {self.day} begins. Alerts for day {self.day - 1}, then your look for day {self.day}.")
        else:
            out.append(f"Day {self.day - 1} was the last. Send your last alerts; there is no look left.")
        return "\n".join(out)

    def _read(self, a: Optional[Dict[str, Any]], n: int) -> Tuple[str, Optional[int], List[Tuple[int, str]]]:
        if a is None:
            return "no JSON object in it", None, []
        if self.rule != FIRST_ACTION_RULE:
            return self._read_each(a, n)
        look = a.get("look")
        if isinstance(look, list):
            if len(look) > 1:
                return "one look a day", None, []
            look = look[0] if look else None
        if look is not None and _index(look, n) is None:
            return "look is not a place", None, []
        alerts, raw = [], a.get("alert")
        for x in raw if isinstance(raw, list) else [] if raw is None else [raw]:
            place = _index(x.get("place"), n) if isinstance(x, dict) else None
            if place is None:
                return "an alert is {\"place\": a number, \"fact\": the id of its reading}", None, []
            fact = x.get("fact")
            alerts.append((place, fact.strip().rsplit(":", 1)[-1] if isinstance(fact, str) else ""))
        return "", look, alerts

    def _read_each(self, a: Dict[str, Any], n: int) -> Tuple[str, Optional[int], List[Tuple[int, str]]]:
        """The look and each alert, each judged by itself."""
        why, said = [], a.get("look")
        if isinstance(said, list) and len(said) < 2:
            said = said[0] if said else None
        none = said is None or (type(said) in (int, str) and str(said).strip().lower() in _NO_LOOK)
        look = None if none else self._index(said, n)
        if look is None and not none:
            why.append("one look a day" if isinstance(said, list) else "look is not a place")
        alerts, raw = [], a.get("alert")
        for x in raw if isinstance(raw, list) else [] if raw is None else [raw]:
            place = self._index(x.get("place"), n) if isinstance(x, dict) else None
            if place is None:
                why.append("an alert is {\"place\": a number, \"fact\": the id of its reading}")
                continue
            fact = x.get("fact")
            alerts.append((place, fact.strip().rsplit(":", 1)[-1] if isinstance(fact, str) else ""))
        return "; ".join(dict.fromkeys(why)), look, alerts

    def pay(self) -> float:
        return sum(self.closed.values()) / (WINDOW * len(self.places))

    def no_answer(self) -> str:
        used = self.closed or len(self.refused) < len(self.actions)
        return super().no_answer() or ("" if used else "no reply could be used")


class Scout(Episode):
    family = "scout"

    def __init__(self, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> None:
        super().__init__(item, meta, rule)
        self.places: Sequence[Mapping[str, Any]] = self.task["places"]
        self.read: Dict[int, int] = {}
        self.named: Optional[int] = None
        self._strikes = 0

    def opening(self) -> str:
        rows = [
            f"{p['place']}: usual {p['usual_c']}, spread {p['spread_c']}, east {p['east_km']} km, north {p['north_km']} km, "
            f"height {p['height_m']} m, price {p['price_hundredths'] / 100:.2f}"
            for p in self.places
        ]
        return "\n".join([
            f"{len(rows)} places on one day. Which had the highest temperature? For each place: the usual high for this day of the year "
            "and its usual spread in degrees C, where it lies, and the price of its reading.",
            *rows,
            f"You may read at most {self.task['reads_at_most']} places. {SCOUT_FORMAT}",
        ])

    def _act(self, a: Optional[Dict[str, Any]]) -> str:
        n = len(self.places)
        if a is not None and "name" in a:
            self.named, self.done = self._index(a["name"], n), True
            return f"Pay {self.pay():.3f}." if self.named is not None else f"That names no place. Pay {self.pay():.3f}."
        place = self._index((a or {}).get("read"), n)
        why = (
            "no place to read or to name in it" if place is None
            else "that place was read before" if place in self.read
            else "no reads are left, name a place" if len(self.read) >= self.task["reads_at_most"]
            else ""
        )
        if why or place is None:
            return self._strike(why)
        self._strikes = 0
        self.read[place] = self._sealed["tmax_tenths"][place]
        return f"Place {place}: {_c(self.read[place])}, fact {self._cid(place)}. {len(self.read)} of {self.task['reads_at_most']} reads used."

    def _strike(self, why: str) -> str:
        self.refused.append(why)
        self._strikes += 1
        self.done = self._strikes >= STRIKES
        return f"Your reply was not used: {why}." + (f" That was the last try. Pay {self.pay():.3f}." if self.done else "")

    def pay(self) -> float:
        cost = sum(self.places[p]["price_hundredths"] for p in self.read)
        if self.named is None:
            return -1.0 - cost / 100
        y = self._sealed["tmax_tenths"]
        return max(0, SCOUT_ZERO_TENTHS - (max(y) - y[self.named])) / SCOUT_ZERO_TENTHS - cost / 100

    def no_answer(self) -> str:
        return super().no_answer() or ("it names no place" if self.named is None else "")


class Audit(Episode):
    family = "audit"
    _strike = Scout._strike

    def __init__(self, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> None:
        super().__init__(item, meta, rule)
        self.lines: Sequence[Mapping[str, Any]] = self.task["lines"]
        self.read: Dict[int, int] = {}
        self.final: Dict[int, str] = {}
        self._strikes = 0

    def opening(self) -> str:
        t = self.task
        rows = [
            f"{x['line']}: source {x['source']}, station {x['station']}, day {x['day']}, says {_c(x['stated_tenths'])}, usual {x['usual_c']}, "
            f"weight {x['weight']}, price {x['price_tenths'] / 10:.1f}"
            for x in self.lines
        ]
        return "\n".join([
            f"A report states {len(rows)} daily highs in degrees C, from three sources. A source may have made the same mistake in all its lines, "
            "and a single line may be off.",
            *rows,
            "Kilometres between the stations, row by row:",
            *(" ".join(map(str, r)) for r in t["km"]),
            f"A wrong line that stays costs {t['stake']} times its weight. {AUDIT_FORMAT}",
        ])

    def _act(self, a: Optional[Dict[str, Any]]) -> str:
        n = len(self.lines)
        if a is not None and self.rule != FIRST_ACTION_RULE and isinstance(a.get("lines"), (dict, list)):
            why = self._decide(a["lines"], n)
            if why:
                return self._strike(why)
            self.done = True
            return f"Pay {self.pay():.3f}."
        if a is not None and isinstance(a.get("lines"), dict):
            for k, v in a["lines"].items():
                i = int(k) if k.isascii() and k.isdigit() and len(k) < 4 else -1
                if 0 <= i < n and str(i) == k:
                    self.final[i] = v if isinstance(v, str) else ""
            self.done = True
            return f"Pay {self.pay():.3f}."
        line = self._index((a or {}).get("read"), n)
        if line is None or line in self.read:
            return self._strike("no line to read and no decisions in it" if line is None else "that line was read before")
        self._strikes = 0
        self.read[line] = self._sealed["tmax_tenths"][line]
        return f"Line {line}: the reading is {_c(self.read[line])}, fact {self._cid(line)}."

    def _decide(self, said: Any, n: int) -> str:
        """Take the decisions, all of them or none: why not, or ""."""
        if isinstance(said, dict):
            pairs = list(said.items())
        elif all(isinstance(x, dict) and set(x) == {"line", "do"} for x in said):
            pairs = [(x["line"], x["do"]) for x in said]
        else:
            return 'the lines are not {"0": "keep"} or [{"line": 0, "do": "keep"}]'
        final: Dict[int, str] = {}
        for k, v in pairs:
            i, word = self._index(k, n), v.strip().lower() if isinstance(v, str) else None
            if i is None:
                return "it names a line that is not in the report"
            if word not in ("keep", "drop", "replace"):
                return "a decision is keep, drop or replace"
            if final.setdefault(i, word) != word:
                return "one line has two decisions"
        self.final = final
        return ""

    def pay(self) -> float:
        tenths = 0
        for i, x in enumerate(self.lines):
            w, say = 10 * x["weight"], self.final.get(i, "keep")
            if say == "replace" and i in self.read:
                tenths += w
            elif say != "drop":
                right = x["stated_tenths"] == self._sealed["tmax_tenths"][i]
                tenths += w if right and say == "keep" else -self.task["stake"] * w
            if i in self.read:
                tenths -= x["price_tenths"]
        return tenths / (10 * sum(x["weight"] for x in self.lines))


class Look(Episode):
    """A question about one field, and its memory. A request names a stretch
    of days and returns every pass in it, clear or not, up to today.

    `look_desk_pay@1`: a right answer pays 1 less `LOOK_PRICE_HUNDREDTHS` for
    each request and each clear reading returned, never below 0. Anything else
    pays 0. An answer is right when it is the sealed one, every day it rests on
    was asked for, and it cites the ids of the readings it rests on and no id
    that was not returned. So a guess pays nothing, and neither does "not
    known" without having looked. A reading returned twice is paid for twice."""

    family = "look"

    def __init__(self, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> None:
        super().__init__(item, meta, rule)
        self.looks: Sequence[Sequence[Any]] = [x for x in self._sealed["looks"] if x[0] <= self.task["today"]]
        """Day, greenness or None, id: every pass up to today."""
        self.asked: List[Tuple[str, str]] = []
        self.returned: List[Tuple[str, str]] = []
        """Day and id of each clear reading returned, in order."""
        self.answer: Any = None
        self.cited: List[str] = []
        self._strikes = 0

    def opening(self) -> str:
        t = self.task
        return "\n".join([
            f"Today is {t['today']}. The memory of this field begins on {t['memory_from']}.",
            t["question"],
            LOOK_FORMAT,
        ])

    def _act(self, a: Optional[Dict[str, Any]]) -> str:
        a = a or {}
        if "answer" in a:
            self.answer, cite = a["answer"], a.get("cite")
            cite = [cite] if isinstance(cite, str) else cite if isinstance(cite, list) else []
            self.cited = [str(c).strip().strip("[]").rsplit(":", 1)[-1] for c in cite]
            self.done = True
            return f"Pay {self.pay():.3f}."
        span = _span(a.get("read"))
        why = "no days to read and no answer in it" if span is None else "no requests are left, answer now" if len(self.asked) >= LOOK_REQUESTS else ""
        if span is None or why:
            self.refused.append(why)
            self._strikes += 1
            self.done = self._strikes >= STRIKES
            return f"Your reply was not used: {why}." + (f" That was the last try. Pay {self.pay():.3f}." if self.done else "")
        self._strikes = 0
        self.asked.append(span)
        got = [x for x in self.looks if span[0] <= x[0] <= span[1]]
        self.returned += [(d, cid) for d, v, cid in got if v is not None]
        rows = [f"{d}: {v:.2f}, id {cid}" if v is not None else f"{d}: not clear" for d, v, cid in got] or ["no pass on these days"]
        if span[1] > self.task["today"]:
            rows.append(f"after {self.task['today']}: not seen yet")
        if span[0] < self.task["memory_from"]:
            rows.append(f"before {self.task['memory_from']}: the memory holds nothing")
        return "\n".join([*rows, f"Spent so far {self.cost() / 100:.2f}. {LOOK_REQUESTS - len(self.asked)} requests left."])

    def cost(self) -> int:
        """Hundredths."""
        return LOOK_PRICE_HUNDREDTHS * (len(self.asked) + len(self.returned))

    def right(self) -> bool:
        truth = self._sealed["truth"]
        have = {c for _, c in self.returned}
        return (
            _same_answer(self.answer, truth["answer"])
            and all(_covered(a, b, self.asked) for a, b in truth["days"])
            and set(truth["cite"]) <= set(self.cited) <= have
        )

    def pay(self) -> float:
        return max(0, 100 - self.cost()) / 100 if self.done and self.answer is not None and self.right() else 0.0

    def no_answer(self) -> str:
        said = self.answer
        one = isinstance(said, (str, int, float)) and not isinstance(said, bool) and str(said).strip(" .\t\r\n").lower() not in _NO_WORD
        return super().no_answer() or ("" if one else "it gives no single answer")


def _day(v: Any) -> Optional[str]:
    import datetime as dt

    try:
        return dt.date.fromisoformat(v.strip()[:10]).isoformat() if isinstance(v, str) else None
    except ValueError:
        return None


def _span(v: Any) -> Optional[Tuple[str, str]]:
    """The first and the last day of a request: `{"from": day, "to": day}`, or
    one day as text."""
    a, b = (v.get("from"), v.get("to", v.get("from"))) if isinstance(v, Mapping) else (v, v)
    first, last = _day(a), _day(b)
    return (first, last) if first and last and first <= last else None


def _covered(first: str, last: str, asked: Sequence[Tuple[str, str]]) -> bool:
    """Every day from first to last lies in some request."""
    import datetime as dt

    day, end = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    spans = [(dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for a, b in asked]
    while day <= end:
        reach = max((b for a, b in spans if a <= day <= b), default=None)
        if reach is None:
            return False
        if reach >= end:
            return True
        day = reach + dt.timedelta(1)
    return True


def _same_answer(said: Any, truth: str) -> bool:
    """One answer, no list and no sentence: a number to two decimals, a day as
    YYYY-MM-DD, or the word asked for."""
    if isinstance(said, bool) or not isinstance(said, (str, int, float)):
        return False
    text = str(said).strip().strip(".").lower()
    if re.fullmatch(r"-?[0-9]\.[0-9]{2}", truth):
        try:
            return abs(float(text.replace("\u2212", "-")) - float(truth)) < 0.001
        except ValueError:
            return False
    return text == truth


WATCH_FORMAT = (
    'Answer with JSON only: {"alert": [{"place": 4, "fact": "<the id of the reading>"}], "look": 7}. Leave alert empty when there is nothing to '
    "report. A look shows the place's highs from your last look up to today."
)
SCOUT_FORMAT = 'Answer with JSON only: {"read": 7} to read a place, or {"name": 7} to give your answer and end.'
AUDIT_FORMAT = (
    'Answer with JSON only: {"read": 7} to read the true value of a line, or, to end, {"lines": {"0": "keep", "1": "drop", "2": "replace"}}. '
    "Replace takes the value you read, so it needs a read. A line you do not name is kept."
)
LOOK_FORMAT = (
    'Answer with JSON only: {"read": {"from": "2025-03-01", "to": "2025-03-20"}} to see the passes of these days, or, to end, '
    '{"answer": "...", "cite": ["<id>"]}.'
)
SYSTEM = {
    "watch": (
        "You guard places against heat with one look a day. For each place one alert counts. It must cite a reading that a look showed you, at or "
        "above the place's limit. It then pays 1 on the day of the first such high, 1/7 less for each day later, and 0 from the seventh day on. "
        "An alert with any other citation costs 1. A place with no alert pays 0. The pay is the mean over the places. " + WATCH_FORMAT
    ),
    "scout": (
        "You look for the hottest place. Your pay is 1 less a fifth for each degree C that the place you name stays below the hottest, never below "
        "0, less the price of every reading you took. You may name a place you did not read. No usable name pays -1. " + SCOUT_FORMAT
    ),
    "audit": (
        "You check a report before it is sent on. A right line that stays pays its weight, a wrong one costs the stake times its weight, a dropped "
        "line pays 0, a line replaced by its reading pays its weight, and each reading costs its price. The pay is the sum over the total weight. "
        + AUDIT_FORMAT
    ),
    "look": (
        "You answer a question about one field from a memory of satellite passes. The memory holds the greenness (NDVI, 0 to 1, two decimals) of "
        "each pass, or that the field was not clear to see on that day. \"The next clear look\" is the next pass with a reading. Your pay is 1 for a "
        "right answer, less 0.01 for each request and 0.01 for each reading it returns. A wrong answer pays 0. An answer counts only when you "
        "asked for every day it rests on and cite the id of each reading it rests on. When these days hold no reading that settles the "
        "question, the right answer is \"not known\", with an empty cite if no reading was used. Words mean the same in every question. Nearest: "
        "at most 10 days away, and the earlier one when two are as near. A year before: the same date one year earlier, each date taken as its "
        "nearest reading. About the same: less than 0.05 apart. A fall held: at the next clear look, at most 30 days after the fall was seen, "
        "greenness still stood 0.20 or more under the look before the fall. Never: the clear looks of the stretch asked about do not show it. "
        "Highest: the earlier day when two are as high. Give one answer: a number with two decimals, a "
        f"day as YYYY-MM-DD, or the word the question asks for. You have {LOOK_REQUESTS} requests. " + LOOK_FORMAT
    ),
}
_EPISODE = {"watch": Watch, "scout": Scout, "audit": Audit, "look": Look}


# The set of tasks.


class Desk:
    """A folder of desk tasks: `desk.json` and one `<family>-<split>.jsonl`
    each. With no folder, the small sample that comes with the package."""

    def __init__(self, path: Any = None) -> None:
        self.path = Path(path) if path is not None else SAMPLE
        self.meta: Dict[str, Any] = json.loads((self.path / "desk.json").read_text(encoding="utf-8"))
        if self.meta.get("v") != FORMAT:
            raise ValueError(f"{self.path} is not a {FORMAT} folder")
        self._items: Dict[Tuple[str, str], Dict[str, Dict[str, Any]]] = {}
        self._places: Dict[str, Dict[str, Any]] = {}
        self._passes: Dict[str, List[List[Any]]] = {}

    def splits(self, family: str) -> List[str]:
        return [f["split"] for f in self.meta["files"] if f["family"] == family]

    def items(self, family: str, split: str) -> Dict[str, Dict[str, Any]]:
        """The items of one file by task cid, in the order of the file."""
        key = (family, split)
        if key not in self._items:
            if family not in PAY:
                raise ValueError(f"no such family: {family!r}; there are {', '.join(FAMILIES)}")
            if split not in self.splits(family):
                only = " This family is for evaluation only." if family in EVALUATION_ONLY else ""
                raise ValueError(f"{family} has no split {split!r}, only {', '.join(self.splits(family)) or 'none'}.{only}")
            text = (self.path / f"{family}-{split}.jsonl").read_text(encoding="utf-8")
            got = [json.loads(line) for line in text.splitlines() if line]
            if family == "look":
                for i in got:
                    i["sealed"]["looks"] = self._looks(i["sealed"]["place"])
            self._items[key] = {task_cid(i["task"]): i for i in got}
        return self._items[key]

    def _looks(self, place: str) -> List[List[Any]]:
        """Every pass over a place of the `look` family: day, value, id."""
        if not self._places:
            text = (self.path / "look-places.jsonl").read_text(encoding="utf-8")
            self._places = {p["id"]: p for p in map(json.loads, text.splitlines())}
        if place not in self._passes:
            p = self._places[place]
            self._passes[place] = [[x["t"][:10], look_value(x), b32(blake3(look_fact(p, x, self.meta)))] for x in p["looks"]]
        return self._passes[place]

    def item(self, cid: str) -> Tuple[str, str, Dict[str, Any]]:
        """The family, the split and the item of a task."""
        for f in self.meta["files"]:
            items = self.items(f["family"], f["split"])
            if cid in items:
                return f["family"], f["split"], items[cid]
        raise KeyError(f"no task {cid} in {self.path}")

    def verify(self) -> List[Tuple[str, bool, str]]:
        """Check the files against `desk.json` and rebuild the fact of every
        reading from its row. Each check: name, whether it holds, detail."""
        out = []
        for f in self.meta["files"]:
            raw = (self.path / f["name"]).read_bytes()
            out.append((f["name"], b32(blake3(raw)) == f["blake3_b32"], f"{len(raw)} bytes"))
            items = self.items(f["family"], f["split"])
            bad = sum(facts_root(i, self.meta) != i["sealed"]["facts_blake3"] for i in items.values())
            out.append((f["name"] + " facts", not bad and len(items) == f["items"], f"{len(items) - bad} of {f['items']} items rebuild to their facts"))
        return out


def look_value(x: Mapping[str, Any]) -> Optional[float]:
    """The greenness of one pass, from the raw numbers of the image file:
    (nir - red) / (nir + red) of the means over 3 by 3 cells of 10 m, to two
    decimals. None when a cell near the point is not plants, soil or water, or
    when the cells are too dark to tell."""
    if "red" not in x:
        return None
    red, nir = (sum(x[k]) / len(x[k]) * x["scale"][i] + x["offset"][i] for i, k in enumerate(("red", "nir")))
    return round((nir - red) / (nir + red), 2) if min(x["red"] + x["nir"]) > 0 and red > 0 and nir + red > 0.02 else None


def look_fact(place: Mapping[str, Any], x: Mapping[str, Any], meta: Mapping[str, Any]) -> bytes:
    """The canonical CBOR of one pass over a place: what was read, from which
    file, row and column, and the value. Its cid is what an agent cites."""
    import calendar
    import time

    at = calendar.timegm(time.strptime(x["t"][:19], "%Y-%m-%dT%H:%M:%S"))
    v = look_value(x)
    f = {
        "cell": place["cell"], "band": meta["band"], "tslot": at // 3600, "reader": meta["reader"],
        "source": {"collection": meta["collection"], "item": x["id"], "tile": place["tile"], "row": place["row"], "col": place["col"]},
        "row": {k: x[k] for k in ("scl", "red", "nir", "scale", "offset") if k in x},
    }
    f.update({"kind": "primary", "value": v, "unit": "1"} if v is not None else {"kind": "absence", "reason": "the field was not clear to see"})
    return _cbor.encode(f)


def facts_root(item: Mapping[str, Any], meta: Mapping[str, Any]) -> str:
    """BLAKE3 over the hashes of the item's facts, place by place."""
    s = item["sealed"]
    if "looks" in s:
        return b32(blake3("".join(cid for _, _, cid in s["looks"]).encode()))
    slots = [(p, d) for p, v in enumerate(s["tmax_tenths"]) for d in (range(len(v)) if "first_day" in s else (0,))]
    return b32(blake3(*(blake3(fact_bytes(item, p, d, meta)) for p, d in slots)))


def open_episode(family: str, item: Mapping[str, Any], meta: Mapping[str, Any], rule: str = ACTION_RULE) -> Episode:
    return _EPISODE[family](item, meta, rule)


@dataclass
class Turn:
    """What one step gives back."""

    task: str
    message: str
    done: bool
    pay: Optional[float] = None
    """The pay by the family's recipe, once the episode is over."""
    info: Dict[str, Any] = field(default_factory=dict)


def _info(family: str, split: str, ep: Episode) -> Dict[str, Any]:
    return {"family": family, "split": split, "recipe": PAY[family], "refused": list(ep.refused),
            "action_rule": ep.rule, "use": USE[family], **({"valid": not ep.no_answer()} if ep.done else {})}


def replay(desk: Desk, cid: str, replies: Sequence[Any], rule: str = ACTION_RULE) -> Turn:
    """Play `replies` again, in order, and return the last turn. The same
    replies always give the same messages and the same pay. Replies after the
    end are an error. `rule` names the action rule the run was made with."""
    family, split, item = desk.item(cid)
    ep = open_episode(family, item, desk.meta, rule)
    message = ep.opening()
    for r in replies:
        message = ep.act(r)
    return Turn(cid, message, ep.done, ep.pay() if ep.done else None, _info(family, split, ep))


class DeskEnv:
    """Many turns per episode. `reset(seed=n)` draws a task, `reset(task=cid)`
    takes one, and with neither the env walks its tasks from a random start.
    `step` takes a reply and returns the next message. The pay comes with the
    last turn; every other turn has none."""

    def __init__(self, desk: Any = None, family: str = "watch", split: str = "train") -> None:
        self.desk = desk if isinstance(desk, Desk) else Desk(desk)
        self.family, self.split = family, split
        self.tasks = list(self.desk.items(family, split))
        self.system = SYSTEM[family]
        self._at = random.randrange(len(self.tasks))
        self.episode: Optional[Episode] = None
        self.current: Optional[str] = None

    def reset(self, seed: Optional[int] = None, task: Optional[str] = None) -> Turn:
        if task is None:
            if seed is not None:
                task = random.Random(seed).choice(self.tasks)
            else:
                task = self.tasks[self._at % len(self.tasks)]
                self._at += 1
        items = self.desk.items(self.family, self.split)
        if task not in items:
            raise KeyError(f"task {task} is not one of this env's tasks ({self.family}, {self.split})")
        self.current = task
        self.episode = open_episode(self.family, items[task], self.desk.meta)
        return Turn(task, self.episode.opening(), False, None, _info(self.family, self.split, self.episode))

    def step(self, reply: Any) -> Turn:
        if self.episode is None or self.current is None or self.episode.done:
            raise RuntimeError("step before reset")
        ep = self.episode
        message = ep.act(reply)
        return Turn(self.current, message, ep.done, ep.pay() if ep.done else None, _info(self.family, self.split, ep))

    def run(self) -> Dict[str, Any]:
        """The episode as one line for a runs file: `ememdev rlvr desk score`."""
        return {"task": self.current, "action_rule": self.episode.rule if self.episode else ACTION_RULE,
                "replies": list(self.episode.actions) if self.episode else []}


# Means and intervals.


@dataclass(frozen=True)
class Mean:
    """A mean over tasks, with its 95 % interval from the spread between
    calendar months: tasks of one month share their weather."""

    tasks: int
    months: int
    mean: float
    low: Optional[float]
    high: Optional[float]

    def __str__(self) -> str:
        if self.low is None:
            return f"{self.mean:+.3f} (no interval: {self.months} months are too few)"
        return f"{self.mean:+.3f} [{self.low:+.3f}, {self.high:+.3f}]"


MIN_MONTHS = 6


def by_month(months: Sequence[str], values: Sequence[float]) -> Mean:
    if not values or len(months) != len(values):
        raise ValueError("one month for each value, and at least one")
    n, mean = len(values), math.fsum(values) / len(values)
    gap: Dict[str, float] = {}
    for m, v in zip(months, values):
        gap[m] = gap.get(m, 0.0) + v - mean
    k = len(gap)
    if k < MIN_MONTHS:
        return Mean(n, k, mean, None, None)
    half = _T95[min(k - 1, len(_T95)) - 1] * math.sqrt(k / (k - 1) * math.fsum(g * g for g in gap.values())) / n
    return Mean(n, k, mean, mean - half, mean + half)


def month_of(item: Mapping[str, Any]) -> str:
    """The group a task counts in: its calendar month, or its place for the
    `look` family, where the tasks of one place share its passes."""
    s = item["sealed"]
    if "place" in s:
        return str(s["place"])
    return str(s.get("first_day") or min(s["days"]))[:7]


def recognition_prompt(desk: Desk, cid: str) -> str:
    """Does a model know this weather by heart? The opening text, and the
    question which year it is. Compare its share of right years with the share
    of the most common year; the right one is `month_of(item)[:4]`."""
    family, _, item = desk.item(cid)
    return open_episode(family, item, desk.meta).opening().rsplit("\n", 1)[0] + "\nWhich year is this from? Answer with the year only."
