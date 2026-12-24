"""Plug emem's live tasks into an evaluation harness, with the standard
library only.

`eval_set` turns a deck's open tasks into items a harness can loop over:
an id (the task cid), a prompt that states what to forecast, by when and
against what, and the metadata a scorer needs. `parse_answer` reads a
model's text into a forecast by a fixed rule (no model reads it).
`commit` sends a forecast before the task's lock (an account key with the
publish scope), and `score` reads each result from the server's result
route once the outcome is read. `summarize` gives the mean reward and the
skill over what scored.

    from ememdev.rlvr import evals

    items = evals.eval_set()                         # the live weather deck
    for it in items:
        text = my_model(it["input"])
        f = evals.parse_answer(text, it)            # None when it does not parse
        evals.commit(it, f if f is not None else "abstain")
    # after outcome_read_after (about 6 days after the window):
    results = evals.score(items, key="<your pk8>")
    evals.summarize(results)

A live task locks before its window opens and counts only when an outside
time-stamping authority fixes the commit before the lock, so the outcome
did not exist when the forecast was made: live evaluation is
contamination-resistant. The outcome of the weather deck is the ERA5
reanalysis value (an estimate that assimilates observations), not a
thermometer reading; the first live rewards are read after 2026-12-10
12:30 UTC. For immediate rewards on past days, use `ememdev.rlvr.env`
(replay: leak-limited, for training).
"""

from __future__ import annotations

import json
import math
import re
import warnings
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ._http import Http, RlvrHTTPError

__all__ = ["eval_set", "live_deck", "prompt", "parse_answer", "commit", "score", "summarize"]

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _form(item: Mapping[str, Any]) -> Mapping[str, Any]:
    return (item.get("task") or {}).get("form") or {}


def _levels(item: Mapping[str, Any]) -> Optional[List[float]]:
    q = _form(item).get("quantiles")
    return list(q["levels"]) if isinstance(q, Mapping) and "levels" in q else None


_PICKED = {
    "first": "the first usable reading",
    "mean": "the mean of the readings",
    "max": "the largest reading",
    "min": "the smallest reading",
}


def _picked(item: Mapping[str, Any], target: Optional[str]) -> str:
    """How the task's own resolution picks its outcome, in words."""
    how = (item.get("task") or {}).get("resolution")
    if isinstance(how, str) and how in _PICKED:
        return _PICKED[how]
    return f"the reading nearest {target}"


def prompt(item: Mapping[str, Any]) -> str:
    """The question for one item, from the task's own fields only."""
    m = item.get("metadata") or {}
    place = m.get("place") or {}
    where = place.get("name") or m.get("cell")
    if place.get("lat") is not None and place.get("lng") is not None:
        where = f"{where} (lat {place['lat']}, lng {place['lng']}, cell {m.get('cell')})"
    meas = m.get("measurement") or {}
    unit = f" in {meas['unit']}" if meas.get("unit") else ""
    klass = f" The outcome is a {meas['class']} value." if meas.get("class") else ""
    window = m.get("window") or [None, None]
    how = _picked(item, m.get("target"))
    levels = _levels(item)
    if levels is not None:
        ask = (
            f"Give the {', '.join(str(x) for x in levels)} quantiles of the value{unit}, "
            f"as {len(levels)} non-decreasing numbers in that order."
        )
    else:
        p = _form(item).get("probability") or {}
        ask = (
            f"Give the probability, from 0 to 1, that the value is {p.get('op')} "
            f"{p.get('threshold')}{unit}."
        )
    return (
        f"Forecast {m.get('band')} (read with {m.get('reader')}) at {where}, {how} "
        f"within the window {window[0]} to {window[1]} (UTC). {ask} The forecast must be "
        f"committed before {m.get('lock')}.{klass}"
    )


# The first deck of the weather line. A deck that ends names no successor
# here: the server does, and `live_deck` follows it.
FIRST_WEATHER_DECK = "era5-t2m-72h"


def _next_deck(decks: Sequence[Mapping[str, Any]], name: str, day: Optional[str]) -> Optional[str]:
    """The live deck that has taken over from `name` on `day` (default: the
    next day a forecast can still be made for), or None while it runs."""
    this = next((d for d in decks if name in (d.get("name"), d.get("cid"))), None)
    if this is None:
        return None
    until = (this.get("issues") or {}).get("until")
    first = day or this.get("first_open_day")
    if not until or not first or str(first) < str(until):
        return None
    for d in decks:
        issues = d.get("issues") or {}
        if issues.get("supersedes") == this.get("name") and issues.get("status") == "live":
            return d.get("name")
    return None


def live_deck(
    name: str = FIRST_WEATHER_DECK,
    *,
    day: Optional[str] = None,
    http: Optional[Http] = None,
    base_url: Optional[str] = None,
) -> str:
    """The deck that issues tasks now (or for `day`) in the line that `name`
    belongs to, from `GET /v1/rlvr/decks`. A deck stops on the day its
    successor starts, so a name in a program goes out of date. A server that
    does not say when its decks end gives `name` back."""
    http = http or (Http(base_url=base_url) if base_url else Http())
    decks = http.get_json("/v1/rlvr/decks").get("decks", [])
    seen = {name}
    while True:
        after = _next_deck(decks, name, day)
        if after is None or after in seen:
            return name
        seen.add(after)
        name = after


def _say_when_ended(decks: Sequence[Mapping[str, Any]], deck: str, day: Optional[str]) -> None:
    after = _next_deck(decks, deck, day)
    if after is not None:
        warnings.warn(
            f"the deck {deck} has issued its last task; {after} took over. "
            "Call eval_set() without a deck to follow the live one.",
            stacklevel=3,
        )


def eval_set(
    deck: Optional[str] = None,
    *,
    day: Optional[str] = None,
    http: Optional[Http] = None,
    base_url: Optional[str] = None,
    open_only: bool = True,
) -> List[Dict[str, Any]]:
    """A deck's tasks for `day` (default: its first day still open; `deck`
    default: the weather deck that is live, see `live_deck`) as evaluation items: `id`, `input` (the prompt), `task` (the task itself),
    and `metadata` (deck, day, cell, place, band, reader, target, window,
    lock, outcome_read_after, result route, measurement when served).
    With `open_only`, tasks whose lock has passed are left out."""
    http = http or (Http(base_url=base_url) if base_url else Http())
    if deck is None:
        deck = live_deck(day=day, http=http)
    got = http.get_json("/v1/rlvr/tasks", {"deck": deck, "day": day})
    meas = None
    try:
        decks = http.get_json("/v1/rlvr/decks").get("decks", [])
        _say_when_ended(decks, deck, day)
        for d in decks:
            if d.get("name") == got.get("deck") and isinstance(d.get("measurement"), Mapping):
                m = d["measurement"]
                meas = {"class": m.get("estimate_kind"), "unit": m.get("unit"), "quantity": m.get("quantity")}
    except RlvrHTTPError:
        meas = None
    items = []
    for t in got.get("tasks", []):
        if open_only and t.get("open") is False:
            continue
        item = {
            "id": t.get("cid"),
            "task": t.get("task"),
            "metadata": {
                "deck": got.get("deck"),
                "deck_cid": got.get("deck_cid"),
                "day": got.get("day"),
                "cell": t.get("cell"),
                "place": t.get("place"),
                "band": t.get("band"),
                "reader": t.get("reader"),
                "target": t.get("target"),
                "window": t.get("window"),
                "lock": t.get("lock"),
                "outcome_read_after": t.get("outcome_read_after"),
                "result": t.get("result"),
                "measurement": meas,
            },
        }
        item["input"] = prompt(item)
        items.append(item)
    return items


def parse_answer(text: str, item: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Read a model's answer into a forecast, by a fixed rule: JSON
    (`{"quantiles": [...]}`, `{"probability": p}` or a list) first; else
    `level: value` pairs naming every level; else exactly as many numbers as
    the task has levels (one for a probability). None when the text does
    not fit. Nothing is sorted, clipped or guessed: a forecast that parses
    but does not fit the task (decreasing quantiles, p above 1) is returned
    as it is. It then earns what the task's recipe says: -1 under
    `rlvr_reward@1`, the task's floor under `rlvr_reward@2`. `rlvr_reward@3`
    sorts decreasing quantiles and scores them. Text that is not JSON and holds
    a run of more than 64 digits does not fit. No text raises."""
    levels = _levels(item)
    s = (text or "").strip()
    try:
        j = json.loads(s)
        if isinstance(j, Mapping) and set(j) == {"quantiles"} and levels is not None:
            return {"quantiles": [float(x) for x in j["quantiles"]]}
        if isinstance(j, Mapping) and set(j) == {"probability"} and levels is None:
            return {"probability": float(j["probability"])}
        if isinstance(j, list) and levels is not None and len(j) == len(levels):
            return {"quantiles": [float(x) for x in j]}
        if isinstance(j, (int, float)) and not isinstance(j, bool) and levels is None:
            return {"probability": float(j)}
    except (ValueError, TypeError, OverflowError, RecursionError):
        pass
    # The patterns below take time in the square of a run of digits or spaces.
    if re.search(r"\d{65}", s):
        return None
    s = re.sub(r"\s+", " ", s)
    if levels is not None:
        pairs = re.findall(rf"(?:q|p)?\s*({_NUM})\s*[:=]\s*({_NUM})", s)
        if pairs:
            by = {}
            for lv, val in pairs:
                try:
                    by[float(lv)] = float(val)
                except ValueError:
                    continue
            if all(any(math.isclose(k, lv, abs_tol=1e-9) for k in by) for lv in levels):
                return {
                    "quantiles": [next(by[k] for k in by if math.isclose(k, lv, abs_tol=1e-9)) for lv in levels]
                }
        nums = re.findall(_NUM, s)
        if len(nums) == len(levels):
            return {"quantiles": [float(x) for x in nums]}
        return None
    nums = re.findall(_NUM, s)
    if len(nums) == 1:
        return {"probability": float(nums[0])}
    return None


def commit(
    item: Mapping[str, Any],
    forecast: Any,
    *,
    http: Optional[Http] = None,
    track: str = "closed_book",
    episode: Optional[str] = None,
) -> Dict[str, Any]:
    """`POST /v1/rlvr/commit` for one item, before its lock. `forecast` is
    the wire form (`parse_answer`'s output) or "abstain". Needs an account
    key with the publish scope (`$EMEM_API_KEY`). The first commit by a key
    to a task is the one scored."""
    http = http or Http()
    m = item.get("metadata") or {}
    body: Dict[str, Any] = {
        "deck": m.get("deck"),
        "task": item["id"],
        "day": m.get("day"),
        "forecast": forecast if forecast is not None else "abstain",
        "track": track,
    }
    if episode:
        body["episode"] = episode
    return http.post_json("/v1/rlvr/commit", body, auth=True)


def score(
    items: Iterable[Mapping[str, Any]],
    key: str,
    *,
    http: Optional[Http] = None,
    check: bool = False,
) -> List[Dict[str, Any]]:
    """Each item's result from `GET /v1/rlvr/result/<task>/<key>` (open).
    `status` is the server's (scored, abstained, malformed, late, void,
    unopened, or a pending reason), or `not_committed` when the key made no
    commit to the task. With `check`, the server also re-derives the reward
    record from the bytes it cites (`reward_check`)."""
    http = http or Http()
    out = []
    for it in items:
        path = f"/v1/rlvr/result/{it['id']}/{key}"
        try:
            r = http.get_json(path, {"check": "1" if check else None})
        except RlvrHTTPError as e:
            if e.status == 404:
                out.append({"id": it["id"], "status": "not_committed", "detail": e.message})
                continue
            raise
        scored = r.get("scored") or {}
        rw = r.get("reward") or {}
        out.append(
            {
                "id": it["id"],
                "status": r.get("status"),
                "why": r.get("why"),
                "reward": scored.get("reward"),
                "score": scored.get("score"),
                "reference_score": scored.get("reference_score"),
                "outcome": (r.get("outcome") or {}).get("value"),
                "outcome_token": (r.get("outcome") or {}).get("token"),
                "reward_token": rw.get("token"),
                "reward_check": rw.get("check"),
                "fixed_in_time": (r.get("proof_bundle") or {}).get("fixed_in_time"),
                "result": path,
            }
        )
    return out


def summarize(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Counts by status, the mean reward over the tasks with a reward, and
    the skill 1 - sum(S) / sum(S_ref) over scored and abstained tasks (an
    abstention counts as the reference). This is a harness summary over the
    items given, not the board, which weighs every task the deck issued.

    A malformed or unrevealed forecast has no score, so the skill leaves it
    out, and `skill_leaves_out` counts it. The mean reward holds its floor,
    so compare two models on the mean reward."""
    by: Dict[str, int] = {}
    for r in results:
        by[str(r.get("status"))] = by.get(str(r.get("status")), 0) + 1
    rewards = [r["reward"] for r in results if isinstance(r.get("reward"), (int, float))]
    s = s_ref = 0.0
    for r in results:
        if r.get("status") == "scored":
            s += r["score"]
            s_ref += r["reference_score"]
        elif r.get("status") == "abstained":
            s += r["reference_score"]
            s_ref += r["reference_score"]
    return {
        "n": len(results),
        "by_status": by,
        "with_reward": len(rewards),
        "mean_reward": (sum(rewards) / len(rewards)) if rewards else None,
        "skill": (1.0 - s / s_ref) if s_ref > 0 else None,
        "skill_leaves_out": sum(by.get(k, 0) for k in ("malformed", "unrevealed")),
        "is": "a summary over these items, not the board: the board weighs every task the deck issued to a key's window",
    }
