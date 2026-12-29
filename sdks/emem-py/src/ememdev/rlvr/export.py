"""Training exports: emem's RLVR records as dataset rows that keep their
provenance, and an offline check of those rows.

Three sources give rows:

- a key's trace (`GET /v1/rlvr/trace/<pk8>`, and its training lines with
  `?format=jsonl`): live commits that resolved, each row under the trace's
  root, with the sealed note's reveal and the `rlvr_reward@1` token;
- a private deck (`export_private`): your own forecasts, each with the signed
  `emem.rlvr.private_reward.v1` record your account can read;
- a closed replay episode (`POST /v1/rlvr/episodes/close` or
  `GET /v1/rlvr/episodes/<id>`): each answer's signed
  `emem.rlvr.replay_reward.v1` record, which names the transcript's handle.

Every row (schema `emem.rlvr.dataset_row.v1`) holds the task cid and, when
the SDK can rebuild it, the task itself; the forecast; the outcome value and
its `emem:fact:` token; the reference forecast; the score and the reward;
the reward's token (trace) or its signed record (replay); the measurement
class when the server serves one; the lock and the window (ISO and Unix) for
a split by time; and the bytes `verify` checks.

    from ememdev.rlvr import export
    rows = export.export_trace("nthqi7ky")              # a key's resolved rows
    export.write_jsonl(rows, "trace.jsonl")
    for v in export.verify(rows, pubkey_b32=PINNED):    # no network
        assert v.ok, v.failed()

Nothing here judges a forecast: every number comes from the server's
records or from the pinned recipe (`score.reward`, `baseline.reference`).
"""

from __future__ import annotations

import base64
import calendar
import json
import math
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ._http import Http, RlvrHTTPError

__all__ = [
    "ROW_SCHEMA",
    "TrainingLines",
    "read_training_lines",
    "read_trace",
    "read_transcript",
    "read_episode",
    "read_decks",
    "fetch_facts",
    "rows_from_trace",
    "rows_from_episode",
    "rows_from_private",
    "export_trace",
    "export_episode",
    "export_private",
    "write_jsonl",
    "read_jsonl",
    "write_parquet",
    "split_by_time",
    "Check",
    "RowVerdict",
    "verify",
]

ROW_SCHEMA = "emem.rlvr.dataset_row.v1"
REPLAY_SCHEMA = "emem.rlvr.replay_reward.v1"
PRIVATE_SCHEMA = "emem.rlvr.private_reward.v1"
PRIVATE_WAITS = ("pending", "waiting", "not_logged")
"""What a private deck's task list says of a forecast that is not settled."""
TASK_TOKEN_PREFIX = "emem:task:"
# The reward records cite hourly ERA5 facts: a fact's valid time is its
# tslot times this (crates/emem-api-rest/src/rlvr_episode.rs, recheck_answer).
HOUR_S = 3_600
REL = 1e-9


def _iso(t: Optional[int]) -> Optional[str]:
    if t is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(t)))


def _unix(s: Any) -> Optional[int]:
    if s is None:
        return None
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return int(s)
    text = str(s)
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            return calendar.timegm(time.strptime(text, fmt))
        except ValueError:
            continue
    return None


def _b32(data: bytes) -> str:
    return base64.b32encode(bytes(data)).decode("ascii").rstrip("=").lower()


def _b32d(text: str) -> bytes:
    t = text.strip().upper()
    return base64.b32decode(t + "=" * (-len(t) % 8))


# ------------------------------------------------------------------ reads --


@dataclass
class TrainingLines:
    """A key's training lines and the trace root they were cut from."""

    lines: List[Dict[str, Any]]
    size: Optional[int]
    root_b32: Optional[str]
    token: Optional[str]


def read_training_lines(key: str, size: Optional[int] = None, *, http: Optional[Http] = None) -> TrainingLines:
    """`GET /v1/rlvr/trace/<key>?format=jsonl`: one line per resolved row, with
    the root of the rows they come from (the x-emem-trace-* headers)."""
    lines, headers = (http or Http()).get_jsonl(f"/v1/rlvr/trace/{key}", {"format": "jsonl", "size": size})
    n = headers.get("x-emem-trace-size")
    return TrainingLines(
        lines=lines,
        size=int(n) if n and n.isdigit() else None,
        root_b32=headers.get("x-emem-trace-root"),
        token=headers.get("x-emem-trace-token"),
    )


def read_trace(key: str, size: Optional[int] = None, *, http: Optional[Http] = None) -> Dict[str, Any]:
    """`GET /v1/rlvr/trace/<key>`: the rows with their canonical bytes, the
    root and the `emem:rvt:` token."""
    return (http or Http()).get_json(f"/v1/rlvr/trace/{key}", {"size": size})


def read_transcript(handle: str, facts: bool = False, *, http: Optional[Http] = None) -> Dict[str, Any]:
    """`GET /v1/rlvr/transcripts/<handle>` (open): a closed episode's signed
    transcript, its log note and inclusion proof; with `facts`, every
    served reading's canonical CBOR as hex."""
    return (http or Http()).get_json(f"/v1/rlvr/transcripts/{handle}", {"facts": "1" if facts else None})


def read_episode(episode: str, facts: bool = False, *, http: Optional[Http] = None) -> Dict[str, Any]:
    """`GET /v1/rlvr/episodes/<id>`: the episode's view by its id, with the
    reward records whole once it is closed."""
    return (http or Http()).get_json(f"/v1/rlvr/episodes/{episode}", {"facts": "1" if facts else None})


def read_decks(*, http: Optional[Http] = None) -> Dict[str, Dict[str, Any]]:
    """`GET /v1/rlvr/decks`, keyed by deck name and by deck cid."""
    out: Dict[str, Dict[str, Any]] = {}
    for d in (http or Http()).get_json("/v1/rlvr/decks").get("decks", []):
        out[d.get("name")] = d
        out[d.get("cid")] = d
    return out


def fetch_facts(cids: Iterable[str], *, http: Optional[Http] = None) -> Dict[str, bytes]:
    """The canonical CBOR of each fact, from `GET /v1/facts/<cid>` (open).
    A cid the server does not hold is left out."""
    http = http or Http()
    out: Dict[str, bytes] = {}
    for cid in dict.fromkeys(cids):
        try:
            out[cid] = http.request("GET", f"/v1/facts/{cid}", accept="application/cbor").body
        except RlvrHTTPError as e:
            if e.status != 404:
                raise
    return out


# ------------------------------------------------------------------- rows --


def _measurement(deck: Optional[Mapping[str, Any]], line: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The measurement class the server serves for the outcome: a training
    line's `outcome_class` when it has one, else the deck's `measurement`
    object. None when neither is served."""
    if line and line.get("outcome_class"):
        return {"class": line["outcome_class"], "from": "training line"}
    m = (deck or {}).get("measurement")
    if not isinstance(m, Mapping):
        return None
    src = m.get("source") if isinstance(m.get("source"), Mapping) else {}
    return {
        "class": m.get("estimate_kind") or m.get("class"),
        "quantity": m.get("quantity"),
        "unit": m.get("unit"),
        "statistic": m.get("statistic"),
        "provenance_class": m.get("provenance_class"),
        "source_release": src.get("release") if isinstance(src, Mapping) else None,
        "schema": m.get("schema"),
        "from": "deck",
    }


def _task_from_deck(deck: Optional[Mapping[str, Any]], cid: str, window_start: Optional[int]) -> Optional[Dict[str, Any]]:
    """Rebuild a task from its deck: the same deck issues the same tasks on
    any machine. None when the deck is unknown or blake3 is missing."""
    if not deck or not isinstance(deck.get("deck"), Mapping) or window_start is None:
        return None
    try:
        from .deck import read_deck

        d = read_deck(deck["deck"])
        # A window deck's window opens at the start of its issue day.
        target_day = (window_start + getattr(d, "half_window_s", 0)) // 86_400
        for day in (target_day, target_day - 1, target_day + 1):
            for t in d.tasks_for_day(day):
                if t.cid() == cid:
                    return t.to_value()
    except (ImportError, ValueError, TypeError, KeyError):
        return None
    return None


def _place(deck: Optional[Mapping[str, Any]], cell: Optional[str]) -> Optional[Dict[str, Any]]:
    if not deck or not cell:
        return None
    cells = (deck.get("deck") or {}).get("cells") or []
    places = deck.get("places") or []
    if cell in cells:
        i = cells.index(cell)
        return places[i] if i < len(places) else None
    return None


_LINE_KEYS = {
    "row", "key", "task", "deck", "cell", "band", "lock", "window", "track", "transcript",
    "forecast", "outcome", "outcome_token", "reference", "score", "reference_score", "reward", "status",
}


def rows_from_trace(
    trace: Mapping[str, Any],
    lines: Optional[TrainingLines] = None,
    decks: Optional[Mapping[str, Mapping[str, Any]]] = None,
    results: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Dataset rows from a key's trace. `lines` (the jsonl export) must be
    cut from the same rows: its root must be the trace's, else ValueError.
    Fields a newer server adds to training lines are kept under
    `line_extra`. `results` (task cid -> the result route's answer) adds the
    reference's input tokens and the task's bytes."""
    by_index: Dict[int, Mapping[str, Any]] = {}
    if lines is not None:
        if lines.root_b32 and trace.get("root_b32") and lines.root_b32 != trace.get("root_b32"):
            raise ValueError(
                f"the training lines' root {lines.root_b32} is not the trace's {trace.get('root_b32')}: "
                "read both with the same ?size="
            )
        by_index = {int(x.get("row", i)): x for i, x in enumerate(lines.lines)}
    out = []
    for r in trace.get("rows", []):
        row = r.get("row") or json.loads(r["canonical"])
        idx = int(r.get("index", len(out)))
        line = by_index.get(idx)
        if line is not None and line.get("task") != row.get("task"):
            raise ValueError(f"training line {idx} names task {line.get('task')}, the trace row {row.get('task')}")
        deck = (decks or {}).get(row.get("deck")) or (decks or {}).get(row.get("deck_name"))
        window = row.get("window") or [None, None]
        window_unix = [_unix(window[0]), _unix(window[1])]
        scored = row.get("scored") or {}
        outcome = row.get("outcome") or {}
        reference = row.get("reference") or {}
        res = (results or {}).get(row.get("task")) or {}
        bundle = res.get("proof_bundle") or {}
        task_json = bundle.get("task") or _task_from_deck(deck, row.get("task"), window_unix[0])
        out.append(
            {
                "v": ROW_SCHEMA,
                "source": "trace",
                "key": row.get("key"),
                "deck": row.get("deck"),
                "deck_name": row.get("deck_name"),
                "task": row.get("task"),
                "task_token": row.get("task_token") or f"{TASK_TOKEN_PREFIX}{row.get('task')}",
                "task_json": task_json,
                "task_cbor_hex": bundle.get("task_cbor_hex"),
                "cell": row.get("cell"),
                "band": row.get("band"),
                "place": _place(deck, row.get("cell")),
                "lock": row.get("lock"),
                "lock_unix": _unix(row.get("lock")),
                "window": window,
                "window_unix": window_unix,
                "as_of": None,
                "track": row.get("track"),
                "transcript": row.get("episode") or None,
                "transcript_token": None,
                "forecast": row.get("forecast"),
                "outcome": outcome.get("value"),
                "outcome_valid": outcome.get("valid"),
                "outcome_token": outcome.get("token"),
                "reference": reference.get("forecast"),
                "reference_rule": reference.get("rule"),
                "reference_readings": reference.get("readings"),
                "reference_inputs": [x.get("token") for x in ((res.get("reference") or {}).get("inputs") or [])] or None,
                "score": scored.get("score"),
                "reference_score": scored.get("reference_score"),
                "reward": row.get("reward"),
                "status": row.get("status"),
                "why": row.get("why"),
                "reward_token": row.get("reward_token"),
                "reward_record": None,
                "fixed_in_time": row.get("fixed_in_time"),
                "anchored_at": row.get("anchored_at"),
                "measurement": _measurement(deck, line),
                "line_extra": {k: v for k, v in (line or {}).items() if k not in _LINE_KEYS} or None,
                "residual": None,
                "provenance": {
                    "trace_token": trace.get("token"),
                    "trace_size": trace.get("size"),
                    "trace_root_b32": trace.get("root_b32"),
                    "row_index": idx,
                    "entry_b32": r.get("entry_b32"),
                    "canonical": r.get("canonical"),
                    "commit_content_blake3_b32": (row.get("commit") or {}).get("content_blake3_b32"),
                    "log_token": (row.get("commit") or {}).get("log_token"),
                    "reveal": row.get("reveal"),
                    "result": row.get("result"),
                },
            }
        )
    for row in out:
        row["residual"] = _residual_of(row)
    return out


def rows_from_episode(
    view: Mapping[str, Any],
    opened: Optional[Mapping[str, Any]] = None,
    decks: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Dataset rows from a closed replay episode: one per signed reward
    record. A void task signs no record and gives no row."""
    tasks = {t.get("cid"): t for t in (opened or view).get("tasks", []) or []}
    env = view.get("transcript") or {}
    out = []
    for rec in view.get("answers") or []:
        if not isinstance(rec, Mapping) or not isinstance(rec.get("body"), str):
            continue
        b = json.loads(rec["body"])
        t = tasks.get(b.get("task")) or {}
        task_json = t.get("task")
        deck = (decks or {}).get(b.get("deck")) or (decks or {}).get(view.get("deck"))
        window_unix = list((task_json or {}).get("window") or [None, None])
        scored = b.get("scored") or {}
        outcome = b.get("outcome") or {}
        reference = b.get("reference") or {}
        inputs = reference.get("inputs") or []
        out.append(
            {
                "v": ROW_SCHEMA,
                "source": "replay",
                "key": None,
                "deck": b.get("deck"),
                "deck_name": view.get("deck"),
                "task": b.get("task"),
                "task_token": f"{TASK_TOKEN_PREFIX}{b.get('task')}",
                "task_json": task_json,
                "task_cbor_hex": b.get("task_cbor_hex"),
                "cell": t.get("cell") or (task_json or {}).get("cell"),
                "band": t.get("band") or (task_json or {}).get("band"),
                "place": t.get("place") or _place(deck, t.get("cell")),
                "lock": _iso(b.get("lock")),
                "lock_unix": b.get("lock"),
                "window": [_iso(window_unix[0]), _iso(window_unix[1])] if window_unix[0] is not None else None,
                "window_unix": window_unix if window_unix[0] is not None else None,
                "as_of": _iso(b.get("as_of")),
                "track": view.get("track"),
                "transcript": b.get("episode"),
                "transcript_token": env.get("token"),
                "forecast": b.get("forecast"),
                "outcome": outcome.get("value"),
                "outcome_valid": _iso(outcome.get("valid")),
                "outcome_token": outcome.get("fact"),
                "reference": reference.get("forecast"),
                "reference_rule": reference.get("rule"),
                "reference_readings": len(inputs),
                "reference_inputs": [x.get("fact") for x in inputs],
                "score": scored.get("score"),
                "reference_score": scored.get("reference_score"),
                "reward": b.get("reward"),
                "status": scored.get("status"),
                "why": scored.get("why"),
                "reward_token": None,
                "reward_record": {
                    "schema": REPLAY_SCHEMA,
                    "cid": rec.get("cid"),
                    "pubkey_b32": rec.get("pubkey_b32"),
                    "sig_b32": rec.get("sig_b32"),
                    "body": rec["body"],
                },
                "fixed_in_time": None,
                "anchored_at": None,
                "measurement": _measurement(deck),
                "line_extra": None,
                "residual": None,
                "provenance": {
                    "transcript_token": env.get("token"),
                    "transcript_cid": env.get("cid"),
                    "record_cid": rec.get("cid"),
                    "checked_here": rec.get("checked_here"),
                },
            }
        )
    for row in out:
        row["residual"] = _residual_of(row)
    return out


def _residual_of(row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The row's residual and PIT by rule emem.rlvr.pit.v1 (`residual`),
    computed here from its task, forecast and outcome; None when one is
    missing or the forecast has none (an abstention, a malformed one)."""
    if row.get("task_json") is None or row.get("forecast") is None or row.get("outcome") is None:
        return None
    try:
        from .residual import residual
        from .score import Forecast
        from .task import Task

        r = residual(Task.from_value(row["task_json"]), Forecast.from_value(row["forecast"]), float(row["outcome"]))
    except (ValueError, TypeError, KeyError):
        return None
    return r.to_value() if r is not None else None


def rows_from_private(results: Iterable[Mapping[str, Any]], with_proof: bool = False) -> List[Dict[str, Any]]:
    """Dataset rows from the private answers of `GET /v1/rlvr/result`, one per
    settled forecast. A void, late or unrevealed forecast has no signed record,
    so its row says only that. The proof of time holds the salts that tie the
    public log entry to your forecast for good, so it is left out unless you
    ask with `with_proof`."""
    out = []
    for r in results:
        status = str(r.get("status"))
        if status.startswith(PRIVATE_WAITS):
            continue
        rw = r.get("reward") or {}
        claim = rw.get("body") or {}
        b = claim.get("value") or {}
        scored, outcome, reference = b.get("scored") or {}, b.get("outcome") or {}, b.get("reference") or {}
        task = b.get("task_body")
        window = (task or {}).get("window")
        proof = r.get("proof") or {}
        signed = rw.get("signed") or {}
        out.append(
            {
                "v": ROW_SCHEMA,
                "source": "private",
                "key": r.get("key"),
                "deck": r.get("deck"),
                "deck_name": r.get("deck_name"),
                "task": r.get("task"),
                "task_token": f"{TASK_TOKEN_PREFIX}{r.get('task')}",
                "task_json": task,
                "cell": claim.get("cell"),
                "band": claim.get("band"),
                "lock": r.get("lock"),
                "lock_unix": _unix(r.get("lock")),
                "window": [_iso(t) for t in window] if window else None,
                "window_unix": window,
                "track": b.get("track") or r.get("track"),
                "forecast": b.get("forecast") if b else r.get("forecast"),
                "outcome": outcome.get("value"),
                "outcome_valid": _iso(outcome.get("valid")),
                "outcome_token": outcome.get("token"),
                "outcome_received": _iso(outcome.get("received")),
                "outcome_read_after": r.get("outcome_read_after"),
                "outcome_observed_by_emem": b.get("outcome_observed_by_emem"),
                "outcome_says": b.get("outcome_says"),
                "reference": reference.get("forecast"),
                "reference_rule": reference.get("rule"),
                "reference_readings": reference.get("readings"),
                "score": scored.get("score"),
                "reference_score": scored.get("reference_score"),
                "reward": b.get("reward") if b else (r.get("result") or {}).get("reward"),
                "status": status,
                "why": r.get("why") or scored.get("why"),
                "reward_token": rw.get("token"),
                "reward_record": {
                    "schema": PRIVATE_SCHEMA,
                    "cid": signed.get("cid"),
                    "pubkey_b32": signed.get("pubkey_b32"),
                    "sig_b32": signed.get("sig_b32"),
                    "body": claim,
                    "body_cbor_hex": rw.get("body_cbor_hex"),
                } if rw else None,
                "fixed_in_time": proof.get("fixed_in_time"),
                "anchored_at": _iso(b.get("anchored_at")),
                "proof": dict(proof) if with_proof else None,
                "residual": None,
                "provenance": {"leaf_index": proof.get("leaf_index"), "held_by": r.get("held_by")},
            }
        )
    for row in out:
        row["residual"] = _residual_of(row)
    return out


def export_private(
    deck: str,
    *,
    org: Optional[str] = None,
    http: Optional[Http] = None,
    path: Optional[str] = None,
    with_proof: bool = False,
    have: Iterable[str] = (),
) -> List[Dict[str, Any]]:
    """Every settled forecast of a private deck that your key can read (scope
    `rlvr.private`), as dataset rows; `path` writes them (JSONL). `deck` is
    its name or cid, `org` an organisation's id or "me". One request a day of
    the deck and one a forecast; tasks in `have` are not read again. The rows
    hold your forecasts and outcomes in clear: keep the file as you keep the
    data."""
    http = http or Http()
    q = {"visibility": "private", "org": org}
    get = lambda p, **k: http.request("GET", p, params={**q, **k}, auth=True).json()  # noqa: E731
    known = set(have)
    decks = [d for d in get("/v1/rlvr/decks").get("decks", []) if deck in (d.get("name"), d.get("cid"))]
    if not decks:
        raise ValueError(f"this key reads no private deck {deck!r}")
    results = []
    days = [str(x) for d in decks for x in d.get("rounds", [])]
    for day in dict.fromkeys(days):
        got = get("/v1/rlvr/tasks", deck=deck, day=day)
        owner = (got.get("held_by") or {}).get("id")
        for t in got.get("tasks", []):
            if t["cid"] in known:
                continue
            for c in t.get("commits") or []:
                if str(c.get("status")).startswith(PRIVATE_WAITS):
                    continue
                results.append(http.request(
                    "GET", f"/v1/rlvr/result/{t['cid']}/{c['pk8']}", params={"visibility": "private", "org": owner or org}, auth=True
                ).json())
    rows = rows_from_private(results, with_proof)
    if path:
        write_jsonl(rows, path)
    return rows


def export_trace(
    key: str,
    *,
    http: Optional[Http] = None,
    size: Optional[int] = None,
    with_results: bool = False,
    path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Read a key's training lines and its trace at the same size, join them
    into dataset rows, and write them to `path` (JSONL) when given.
    `with_results` also reads each row's result route (one GET a row) for
    the reference's input tokens and the task's bytes."""
    http = http or Http()
    lines = read_training_lines(key, size, http=http)
    trace = read_trace(key, lines.size if lines.size is not None else size, http=http)
    try:
        decks = read_decks(http=http)
    except RlvrHTTPError:
        decks = {}
    results = None
    if with_results:
        results = {}
        for r in trace.get("rows", []):
            row = r.get("row") or {}
            if row.get("result"):
                results[row["task"]] = http.get_json(row["result"])
    rows = rows_from_trace(trace, lines, decks, results)
    if path:
        write_jsonl(rows, path)
    return rows


def export_episode(
    episode: str,
    *,
    http: Optional[Http] = None,
    path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Rows from an episode the caller opened, read by its id."""
    http = http or Http()
    view = read_episode(episode, http=http)
    try:
        decks = read_decks(http=http)
    except RlvrHTTPError:
        decks = {}
    rows = rows_from_episode(view, None, decks)
    if path:
        write_jsonl(rows, path)
    return rows


# ---------------------------------------------------------------- files --


def write_jsonl(rows: Iterable[Mapping[str, Any]], path: str, append: bool = False) -> int:
    """Write rows as JSON lines; the number written."""
    n = 0
    with open(path, "a" if append else "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, separators=(",", ":"), ensure_ascii=False))
            fh.write("\n")
            n += 1
    return n


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write_parquet(rows: Sequence[Mapping[str, Any]], path: str) -> int:
    """Write rows as Parquet (needs pyarrow). Nested fields (forecast,
    window, provenance, ...) are stored as their JSON text, so a reader gets
    the same values back with json.loads."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as e:  # pragma: no cover - exercised without pyarrow
        raise ImportError("write_parquet needs pyarrow: pip install pyarrow; write_jsonl needs nothing") from e
    keys: List[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    nested = {k for k in keys if any(isinstance(r.get(k), (dict, list)) for r in rows)}
    floats = {k for k in keys if k not in nested and any(isinstance(r.get(k), float) for r in rows)}
    cols: Dict[str, List[Any]] = {}
    for k in keys:
        vals = []
        for r in rows:
            v = r.get(k)
            if k in nested and v is not None:
                v = json.dumps(v, separators=(",", ":"), ensure_ascii=False)
            elif k in floats and isinstance(v, int) and not isinstance(v, bool):
                v = float(v)
            vals.append(v)
        cols[k] = vals
    pq.write_table(pa.table(cols), path)
    return len(rows)


def split_by_time(
    rows: Iterable[Mapping[str, Any]],
    train_until: Any,
    valid_until: Any = None,
    *,
    on: str = "lock_unix",
) -> Tuple[List[Mapping[str, Any]], List[Mapping[str, Any]], List[Mapping[str, Any]]]:
    """Train, validation and test rows by time: `on` (default the lock)
    before `train_until`, before `valid_until`, and the rest. Dates are
    YYYY-MM-DD or Unix seconds, UTC."""
    a, b = _unix(train_until), _unix(valid_until) if valid_until is not None else None
    train, valid, test = [], [], []
    for r in rows:
        t = r.get(on)
        if t is None:
            continue
        if a is not None and t < a:
            train.append(r)
        elif b is not None and t < b:
            valid.append(r)
        else:
            test.append(r)
    return train, valid, test


# ----------------------------------------------------------------- verify --


@dataclass
class Check:
    name: str
    holds: Optional[bool]
    """True: the check passed; False: it failed; None: it could not run."""
    detail: str


@dataclass
class RowVerdict:
    index: int
    task: Optional[str]
    source: Optional[str]
    checks: List[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """No check failed and at least one ran."""
        return all(c.holds is not False for c in self.checks) and any(c.holds for c in self.checks)

    def failed(self) -> List[Check]:
        return [c for c in self.checks if c.holds is False]

    def check(self, name: str) -> Optional[Check]:
        return next((c for c in self.checks if c.name == name), None)


def _close(a: Any, b: Any) -> bool:
    """Numbers equal within 1e-9 relative, lists and dicts by member,
    everything else exactly: the server's own rule for a re-derivation."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) or math.isnan(b):
            return False
        return abs(a - b) <= REL * max(abs(a), abs(b), 1.0)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return set(a) == set(b) and all(_close(a[k], b[k]) for k in a)
    return a == b


def _mth(entries: Sequence[bytes]) -> bytes:
    """RFC 6962 tree hash with BLAKE3, as emem_attest::translog::merkle_tree_hash."""
    from ._common import blake3
    from ._translog import leaf_hash, node_hash

    n = len(entries)
    if n == 0:
        raise ValueError("no rows to fold")
    if n == 1:
        return leaf_hash(entries[0])
    k = 1
    while k * 2 < n:
        k *= 2
    return node_hash(_mth(entries[:k]), _mth(entries[k:]))


def _preimage_v1(domain: bytes, segments: Sequence[Tuple[int, bytes]]) -> bytes:
    from ._common import blake3

    parts = [b"emem.preimage.v1\x00", struct.pack("<I", len(domain)), domain]
    for tag, data in segments:
        parts += [bytes([tag]), struct.pack("<I", len(data)), data]
    return blake3(*parts)


def _ed25519(pubkey: bytes, sig: bytes, msg: bytes) -> Optional[bool]:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return None
    try:
        Ed25519PublicKey.from_public_bytes(pubkey).verify(sig, msg)
        return True
    except (InvalidSignature, ValueError):
        return False


def _fact_reading(cid: str, raw: bytes, cell: Optional[str], band: Optional[str]) -> Tuple[int, Optional[float]]:
    """The valid time and value of a fact's canonical CBOR, after checking
    the bytes hash to `cid` and the fact is the task's band at its cell. A
    satellite fact is valid when the pass was acquired, not at its slot."""
    from . import _cbor, _sat
    from ._common import blake3

    if _b32(blake3(raw)) != cid:
        raise ValueError(f"the bytes given for {cid} do not hash to it")
    f = _cbor.decode(raw)
    if not isinstance(f, dict):
        raise ValueError(f"{cid} is not a fact")
    if f.get("cell") != cell or f.get("band") != band:
        raise ValueError(f"{cid} is {f.get('band')} at {f.get('cell')}, not {band} at {cell}")
    tslot = f.get("tslot")
    if not isinstance(tslot, int):
        raise ValueError(f"{cid} has no tslot")
    if f.get("kind") == "absence":
        return tslot * HOUR_S, None
    if f.get("kind") != "primary":
        raise ValueError(f"{cid} is a {f.get('kind')!r} fact, not a reading")
    valid = tslot * HOUR_S
    if band in _sat.BANDS:
        at = _sat.captured(f)
        if at is None:
            raise ValueError(f"{cid} states no acquisition time")
        valid = at
    v = f.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return valid, None
    return valid, float(v)


def _cid_of(token: Optional[str]) -> Optional[str]:
    return token.rsplit(":", 1)[-1] if token else None


def verify(
    rows: Sequence[Mapping[str, Any]],
    *,
    pubkey_b32: Optional[str] = None,
    facts: Optional[Mapping[str, bytes]] = None,
) -> List[RowVerdict]:
    """Check dataset rows offline, with no call to any server.

    For every row:
    - `task`: the task rebuilds to its cid (and, with its bytes, to them);
    - `reward`: the recipe (`score.reward`) gives the row's score, reference
      score and reward from its task, forecast, reference forecast and
      outcome, within 1e-9 relative;
    - with `facts` (cid -> canonical CBOR, see `fetch_facts`): `outcome`
      (the outcome fact hashes to its cid and holds the row's value) and,
      where the row lists the reference's inputs, `reference` (the
      reference rebuilt from those readings by `baseline.reference`).
    For a trace row: `row_bytes` (the row's fields are its canonical bytes,
    which hash to its entry), `trace_root` (when the rows hold the whole
    trace the token names, they fold to its root) and `seal` (the reveal
    opens the sealed note the log holds, and names the row's task and
    forecast).
    For a replay row: `record` (the record's body hashes to its cid and the
    responder's Ed25519 signature over it holds, under `pubkey_b32` when
    given, which you should pin) and `row_bytes` (the row's fields are the
    signed body's).
    For a private row: `record` (the node's signature over the reward record,
    as for a replay row), `row_bytes`, `reference` (made again from the past
    readings in the record), `time` (the commit was fixed before the lock and
    the outcome lies in the window, as the record states them) and, for a row
    with its proof, `seal` (the salts open the log entry to this forecast).

    A check that needs blake3 or cryptography and finds it missing, or
    whose inputs the row lacks, is reported with `holds` None."""
    out: List[RowVerdict] = []
    have_b3 = True
    try:
        from ._common import blake3

        blake3(b"")
    except ImportError:
        have_b3 = False

    groups: Dict[str, List[Tuple[int, Mapping[str, Any]]]] = {}
    for i, r in enumerate(rows):
        p = r.get("provenance") or {}
        if r.get("source") == "trace" and p.get("trace_token"):
            groups.setdefault(p["trace_token"], []).append((i, r))
    roots: Dict[str, Check] = {}
    for token, members in groups.items():
        p0 = members[0][1].get("provenance") or {}
        size = p0.get("trace_size")
        have = {int((r.get("provenance") or {}).get("row_index", -1)): r for _, r in members}
        if not have_b3:
            roots[token] = Check("trace_root", None, "blake3 is not installed: pip install 'ememdev[signing]'")
        elif size is None or sorted(have) != list(range(int(size))):
            roots[token] = Check(
                "trace_root", None, f"the rows hold {len(have)} of the {size} rows {token} covers, so its root is not folded"
            )
        else:
            from ._common import blake3

            entries = [blake3(str(have[k]["provenance"]["canonical"]).encode("utf-8")) for k in range(int(size))]
            root = _b32(_mth(entries))
            want = token.rsplit(":", 1)[-1]
            roots[token] = Check(
                "trace_root",
                root == want == p0.get("trace_root_b32"),
                f"{size} rows fold to {root}; the token names {want}",
            )

    for i, r in enumerate(rows):
        v = RowVerdict(i, r.get("task"), r.get("source"))
        _check_task(v, r, have_b3)
        if r.get("source") == "trace":
            _check_trace_row(v, r, have_b3)
            tok = (r.get("provenance") or {}).get("trace_token")
            if tok in roots:
                v.checks.append(roots[tok])
        elif r.get("source") == "replay":
            _check_replay_row(v, r, have_b3, pubkey_b32)
        elif r.get("source") == "private" and r.get("reward_record"):
            _check_private_row(v, r, have_b3, pubkey_b32)
        _check_reward(v, r)
        _check_residual(v, r)
        if facts is not None:
            _check_facts(v, r, facts, have_b3)
        out.append(v)
    return out


def _check_task(v: RowVerdict, r: Mapping[str, Any], have_b3: bool) -> None:
    if not have_b3:
        v.checks.append(Check("task", None, "blake3 is not installed"))
        return
    from ._common import blake3
    from .task import Task

    tj, hexed = r.get("task_json"), r.get("task_cbor_hex")
    if tj is None and hexed is None:
        v.checks.append(Check("task", None, "the row holds neither the task nor its bytes"))
        return
    try:
        if hexed is not None and _b32(blake3(bytes.fromhex(hexed))) != r.get("task"):
            v.checks.append(Check("task", False, "the task's bytes do not hash to the row's task cid"))
            return
        if tj is not None:
            t = Task.from_value(tj)
            if t.cid() != r.get("task"):
                v.checks.append(Check("task", False, f"the task rebuilds to {t.cid()}, not {r.get('task')}"))
                return
            if hexed is not None and t.canonical_cbor().hex() != hexed:
                v.checks.append(Check("task", False, "the task and its bytes differ"))
                return
        v.checks.append(Check("task", True, "the task rebuilds to its cid"))
    except (ValueError, TypeError, KeyError) as e:
        v.checks.append(Check("task", False, f"the task does not read: {e}"))


def _check_trace_row(v: RowVerdict, r: Mapping[str, Any], have_b3: bool) -> None:
    p = r.get("provenance") or {}
    canonical = p.get("canonical")
    if not isinstance(canonical, str):
        v.checks.append(Check("row_bytes", None, "the row keeps no canonical bytes"))
        return
    try:
        row = json.loads(canonical)
    except ValueError as e:
        v.checks.append(Check("row_bytes", False, f"the canonical bytes are not JSON: {e}"))
        return
    outcome = row.get("outcome") or {}
    reference = row.get("reference") or {}
    scored = row.get("scored") or {}
    pairs = [
        ("task", row.get("task")),
        ("key", row.get("key")),
        ("forecast", row.get("forecast")),
        ("outcome", outcome.get("value")),
        ("outcome_token", outcome.get("token")),
        ("reference", reference.get("forecast")),
        ("score", scored.get("score")),
        ("reference_score", scored.get("reference_score")),
        ("reward", row.get("reward")),
        ("reward_token", row.get("reward_token")),
        ("status", row.get("status")),
        ("lock", row.get("lock")),
        ("window", row.get("window")),
    ]
    bad = [k for k, want in pairs if r.get(k) != want and not _close(r.get(k), want)]
    if have_b3:
        from ._common import blake3

        if p.get("entry_b32") and _b32(blake3(canonical.encode("utf-8"))) != p["entry_b32"]:
            bad.append("entry_b32")
    v.checks.append(
        Check(
            "row_bytes",
            not bad,
            "the row's fields are its canonical bytes" if not bad else f"differs from the canonical row in {bad}",
        )
    )
    reveal = row.get("reveal") or p.get("reveal")
    note_hash = (row.get("commit") or {}).get("content_blake3_b32") or p.get("commit_content_blake3_b32")
    if not reveal:
        v.checks.append(Check("seal", None, "no reveal: the row's task has not locked, or its seal did not open"))
        return
    if not have_b3:
        v.checks.append(Check("seal", None, "blake3 is not installed"))
        return
    from .commit import Commit, CommitError, Sealed

    try:
        c = Commit.parse(bytes.fromhex(reveal["commit_hex"]))
        salt = bytes.fromhex(reveal["salt_hex"])
        note = Sealed.new(c, salt)
    except (CommitError, ValueError, KeyError) as e:
        v.checks.append(Check("seal", False, f"the reveal does not read: {e}"))
        return
    why = []
    if _b32(note.content_hash()) != note_hash:
        why.append("the sealed note made from the reveal does not hash to the logged note")
    if c.task != r.get("task"):
        why.append("the revealed commit names another task")
    if not _close(c.forecast.to_value(), r.get("forecast")):
        why.append("the revealed forecast is not the row's")
    v.checks.append(
        Check("seal", not why, "; ".join(why) or "the reveal opens the logged sealed note and names this task and forecast")
    )


def _check_replay_row(v: RowVerdict, r: Mapping[str, Any], have_b3: bool, pinned: Optional[str]) -> None:
    rec = r.get("reward_record") or {}
    body = rec.get("body")
    if not isinstance(body, str):
        v.checks.append(Check("record", None, "the row keeps no signed record"))
        return
    if not have_b3:
        v.checks.append(Check("record", None, "blake3 is not installed"))
    else:
        from ._common import blake3

        raw = body.encode("utf-8")
        key = (pinned or rec.get("pubkey_b32") or "").strip().lower()
        if _b32(blake3(raw)) != rec.get("cid"):
            v.checks.append(Check("record", False, "the record's body does not hash to its cid"))
        elif pinned and key != str(rec.get("pubkey_b32", "")).lower():
            v.checks.append(Check("record", False, f"the record names key {rec.get('pubkey_b32')}, not the pinned {key}"))
        else:
            try:
                digest = _preimage_v1(REPLAY_SCHEMA.encode(), ((1, blake3(raw)), (2, _b32d(key))))
                ok = _ed25519(_b32d(key), _b32d(str(rec.get("sig_b32", ""))), digest)
            except (ValueError, TypeError):
                ok = False
            unpinned = "" if pinned else " (the key the record names, not a pinned one: pass pubkey_b32)"
            if ok is None:
                v.checks.append(Check("record", None, "cryptography is not installed: pip install 'ememdev[signing]'"))
            else:
                v.checks.append(
                    Check(
                        "record",
                        ok,
                        ("the responder's signature over the record holds" + unpinned)
                        if ok
                        else "the signature does not hold",
                    )
                )
    try:
        b = json.loads(body)
    except ValueError as e:
        v.checks.append(Check("row_bytes", False, f"the record's body is not JSON: {e}"))
        return
    outcome = b.get("outcome") or {}
    reference = b.get("reference") or {}
    scored = b.get("scored") or {}
    pairs = [
        ("task", b.get("task")),
        ("forecast", b.get("forecast")),
        ("outcome", outcome.get("value")),
        ("outcome_token", outcome.get("fact")),
        ("reference", reference.get("forecast")),
        ("reference_inputs", [x.get("fact") for x in reference.get("inputs") or []]),
        ("score", scored.get("score")),
        ("reference_score", scored.get("reference_score")),
        ("reward", b.get("reward")),
        ("lock_unix", b.get("lock")),
        ("transcript", b.get("episode")),
        ("task_cbor_hex", b.get("task_cbor_hex")),
    ]
    bad = [k for k, want in pairs if r.get(k) != want and not _close(r.get(k), want)]
    v.checks.append(
        Check("row_bytes", not bad, "the row's fields are the signed body's" if not bad else f"differs from the signed body in {bad}")
    )


def _check_private_row(v: RowVerdict, r: Mapping[str, Any], have_b3: bool, pinned: Optional[str]) -> None:
    from . import _cbor
    from .baseline import reference as make_reference
    from .score import Forecast
    from .task import Reading

    rec = r["reward_record"]
    claim = rec.get("body") or {}
    b = claim.get("value") or {}
    if not have_b3:
        v.checks.append(Check("record", None, "blake3 is not installed"))
    else:
        from ._common import blake3

        try:
            raw = bytes.fromhex(rec["body_cbor_hex"])
            key = (pinned or rec["pubkey_b32"]).strip().lower()
            why = None
            if _b32(blake3(raw)) != rec.get("cid") or not str(r.get("reward_token")).endswith(":" + str(rec.get("cid"))):
                why = "the record's bytes do not hash to its cid"
            elif not _close(_cbor.decode(raw), claim):
                why = "the record's bytes are not the record shown"
            elif key != str(rec["pubkey_b32"]).lower():
                why = f"the record names key {rec['pubkey_b32']}, not the pinned {key}"
            ok = False if why else _ed25519(_b32d(key), _b32d(rec["sig_b32"]), blake3(b"emem.memory_write|derive|/v1/derive|", blake3(raw)))
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            ok, why = False, f"the record does not read: {e}"
        said = "the node's signature over the record holds" + ("" if pinned else " (the key the record names, not a pinned one: pass pubkey_b32)")
        if ok is None:
            said = "cryptography is not installed: pip install 'ememdev[signing]'"
        v.checks.append(Check("record", ok, why or (said if ok is not False else "the signature does not hold")))
    outcome, reference, scored = b.get("outcome") or {}, b.get("reference") or {}, b.get("scored") or {}
    pairs = {
        "task": b.get("task"), "task_json": b.get("task_body"), "deck": b.get("deck"), "key": b.get("key"), "cell": claim.get("cell"),
        "band": claim.get("band"), "forecast": b.get("forecast"), "outcome": outcome.get("value"), "outcome_token": outcome.get("token"),
        "outcome_observed_by_emem": b.get("outcome_observed_by_emem"), "reference": reference.get("forecast"),
        "score": scored.get("score"), "reference_score": scored.get("reference_score"), "reward": b.get("reward"),
        "lock_unix": b.get("lock"), "status": scored.get("status"),
    }
    bad = [k for k, want in pairs.items() if not _close(r.get(k), want)]
    v.checks.append(Check("row_bytes", not bad, "the row's fields are the signed body's" if not bad else f"differs from the signed body in {bad}"))
    try:
        task = _task_of(r)
        made = make_reference(task, [Reading(int(t), float(y)) for t, y in reference["readings"]])
        same = made is not None and _close(made.to_value(), Forecast.from_value(reference["forecast"]).to_value())
        v.checks.append(Check("reference", same, "made again from the record's past readings" if same else "the past readings make another reference"))
        at, valid = b["anchored_at"], outcome["valid"]
        late = [w for w, wrong in (("the commit was not fixed before the lock", at >= task.lock),
                                   ("the outcome is outside the window", not task.window[0] <= valid <= task.window[1])) if wrong]
        v.checks.append(Check("time", not late, "; ".join(late) or "as the record states: fixed before the lock, the outcome in the window"))
    except (KeyError, ValueError, TypeError, ImportError) as e:
        v.checks.append(Check("reference", False, f"the record does not read: {e}"))
    if r.get("proof") and have_b3:
        v.checks.append(_opens(r))


def _opens(r: Mapping[str, Any]) -> Check:
    """Whether the proof's salts open the log entry to the row's forecast."""
    from . import _cbor
    from ._common import blake3
    from .commit import Commit
    from .result_file import entry_holds

    p = r["proof"]
    try:
        c, rec = p["record"], p["reveal"]
        raw = bytes.fromhex(rec["commit_hex"])
        seal = _b32(blake3(b"emem.rlvr.seal.v1\n", raw, bytes.fromhex(rec["salt_hex"])))
        body = _cbor.encode({k: c[k] for k in ("v", "deck", "task", "key", "seal")})
        commitment = blake3(b"emem.rlvr.private.v1\n", bytes.fromhex(p["salt_hex"]), body)
        entry = _cbor.decode(bytes.fromhex(p["entry_cbor_hex"]))
        said = Commit.parse(raw)
        why = [
            w for w, wrong in (
                ("the seal does not open to the forecast", seal != c["seal"]),
                ("the salts do not open the commitment", commitment.hex() != p["commitment_hex"]),
                ("the log entry does not hold the commitment",
                 not entry_holds(p, entry, commitment) or _b32(blake3(bytes.fromhex(p["entry_cbor_hex"]))) != p["entry_hash_b32"]),
                ("the sealed forecast is not the row's",
                 said.task != r.get("task") or c["task"] != r.get("task") or not _close(said.forecast.to_value(), r.get("forecast"))),
            ) if wrong
        ]
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        why = [f"the proof does not read: {e}"]
    return Check("seal", not why, "; ".join(why) or "the salts open the log entry to this task and forecast")


def _task_of(r: Mapping[str, Any]) -> Any:
    from .task import Task

    if r.get("task_json") is not None:
        return Task.from_value(r["task_json"])
    return None


def _check_residual(v: RowVerdict, r: Mapping[str, Any]) -> None:
    """When the server served a residual on the training line (release
    7.1), it must be the rule's value for the row's forecast and outcome."""
    served = r.get("line_extra") or {}
    if served.get("residual") is None and served.get("pit") is None:
        return
    mine = _residual_of(r)
    if mine is None:
        v.checks.append(Check("residual", None, "the row lacks the task, forecast or outcome to compute it"))
        return
    keys = [k for k in ("residual", "median", "pit", "pit_range") if k in served]
    bad = [k for k in keys if not _close(served[k], mine[k])]
    rule = served.get("pit_rule") or "emem.rlvr.pit.v1"
    detail = f"the served {', '.join(keys)} are the rule's ({rule})"
    if bad:
        detail = f"the rule gives {[mine[k] for k in bad]} for {bad}, the server served {[served[k] for k in bad]}"
    v.checks.append(Check("residual", not bad, detail))


def _check_reward(v: RowVerdict, r: Mapping[str, Any]) -> None:
    from .score import Forecast, reward

    status = r.get("status")
    if status in ("void", "late", "unopened", "pending"):
        v.checks.append(Check("reward", None, f"a {status} row has no reward to recompute"))
        return
    try:
        task = _task_of(r)
    except (ValueError, TypeError, KeyError, ImportError) as e:
        v.checks.append(Check("reward", None, f"the task does not read: {e}"))
        return
    if task is None:
        v.checks.append(Check("reward", None, "the row holds no task (read it with the deck, or with_results)"))
        return
    if r.get("reference") is None or r.get("forecast") is None:
        v.checks.append(Check("reward", None, "the row holds no forecast or no reference forecast"))
        return
    try:
        s = reward(task, Forecast.from_value(r["forecast"]), Forecast.from_value(r["reference"]), r.get("outcome"))
    except (ValueError, TypeError) as e:
        v.checks.append(Check("reward", False, f"the forecast does not read: {e}"))
        return
    got = {"status": s.status, "score": s.score, "reference_score": s.reference_score, "reward": s.reward}
    want = {"status": status, "score": r.get("score"), "reference_score": r.get("reference_score"), "reward": r.get("reward")}
    bad = [k for k in got if not _close(got[k], want[k])]
    v.checks.append(
        Check(
            "reward",
            not bad,
            f"recomputed by the recipe: reward {s.reward}" if not bad else f"the recipe gives {got}, the row says {want}",
        )
    )


def _check_facts(v: RowVerdict, r: Mapping[str, Any], facts: Mapping[str, bytes], have_b3: bool) -> None:
    from .baseline import reference as make_reference
    from .task import Reading

    if not have_b3:
        v.checks.append(Check("outcome", None, "blake3 is not installed"))
        return
    cell, band = r.get("cell"), r.get("band")
    oc = _cid_of(r.get("outcome_token"))
    if oc is None or oc not in facts:
        v.checks.append(Check("outcome", None, "the outcome fact's bytes were not given"))
    else:
        try:
            valid, value = _fact_reading(oc, facts[oc], cell, band)
            why = []
            if value is None or not _close(value, r.get("outcome")):
                why.append(f"the fact holds {value}, the row {r.get('outcome')}")
            if r.get("outcome_valid") and _unix(r["outcome_valid"]) != valid:
                why.append(f"the fact is valid at {_iso(valid)}, the row says {r['outcome_valid']}")
            v.checks.append(Check("outcome", not why, "; ".join(why) or "the outcome fact hashes to its cid and holds the row's value"))
        except ValueError as e:
            v.checks.append(Check("outcome", False, str(e)))
    inputs = r.get("reference_inputs")
    if not inputs:
        v.checks.append(Check("reference", None, "the row does not list the reference's inputs (a trace row: export with_results)"))
        return
    missing = [c for c in map(_cid_of, inputs) if c not in facts]
    if missing:
        v.checks.append(Check("reference", None, f"{len(missing)} of {len(inputs)} input facts were not given"))
        return
    try:
        task = _task_of(r)
        if task is None:
            v.checks.append(Check("reference", None, "the row holds no task"))
            return
        readings = []
        for c in map(_cid_of, inputs):
            valid, value = _fact_reading(c, facts[c], cell, band)  # type: ignore[arg-type]
            if valid >= task.lock:
                v.checks.append(Check("reference", False, f"{c} is valid at or after the lock"))
                return
            if value is not None:
                readings.append(Reading(valid, value))
        ref = make_reference(task, readings)
        if ref is None:
            v.checks.append(Check("reference", False, "the cited readings make no reference"))
            return
        ok = _close(ref.to_value(), r.get("reference"))
        v.checks.append(
            Check(
                "reference",
                ok,
                f"rebuilt from {len(inputs)} signed readings" if ok else f"the readings give {ref.to_value()}, the row {r.get('reference')}",
            )
        )
    except (ValueError, TypeError) as e:
        v.checks.append(Check("reference", False, str(e)))
