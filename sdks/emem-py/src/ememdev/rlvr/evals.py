"""Plug emem's live tasks into an evaluation harness, with the standard
library only.

`eval_set` turns a deck's open tasks into items a harness can loop over:
an id (the task cid), a prompt that states what to forecast, by when and
against what, and the metadata a scorer needs. `read_answer` reads a
model's text into a forecast by a fixed, named rule (no model reads it):
`rlvr_answer@3`, or an earlier one by name (`rlvr_answer@1` is `parse_answer`).
`commit` sends a forecast before the task's lock (an account key with the
publish scope), and `score` reads each result from the server's result
route once the outcome is read. `summarize` gives the mean reward and the
skill over all the items given.

    from ememdev.rlvr import evals

    items = evals.eval_set()                         # the live weather deck
    for it in items:
        text = my_model(it["input"])
        f = evals.read_answer(text, it)             # None when it does not parse
        evals.commit(it, f if f is not None else "abstain")
    # after outcome_read_after (about 6 days after the window):
    results = evals.score(items, key="<your pk8>")
    evals.summarize(results)

With `visibility="private"`, `eval_set`, `commit` and `score` use a deck that
your account or organisation owns, with a key that has the `rlvr.private`
scope in place of `publish`. Nothing is published but a salted commitment in
the log. `org` names whose deck it is: an organisation's id, or "me".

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

from ._common import FIRST_MEAN_RULE, MEAN_RULE
from ._http import Http, RlvrHTTPError
from .answers import ANSWER_RULE, read_answer
from .score import Forecast, floor
from .score import score as _loss
from .task import Task

__all__ = ["ANSWER_RULE", "eval_set", "live_deck", "prompt", "read_answer", "parse_answer", "commit", "score", "summarize"]

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _private(visibility: str, org: Optional[str]) -> bool:
    """Whether a call is for a private deck. Any other word is an error here,
    so that a typing mistake never sends a forecast to the public deck."""
    if visibility not in ("public", "private"):
        raise ValueError('visibility is "public" or "private"')
    if org is not None and visibility != "private":
        raise ValueError('org goes with visibility="private"')
    return visibility == "private"


def _get(http: Http, path: str, params: Mapping[str, Any], private: bool, org: Optional[str]) -> Any:
    if not private:
        return http.get_json(path, params)
    # The route is open to all for public decks, so the key is asked for here.
    q = {**params, "visibility": "private", "org": org}
    return http.request("GET", path, params=q, auth=True).json()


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


def _short(x: Any) -> str:
    return f"{float(x):.3f}".rstrip("0").rstrip(".")


def usual_words(form: Mapping[str, Any], reference: Any) -> str:
    """The reference forecast in words, or "" when there is none to state."""
    r = reference if isinstance(reference, Mapping) else {}
    if "quantiles" in r:
        levels = (form.get("quantiles") or {}).get("levels") or []
        pairs = ", ".join(f"{p}: {_short(v)}" for p, v in zip(levels, r["quantiles"]))
        return f"Usual values for this date, from earlier years, by quantile level: {pairs}."
    if "probability" in r:
        return f"In earlier years this was so with probability {_short(r['probability'])} at this date."
    return ""


def reward_words(task: Mapping[str, Any]) -> str:
    """The reward rule a task names, in words a model can use."""
    rule = task.get("reward") if isinstance(task.get("reward"), Mapping) else None
    floor = _short(rule["floor"]) if rule else "-1"
    error = "the quantile error (twice the mean pinball loss)" if "quantiles" in (task.get("form") or {}) else "the error of your forecast"
    return (
        f"Your reward is (the error of the usual values minus yours) divided by {_short(task['scale'])}, at least {floor}"
        + ("" if rule else " and at most 1")
        + f"; the error is {error}. The usual values earn 0, and so does the word abstain. "
        f"A reply that holds no valid forecast earns {floor}."
    )


def _readings_words(item: Mapping[str, Any], last: int) -> str:
    got = item.get("readings") or {}
    rows = [r for r in got.get("context") or [] if r.get("value") is not None][-last:]
    # The server leaves these out; a forecaster could not hold them.
    lock = str((item.get("metadata") or {}).get("lock") or "")
    rows = [r for r in rows if not lock or str(r.get("valid")) < lock]
    if not rows:
        return "\nNo earlier reading is held for this place."
    lines = "\n".join(f"{r['valid']}: {_short(r['value'])}" for r in rows)
    return f"\nThe last {len(rows)} readings held for this place, oldest first:\n{lines}"


def prompt(item: Mapping[str, Any], last: int = 14) -> str:
    """The question for one item, from the task's own fields only. An item
    read with `eval_set(readings=True)` also states its newest `last`
    readings, the usual range when the server holds all of it, and the reward
    rule."""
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
        f"committed before {m.get('lock')}.{klass}" + _full_words(item, last)
    )


def _full_words(item: Mapping[str, Any], last: int) -> str:
    if "readings" not in item:
        return ""
    usual = usual_words(_form(item), (item["readings"] or {}).get("usual"))
    return _readings_words(item, last) + (f"\n{usual}" if usual else "") + f"\n{reward_words(item['task'])}"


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
    visibility: str = "public",
    org: Optional[str] = None,
    readings: bool = False,
) -> List[Dict[str, Any]]:
    """A deck's tasks for `day` (default: its first day still open; `deck`
    default: the weather deck that is live, see `live_deck`) as evaluation items: `id`, `input` (the prompt), `task` (the task itself),
    and `metadata` (deck, day, cell, place, band, reader, target, window,
    lock, outcome_read_after, result route, measurement when served).
    With `open_only`, tasks whose lock has passed are left out.

    With `readings`, each item also has `readings`: what the server already
    holds for the task (the newest 30 days, and the usual range when all of
    it is held), and the prompt states them and the reward rule. The server
    reads no source for this and gives nothing that was not published yet. A
    server before release 7.9.16 refuses the request. Public decks only.

    `visibility="private"` reads a deck your account, or the organisation
    `org`, owns. The items then say so, and `commit` and `score` follow them."""
    private = _private(visibility, org)
    if private and readings:
        raise ValueError("readings=True is for public decks")
    http = http or (Http(base_url=base_url) if base_url else Http())
    if deck is None:
        if private:
            raise ValueError("name the private deck: deck=...")
        deck = live_deck(day=day, http=http)
    params = {"deck": deck, "day": day, **({"readings": 1} if readings else {})}
    got = _get(http, "/v1/rlvr/tasks", params, private, org)
    owner = (got.get("held_by") or {}).get("id") if private else None
    meas = None
    try:
        decks = [] if private else http.get_json("/v1/rlvr/decks").get("decks", [])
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
        if private:
            at = t.get("at") or [None, None]
            item["metadata"].update(
                visibility="private",
                org=owner,
                place={"name": None, "lat": at[0], "lng": at[1]},
                outcomes=got.get("outcomes"),
            )
        if readings:
            item["readings"] = t.get("readings") or {}
        item["input"] = prompt(item)
        items.append(item)
    return items


def parse_answer(text: str, item: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """`rlvr_answer@1`, kept as it was for the results made with it; new
    runs use `read_answer`. Read a model's answer into a forecast, by a fixed rule: JSON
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
    visibility: Optional[str] = None,
    org: Optional[str] = None,
) -> Dict[str, Any]:
    """`POST /v1/rlvr/commit` for one item, before its lock. `forecast` is
    the wire form (`read_answer`'s output) or "abstain". Needs an account
    key with the publish scope (`$EMEM_API_KEY`). The first commit by a key
    to a task is the one scored.

    An item from a private deck is committed in private, with a key that has
    the `rlvr.private` scope: nothing is published. `visibility` need not be
    sent then, and `public` is refused for such an item. A private deck has
    one forecast for a task from an account and from an organisation, and no
    episodes."""
    http = http or Http()
    m = item.get("metadata") or {}
    of_item = m.get("visibility") or "public"
    if visibility is not None and visibility != of_item and of_item == "private":
        raise ValueError("this item is from a private deck; it is not sent as a public forecast")
    private = _private(visibility or of_item, org)
    if private and episode:
        raise ValueError("a private deck has no episodes")
    body: Dict[str, Any] = {
        "deck": m.get("deck"),
        "task": item["id"],
        "day": m.get("day"),
        "forecast": forecast if forecast is not None else "abstain",
        "track": track,
    }
    if episode:
        body["episode"] = episode
    if private:
        body["visibility"] = "private"
        owner = org or m.get("org")
        if owner:
            body["org"] = owner
    return http.post_json("/v1/rlvr/commit", body, auth=True)


_AS_SILENCE = ("late", "unopened")
"""Commits the board counts as an abstention."""


def _counts(item: Mapping[str, Any], r: Mapping[str, Any], status: Any) -> Optional[Dict[str, float]]:
    """The S and S_ref that the skill counts for a forecast that was not
    scored, as the server's board does: S_ref less the floor times the scale
    when malformed, 100 scales above S_ref when it was never revealed, and
    S_ref when it came late or did not open. None when the result does not give
    the outcome and the reference."""
    if status not in ("malformed", "unrevealed", *_AS_SILENCE):
        return None
    try:
        t = Task.from_value(item["task"])
        ref = _loss(t, Forecast.from_value(r["reference"]["forecast"]), float(r["outcome"]["value"]))
    except (KeyError, TypeError, ValueError):
        return None
    if ref is None:
        return None
    more = 0.0 if status in _AS_SILENCE else 100.0 if status == "unrevealed" else -floor(t)
    return {"score": ref + more * t.scale, "reference_score": ref}


def score(
    items: Iterable[Mapping[str, Any]],
    key: str,
    *,
    http: Optional[Http] = None,
    check: bool = False,
    visibility: Optional[str] = None,
    org: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Each item's result from `GET /v1/rlvr/result/<task>/<key>` (open).
    `status` is the server's (scored, abstained, malformed, late, void,
    unopened, or a pending reason), or `not_committed` when the key made no
    commit to the task. With `check`, the server also re-derives the reward
    record from the bytes it cites (`reward_check`).

    Items of a private deck are read in private. Each row then also has
    `outcome_observed_by_emem`, false when the outcome is your own row, and
    `outcome_says`. The server gives one answer for "no such commit" and "not
    yours to see": `not_committed` can mean a key without `rlvr.private`."""
    http = http or Http()
    out = []
    for it in items:
        path = f"/v1/rlvr/result/{it['id']}/{key}"
        m = it.get("metadata") or {}
        private = _private(visibility or m.get("visibility") or "public", org)
        try:
            r = _get(http, path, {"check": "1" if check else None}, private, org or m.get("org"))
        except RlvrHTTPError as e:
            if e.status == 404:
                out.append({"id": it["id"], "status": "not_committed", "detail": e.message})
                continue
            raise
        if private:
            v = ((r.get("reward") or {}).get("body") or {}).get("value") or {}
            out.append({**_private_row(it["id"], path, r), "counts_as": _counts(it, v, r.get("status"))})
            continue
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
                "counts_as": _counts(it, r, r.get("status")),
            }
        )
    return out


def _private_row(task: str, path: str, r: Mapping[str, Any]) -> Dict[str, Any]:
    """A private result in the fields of a public one."""
    rw = r.get("reward") or {}
    v = (rw.get("body") or {}).get("value") or {}
    ended = r.get("result") or {}
    scored = v.get("scored") or {}
    # An unrevealed seal has a reward and no signed record.
    reward = v.get("reward") if rw else ended.get("reward")
    return {
        "id": task,
        "status": r.get("status"),
        "why": r.get("why"),
        "reward": reward,
        "score": scored.get("score"),
        "reference_score": scored.get("reference_score"),
        "outcome": (v.get("outcome") or {}).get("value"),
        "outcome_token": (v.get("outcome") or {}).get("token"),
        "reward_token": rw.get("token"),
        "reward_check": rw.get("check"),
        "fixed_in_time": (r.get("proof") or {}).get("fixed_in_time"),
        "result": path,
        "visibility": "private",
        "held_by": r.get("held_by"),
        "outcome_observed_by_emem": (r.get("outcomes") or {}).get("outcome_observed_by_emem"),
        "outcome_says": (r.get("outcomes") or {}).get("says"),
    }


def summarize(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Counts by status, the mean reward and the skill over all the items
    given. This is a harness summary, not the board, which weighs every task
    the deck issued.

    The mean reward is `rlvr_mean@2`: every item counts, except a void one and
    one whose outcome is not read yet (`pending`). An item with no commit, or
    whose commit came late or did not open, counts 0, as an abstention.
    `mean_of_answered` is the mean before `ememdev` 2.5.3 (`rlvr_mean@1`), over
    the items with a reward alone. Do not compare the two.

    The skill is 1 - sum(S) / sum(S_ref). An abstained, late or unopened item
    counts as the reference, a malformed one at the recipe's floor and an
    unrevealed one at 100 scales above the reference, as on the board;
    `skill_counts_at_floor` counts the last two. When an item that has to count
    does not say what the reference scored, such as one with no commit, no
    skill is stated: it is None, and `skill_leaves_out` says for how many."""
    by: Dict[str, int] = {}
    rewards: List[float] = []
    counted: List[float] = []
    s = s_ref = 0.0
    at_floor = left_out = pending = 0
    for r in results:
        status = str(r.get("status"))
        by[status] = by.get(status, 0) + 1
        has = isinstance(r.get("reward"), (int, float))
        if has:
            rewards.append(r["reward"])
        if status == "void":
            continue
        if status.startswith("pending"):
            pending += 1
            continue
        counted.append(r["reward"] if has else 0.0)
        ref = r.get("reference_score")
        c = r.get("counts_as")
        if status == "scored" and ref is not None and r.get("score") is not None:
            s += r["score"]
            s_ref += ref
        elif status == "abstained" and ref is not None:
            s += ref
            s_ref += ref
        elif c:
            s += c["score"]
            s_ref += c["reference_score"]
            at_floor += status in ("malformed", "unrevealed")
        else:
            left_out += 1
    return {
        "n": len(results),
        "by_status": by,
        "with_reward": len(rewards),
        "counted": len(counted),
        "pending": pending,
        "mean_reward": (sum(counted) / len(counted)) if counted else None,
        "mean_rule": MEAN_RULE,
        "mean_of_answered": (sum(rewards) / len(rewards)) if rewards else None,
        "mean_of_answered_rule": FIRST_MEAN_RULE,
        "skill": (1.0 - s / s_ref) if s_ref > 0 and not left_out else None,
        "skill_counts_at_floor": at_floor,
        "skill_leaves_out": left_out,
        "is": "a summary over these items, not the board: the board weighs every task the deck issued to a key's window",
    }
