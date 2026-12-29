"""How a model's text becomes a forecast: three fixed rules, by name.

`rlvr_answer@1` is `evals.parse_answer`, unchanged, for results that were
made with it, and `rlvr_answer@2` is kept for its own results.
`rlvr_answer@3` is the default for new runs. A result names the rule that
read it: rewards read by different rules are not to be compared, since the
rule alone can move a mean.

`rlvr_answer@2`, in order:

1. Only the last `MAX_TEXT` characters are read.
2. Thinking is dropped: `<think>`, `<thinking>` and `<reasoning>` blocks,
   what stands before a closing tag that nothing opened (a chat template
   opens it in the prompt), and what follows an opening tag never closed.
3. The word `abstain`, alone, abstains.
4. With a `{` in what is left, the forecast is JSON or there is none. The
   objects in the text are read from left to right. The last one that holds
   a forecast counts: `quantiles` (a list, or an object that names every
   level), or `probability`, or the levels themselves as keys. Other fields
   are passed over, and an object inside another is looked into. Loose
   numbers are never taken in its place.
5. With no `{`, `rlvr_answer@1` reads what is left, when it is at most
   `MAX_LOOSE` characters.

`rlvr_answer@3` reads what `rlvr_answer@2` does and these forms as well:

- An abstention: `I abstain`, or an object that holds no forecast and says
  `"abstain": true`, or gives `abstain` or null as its `forecast`,
  `quantiles` or `probability`.
- The keys `quantiles`, `probability`, `forecast` and `abstain` in any case.
- A level as `0.1`, `p10`, `q10` or `10%`. Two keys that name one level with
  two values hold no forecast.
- Quantiles as a list of `{"level": 0.1, "value": 3.1}`.
- A number with its unit after it, `"3.1 C"`, when the unit is the task's own.
  A number in another unit is not converted: it holds no forecast.

Nothing is sorted, clipped or filled in, no model reads the text, and no
text raises.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple, Union

__all__ = ["ANSWER_RULE", "ANSWER_RULES", "MAX_LOOSE", "MAX_TEXT", "named", "read_answer"]

FIRST_RULE = "rlvr_answer@1"
SECOND_RULE = "rlvr_answer@2"
ANSWER_RULE = "rlvr_answer@3"
"""The rule new runs use."""
ANSWER_RULES = (FIRST_RULE, SECOND_RULE, ANSWER_RULE)

MAX_TEXT = 200_000
MAX_LOOSE = 20_000
# Starts that turn out not to be JSON, and the characters they may cost
# together. A text made to be read again from every `{` stops here and holds
# no forecast.
_MAX_FAILED = 2_000
_MAX_WORK = 4_000_000
# Python gives up on JSON nested about this deep, and says not where.
_DEEP = 20_000
_OBJECT = re.compile(r'\{\s{0,200}["}]')
_TAG = re.compile(r"<(/?)(?:think|thinking|reasoning)>", re.IGNORECASE)

Answer = Union[Dict[str, Any], str]


def named(got: Any, what: str) -> Tuple[Optional[str], Dict[str, Any]]:
    """The answer rule a results file names, and what it holds by task cid:
    `{"answer_rule": "rlvr_answer@3", what: {cid: ...}}`. A file with the
    tasks alone names no rule."""
    if isinstance(got, dict) and ("answer_rule" in got or what in got):
        rule, got = got.get("answer_rule"), got.get(what)
        if rule is not None and rule not in ANSWER_RULES:
            raise ValueError(f"answer_rule is one of {', '.join(ANSWER_RULES)}, or left out")
    else:
        rule = None
    if not isinstance(got, dict):
        raise ValueError(f"it holds no {what} by task cid")
    return rule, got


def _number(text: str) -> float:
    if len(text) > 400:
        raise ValueError("a number of more than 400 digits")
    return float(text)


def _no_constant(name: str) -> float:
    raise ValueError(f"{name} is not JSON")


_JSON = json.JSONDecoder(parse_int=_number, parse_float=_number, parse_constant=_no_constant)


def _spoken(text: str) -> str:
    """The text with its thinking left out."""
    kept: List[str] = []
    depth = at = 0
    for m in _TAG.finditer(text):
        if m.group(1):
            if depth == 0:
                kept.clear()
            else:
                depth -= 1
        else:
            if depth == 0:
                kept.append(text[at : m.start()])
            depth += 1
        at = m.end()
    if depth == 0:
        kept.append(text[at:])
    return " ".join(kept).strip()


def _by_level(got: Mapping[str, Any], levels: List[float]) -> Optional[List[Any]]:
    """The values of an object whose keys are the task's levels."""
    if len(got) < len(levels):
        return None
    by: Dict[float, Any] = {}
    for k, v in got.items():
        try:
            by[round(float(str(k).strip().lower().lstrip("qp")), 9)] = v
        except (ValueError, OverflowError):
            continue
    want = [round(x, 9) for x in levels]
    return [by[x] for x in want] if all(x in by for x in want) else None


def _values(raw: Any) -> Optional[List[float]]:
    out = []
    for x in raw:
        if isinstance(x, bool) or not isinstance(x, (int, float, str)):
            return None
        try:
            v = float(x)
        except ValueError:
            return None
        if not math.isfinite(v):
            return None
        out.append(v)
    return out


def _held(got: Mapping[str, Any], levels: Optional[List[float]]) -> Any:
    """What `got` itself gives as the forecast, or None when it is not one
    that holds a forecast of this form."""
    if levels is None:
        return got.get("probability")
    if "quantiles" in got:
        q = got["quantiles"]
        return _by_level(q, levels) or [] if isinstance(q, Mapping) else q
    return _by_level(got, levels)


_PERCENT_LEVEL = re.compile(r"[pq]?(\d{1,2}(?:\.\d{1,6})?)%?")
_WITH_UNIT = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(\D\S*)\s*")


def _level(key: Any) -> Optional[float]:
    """The level a key names: `0.1`, `p10`, `q10`, `10%`; or None."""
    k = str(key).strip().lower()
    m = _PERCENT_LEVEL.fullmatch(k)
    try:
        if m and (k.endswith("%") or (k[0] in "pq" and float(m[1]) >= 1)):
            return round(float(m[1]) / 100, 9)
        return round(float(k.lstrip("qp")), 9)
    except (ValueError, OverflowError):
        return None


def _named_levels(pairs: Iterable[Tuple[Any, Any]], levels: List[float]) -> Optional[List[Any]]:
    by: Dict[float, Any] = {}
    for key, v in pairs:
        x = _level(key)
        if x is None:
            continue
        if x in by and by[x] != v:
            return None
        by[x] = v
    want = [round(x, 9) for x in levels]
    return [by[x] for x in want] if all(x in by for x in want) else None


def _held_3(got: Mapping[str, Any], levels: Optional[List[float]]) -> Any:
    """`_held` by `rlvr_answer@3`; "abstain" for an object that abstains."""
    low = {k.strip().lower(): v for k, v in got.items()}
    if levels is None:
        held = low.get("probability")
        if isinstance(held, str) and held.strip().lower() == "abstain":
            held = None
    elif "quantiles" in low:
        q = low["quantiles"]
        if isinstance(q, Mapping):
            held = _named_levels(q.items(), levels) or []
        elif isinstance(q, list) and q and all(isinstance(x, Mapping) and set(x) == {"level", "value"} for x in q):
            held = _named_levels(((x["level"], x["value"]) for x in q), levels) or []
        elif q is None or (isinstance(q, str) and q.strip().lower() == "abstain"):
            held = None
        else:
            held = q
    else:
        held = _named_levels(got.items(), levels)
    if held is not None:
        return held
    if low.get("abstain") is True:
        return "abstain"
    for key in ("forecast", "quantiles", "probability"):
        v = low.get(key, "")
        if v is None or (isinstance(v, str) and v.strip().lower() == "abstain"):
            return "abstain"
    return None


# The unit of the decks' bands, for an item that does not state it.
_BAND_UNIT = {"era5.t2m": "degC", "era5.t2m_grid": "degC", "ghcn.tmax": "degC", "ghcn.tmax_settled": "degC"}


def _without_unit(x: Any, item: Mapping[str, Any]) -> Any:
    """`"3.1 C"` as `"3.1"` when C is the unit the task's band is signed in."""
    m = _WITH_UNIT.fullmatch(x) if isinstance(x, str) else None
    if m is None:
        return x
    from .claims import same_unit

    meta = item.get("metadata") or {}
    band = (item.get("task") or {}).get("band") or meta.get("band")
    unit = (meta.get("measurement") or {}).get("unit") or _BAND_UNIT.get(str(band))
    return m[1] if unit and same_unit(str(unit), m[2]) else x


def _last_held(top: Any, levels: Optional[List[float]], _held: Callable[[Mapping[str, Any], Optional[List[float]]], Any] = _held) -> Any:
    """The last forecast in one JSON value, an outer object before what is
    inside it."""
    stack = [top]
    while stack:
        x = stack.pop()
        if isinstance(x, Mapping):
            h = _held(x, levels)
            if h is not None:
                return h
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(v for v in x if isinstance(v, (Mapping, list)))
    return None


def _from_json(text: str, levels: Optional[List[float]], held: Callable[[Mapping[str, Any], Optional[List[float]]], Any] = _held) -> Any:
    found, end, work, failed = None, 0, 0, 0
    while m := _OBJECT.search(text, end):
        at = m.start()
        try:
            top, end = _JSON.raw_decode(text, at)
        except json.JSONDecodeError as e:
            failed, work, end = failed + 1, work + e.pos - at, at + 1
        except (ValueError, RecursionError):
            failed, work, end = failed + 1, work + _DEEP, at + 1
        else:
            h = _last_held(top, levels, held)
            found = h if h is not None else found
        if failed > _MAX_FAILED or work > _MAX_WORK:
            return None
    return found


def read_answer(text: Optional[str], item: Mapping[str, Any], rule: str = ANSWER_RULE) -> Optional[Answer]:
    """Read a model's text into a forecast by a named rule (this module's
    words say how): `{"quantiles": [...]}`, `{"probability": p}`, "abstain",
    or None when the text holds no forecast the task's form reads. A
    forecast that does not fit the task (too few quantiles, p above 1) is
    given as it is, and earns what the task's recipe says."""
    from .evals import _levels, parse_answer

    if rule not in ANSWER_RULES:
        raise ValueError(f"rule is one of {', '.join(ANSWER_RULES)}")
    s = text or ""
    if rule == FIRST_RULE:
        return "abstain" if s.strip().lower() == "abstain" else parse_answer(s, item)
    s = _spoken(s[-MAX_TEXT:])
    third = rule == ANSWER_RULE
    if s.strip("\"'`*. \n").lower() in (("abstain", "i abstain") if third else ("abstain",)):
        return "abstain"
    if "{" not in s:
        return parse_answer(s, item) if len(s) <= MAX_LOOSE else None
    levels = _levels(item)
    got = _from_json(s, levels, _held_3 if third else _held)
    if third and got == "abstain":
        return "abstain"
    if third and isinstance(got, list):
        got = [_without_unit(x, item) for x in got]
    if levels is None:
        p = _values([got]) if got is not None else None
        return {"probability": p[0]} if p else None
    q = _values(got) if isinstance(got, list) else None
    return {"quantiles": q} if q else None
