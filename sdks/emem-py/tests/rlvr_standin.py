"""A stand-in for emem's RLVR routes, for tests with no network.

It serves the shapes `crates/emem-api-rest/src/rlvr_episode.rs`,
`rlvr.rs` and `rlvr_board.rs` serve (r70), on 127.0.0.1, with a fixed
clock, a small deck and a synthetic temperature field. Its numbers come
from the SDK's own ports of the recipe (`Deck`, `baseline.reference`,
`score.reward`), its reward records are signed with a test Ed25519 key, and
its trace root is folded bottom-up (a lone node promoted), independently of
the top-down fold in `ememdev.rlvr.export`. It needs blake3 and
cryptography (the `signing` extra).
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import struct
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

import blake3 as _b3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ememdev.rlvr import _cbor, _json
from ememdev.rlvr._common import b32
from ememdev.rlvr._translog import leaf_hash, node_hash
from ememdev.rlvr.baseline import reference, shift_years
from ememdev.rlvr.commit import Commit, Sealed
from ememdev.rlvr.deck import Deck
from ememdev.rlvr.score import Forecast, reward
from ememdev.rlvr.task import Form, Reading, Reference

NOW = 1_796_083_200  # 2026-12-01T00:00:00Z
LATENCY_S = 6 * 86_400
READER = "open_meteo_era5_archive@1"
BAND = "era5.t2m"
API_KEY = "emk" + "_test_standin"  # a fixture, built from parts
PLACES = [
    {"id": "P1", "name": "Pune", "lat": 18.52, "lng": 73.86, "group": "tropical", "cell": "test.cell.pune", "base": 27.0},
    {"id": "P2", "name": "Delhi", "lat": 28.61, "lng": 77.21, "group": "subtropical", "cell": "test.cell.delhi", "base": 25.0},
    {"id": "P3", "name": "Munich", "lat": 48.14, "lng": 11.58, "group": "temperate", "cell": "test.cell.munich", "base": 9.0},
    {"id": "P4", "name": "Mount Fuji", "lat": 35.36, "lng": 138.73, "group": "cold", "cell": "test.cell.fuji", "base": -2.0},
]
DECK = Deck(
    v=1,
    family="era5.t2m.nearest_hour.72h",
    band=BAND,
    reader=READER,
    cells=tuple(p["cell"] for p in PLACES),
    per_day=2,
    target_hour=12,
    half_window_s=1_800,
    lead_hours=72,
    form=Form.quantiles([0.1, 0.5, 0.9]),
    reference=Reference.climatology(years=3, half_width_days=2),
    scale=1.18,
    seed=7,
)
DECK_NAME = "test-t2m"
SECRET = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
PUBKEY = SECRET.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
PUBKEY_B32 = b32(PUBKEY)
LIVE_KEY = "nthqi7kyabcdefghijklmnopqrstuvwxyz234567abcdefghijkl"


def iso(t: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def day_unix(s: str) -> int:
    return calendar.timegm(time.strptime(s, "%Y-%m-%d"))


def blake3(*parts: bytes) -> bytes:
    h = _b3.blake3()
    for p in parts:
        h.update(p)
    return h.digest()


def preimage_v1(domain: bytes, segments) -> bytes:
    h = _b3.blake3()
    h.update(b"emem.preimage.v1\x00")
    h.update(struct.pack("<I", len(domain)) + domain)
    for tag, data in segments:
        h.update(bytes([tag]) + struct.pack("<I", len(data)) + data)
    return h.digest()


def value_at(cell: str, t: int) -> float:
    base = next(p["base"] for p in PLACES if p["cell"] == cell)
    doy = (t // 86_400) % 365
    noise = int.from_bytes(hashlib.sha256(f"{cell}|{t}".encode()).digest()[:4], "big") / 2**32 - 0.5
    return round(base + 8.0 * math.sin(2 * math.pi * (doy - 110) / 365) + 3.0 * noise, 1)


def fact_bytes(cell: str, slot: int, value: Optional[float]) -> bytes:
    if value is None:
        f = {"kind": "absence", "cell": cell, "band": BAND, "tslot": slot // 3_600, "derivation": {"fn_key": READER}}
    else:
        f = {"kind": "primary", "cell": cell, "band": BAND, "tslot": slot // 3_600, "value": value, "unit": "degC",
             "derivation": {"fn_key": READER}}
    return _cbor.encode(f)


def fold_root(entries: List[bytes]) -> bytes:
    """Bottom-up: pair neighbours, promote a lone node unchanged."""
    level = [leaf_hash(e) for e in entries]
    while len(level) > 1:
        nxt = [node_hash(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0]


def handle_of(eid: str) -> str:
    return b32(blake3(b"emem.rlvr.episode.handle.v1", eid.encode()))


class World:
    """The stand-in's state: facts it holds, episodes, and one live key's
    resolved commits."""

    def __init__(self, *, void_cells=(), day_cap: Optional[int] = None, busy_first: int = 0,
                 measurement: bool = True, line_extra: bool = True, not_scored_first: int = 0,
                 refuse_after: Optional[Tuple[int, str]] = None) -> None:
        self.not_scored_first = not_scored_first
        # (n, code): an episode takes n answers and refuses the next ones with code.
        self.refuse_after = refuse_after
        self.facts: Dict[str, bytes] = {}
        self.episodes: Dict[str, Dict[str, Any]] = {}
        self.void_cells = set(void_cells)
        self.day_cap = day_cap
        self.busy_first = busy_first
        self.opened = 0
        self.measurement = measurement
        self.line_extra = line_extra
        self.requests: List[Tuple[str, str, Optional[str]]] = []
        self.lock = threading.Lock()
        self.live_rows = self._live_rows()

    # -- readings --------------------------------------------------------------

    def reading(self, cell: str, slot: int) -> Tuple[str, Optional[float]]:
        v = value_at(cell, slot)
        raw = fact_bytes(cell, slot, v)
        cid = b32(blake3(raw))
        self.facts[cid] = raw
        return cid, v

    def outcome(self, task) -> Tuple[Optional[str], Optional[float], int]:
        target = task.centre()
        if task.cell in self.void_cells:
            return None, None, target
        cid, v = self.reading(task.cell, target)
        return cid, v, target

    def history(self, task) -> List[Tuple[int, str, float]]:
        out = []
        for k in range(1, task.reference.years + 1):
            c = shift_years(task.centre(), -k)
            for d in range(-task.reference.half_width_days, task.reference.half_width_days + 1):
                slot = c + d * 86_400
                cid, v = self.reading(task.cell, slot)
                out.append((slot, cid, v))
        return out

    def score(self, task, forecast: Forecast):
        ocid, y, valid = self.outcome(task)
        hist = self.history(task)
        ref = reference(task, [Reading(s, v) for s, _, v in hist if v is not None])
        return ocid, y, valid, hist, ref, reward(task, forecast, ref, y)

    # -- decks and tasks -------------------------------------------------------

    def deck_json(self) -> Dict[str, Any]:
        d = {
            "name": DECK_NAME,
            "title": "test",
            "cid": DECK.cid(),
            "deck": DECK.to_value(),
            "places": [{k: p[k] for k in ("id", "name", "lat", "lng", "group")} for p in PLACES],
            "source_latency_s": LATENCY_S,
            "max_ahead_days": 14,
        }
        if self.measurement:
            d["measurement"] = {
                "schema": "emem.rlvr.measurement.v1",
                "quantity": "air temperature 2 m above the surface",
                "unit": "degC",
                "estimate_kind": "reanalysis",
                "statistic": "model_value",
                "provenance_class": "model_output",
                "source": {"release": "ERA5T (preliminary)"},
            }
        return d

    def place(self, cell: str) -> Dict[str, Any]:
        p = next(p for p in PLACES if p["cell"] == cell)
        return {k: p[k] for k in ("id", "name", "lat", "lng", "group")}

    def task_json(self, t) -> Dict[str, Any]:
        cid = t.cid()
        return {
            "cid": cid, "cell": t.cell, "place": self.place(t.cell), "band": t.band, "reader": t.reader,
            "target": iso(t.centre()), "window": [iso(t.window[0]), iso(t.window[1])], "lock": iso(t.lock),
            "lock_unix": t.lock, "open": NOW < t.lock, "outcome_read_after": iso(t.window[1] + LATENCY_S),
            "result": f"/v1/rlvr/result/{cid}/<pk8>", "task": json.loads(t.to_json()),
        }

    def first_day_after(self, at: int):
        for day in range(at // 86_400 - 1, at // 86_400 + 400):
            tasks = DECK.tasks_for_day(day)
            if all(t.lock > at for t in tasks):
                return day, tasks
        raise RuntimeError("no day")

    # -- live trace ------------------------------------------------------------

    def _live_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for i, day in enumerate(range(NOW // 86_400 - 30, NOW // 86_400 - 26)):
            t = DECK.tasks_for_day(day)[0]
            fc = Forecast.quantiles([value_at(t.cell, t.centre()) + d for d in (-2.0, 0.3, 2.5)])
            if i == 2:
                fc = Forecast.abstain()
            c = Commit.new(t.cid(), fc, "closed_book")
            salt = bytes([i + 1]) * 32
            note = Sealed.new(c, salt)
            ocid, y, valid, hist, ref, s = self.score(t, fc)
            row = {
                "v": "emem.rlvr.trace_row.v1", "key": LIVE_KEY, "task": t.cid(), "task_token": f"emem:task:{t.cid()}",
                "deck": DECK.cid(), "deck_name": DECK_NAME, "cell": t.cell, "band": t.band,
                "window": [iso(t.window[0]), iso(t.window[1])], "lock": iso(t.lock),
                "commit": {"path": f"/memories/by_attester/{LIVE_KEY[:8]}/rlvr/{DECK.cid()}/{t.cid()}.json",
                           "file_cid": b32(blake3(b"file", note.to_bytes())),
                           "content_blake3_b32": b32(note.content_hash()),
                           "entry_hash_b32": b32(blake3(b"entry", note.to_bytes())), "leaf_index": 100 + i,
                           "log_token": f"emem:log:{100 + i}:{b32(blake3(b'entry', note.to_bytes()))}",
                           "signed_by": "held", "later_commits": 0},
                "fixed_in_time": True, "anchored_at": iso(t.lock - 3_600), "anchor": None,
                "track": "closed_book", "episode": "", "forecast": fc.to_value(),
                "reveal": {"commit_hex": c.to_bytes().hex(), "salt_hex": salt.hex()},
                "status": s.status, "why": None,
                "outcome": {"value": y, "valid": iso(valid), "fact_cid": ocid, "token": f"emem:fact:{t.cell}:{ocid}"},
                "reference": {"rule": t.reference.to_value(), "forecast": ref.to_value(), "readings": len(hist)},
                "scored": s.to_value(), "reward": s.reward,
                "reward_token": f"emem:derived:{t.cell}:{b32(blake3(b'reward', t.cid().encode()))}",
                "result": f"/v1/rlvr/result/{t.cid()}/{LIVE_KEY[:8]}",
            }
            rows.append({"row": row, "task": t, "hist": hist, "ocid": ocid})
        return rows

    def trace(self, size: Optional[int]) -> Dict[str, Any]:
        n = len(self.live_rows) if size is None else size
        rows, entries = [], []
        for i, x in enumerate(self.live_rows[:n]):
            canonical = _json.dumps(x["row"])
            e = blake3(canonical.encode())
            entries.append(e)
            rows.append({"index": i, "entry_b32": b32(e), "canonical": canonical, "row": json.loads(canonical)})
        root = b32(fold_root(entries))
        return {"schema": "emem.rlvr.trace.v1", "key": LIVE_KEY, "pk8": LIVE_KEY[:8], "size": n, "root_b32": root,
                "token": f"emem:rvt:{LIVE_KEY}:{n}:{root}", "rows": rows}

    def lines(self, size: Optional[int]) -> Tuple[str, Dict[str, str]]:
        tr = self.trace(size)
        out = []
        for r in tr["rows"]:
            row = r["row"]
            sc = row["scored"]
            line = {"row": r["index"], "key": row["key"], "task": row["task"], "deck": row["deck"], "cell": row["cell"],
                    "band": row["band"], "lock": row["lock"], "window": row["window"], "track": row["track"],
                    "transcript": None, "forecast": row["forecast"], "outcome": row["outcome"]["value"],
                    "outcome_token": row["outcome"]["token"], "reference": row["reference"]["forecast"],
                    "score": sc.get("score"), "reference_score": sc.get("reference_score"), "reward": row["reward"],
                    "status": row["status"]}
            if self.line_extra:
                # What a 7.1 node adds to a training line (emem_rlvr::residual).
                from ememdev.rlvr.residual import residual

                x = self.live_rows[r["index"]]
                res = residual(x["task"], Forecast.from_value(row["forecast"]), row["outcome"]["value"])
                v = res.to_value() if res else {"residual": None, "median": None, "pit": None, "pit_range": None,
                                                "pit_rule": "emem.rlvr.pit.v1"}
                line.update(v)
            out.append(json.dumps(line, separators=(",", ":")))
        headers = {"x-emem-trace-size": str(tr["size"]), "x-emem-trace-root": tr["root_b32"],
                   "x-emem-trace-token": tr["token"]}
        return "".join(x + "\n" for x in out), headers

    def result(self, task_cid: str) -> Optional[Dict[str, Any]]:
        for x in self.live_rows:
            if x["row"]["task"] == task_cid:
                row, t = x["row"], x["task"]
                return {
                    "task": task_cid, "status": row["status"], "scored": row["scored"], "outcome": row["outcome"],
                    "reference": {"rule": "climatology", "forecast": row["reference"]["forecast"],
                                  "inputs": [{"valid": iso(s), "token": f"emem:fact:{t.cell}:{c}"} for s, c, _ in x["hist"]]},
                    "reward": {"token": row["reward_token"], "check": {"holds": True}},
                    "proof_bundle": {"task": json.loads(t.to_json()), "task_cbor_hex": t.canonical_cbor().hex(),
                                     "fixed_in_time": True},
                }
        return None

    # -- episodes --------------------------------------------------------------

    def open(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any], Dict[str, str]]:
        allowed = {"deck", "mode", "as_of", "track"}
        if set(body) - allowed:
            return 422, {"message": f"unknown field {sorted(set(body) - allowed)}"}, {}
        if body.get("deck") not in (DECK_NAME, DECK.cid()):
            return 404, {"message": "rlvr_unknown_deck: no live deck", "details": {"code": "rlvr_unknown_deck"}}, {}
        if body.get("mode") != "replay":
            return 400, {"message": "only replay in the stand-in", "details": {"code": "standin_replay_only"}}, {}
        if self.busy_first > 0:
            self.busy_first -= 1
            return 429, {"message": "episode_cap_open: this account holds 4 open episodes",
                         "details": {"code": "episode_cap_open"}}, {"retry-after": "0"}
        if self.day_cap is not None and self.opened >= self.day_cap:
            return 429, {"message": "episode_cap_day: this account opened its episodes for today",
                         "details": {"code": "episode_cap_day"}}, {}
        a = body.get("as_of") or ""
        at = None
        for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
            try:
                at = calendar.timegm(time.strptime(a, fmt))
            except ValueError:
                continue
        if at is None:
            return 400, {"message": f"episode_bad_as_of: {a}", "details": {"code": "episode_bad_as_of"}}, {}
        day, tasks = self.first_day_after(at)
        due = max(t.window[1] for t in tasks) + LATENCY_S
        if due > NOW:
            return 400, {"message": "episode_replay_too_recent: pick an earlier as_of",
                         "details": {"code": "episode_replay_too_recent"}}, {}
        self.opened += 1
        eid = b32(blake3(b"episode", str(self.opened).encode(), a.encode()))[:26]
        ep = {"id": eid, "as_of": at, "day": day, "tasks": tasks, "track": body.get("track") or "closed_book",
              "calls": [], "answers": [], "closed": None, "upstream": 0}
        self.episodes[eid] = ep
        return 200, self.view(ep), {}

    def view(self, ep: Dict[str, Any]) -> Dict[str, Any]:
        v = {
            "schema": "emem.rlvr.episode.v1", "episode": ep["id"], "handle": handle_of(ep["id"]),
            "status": "closed" if ep["closed"] else "open", "mode": "replay", "track": ep["track"],
            "deck": DECK_NAME, "deck_cid": DECK.cid(), "day": iso(ep["day"] * 86_400)[:10],
            "bound": {"mode": "replay", "as_of": iso(ep["as_of"]), "as_of_unix": ep["as_of"]},
            "tasks": [self.task_json(t) for t in ep["tasks"]],
            "mcp": f"/rlvr/e/{ep['id']}/mcp",
            "tools": ["episode", "locate", "recall", "recall_polygon", "weather_series", "answer"],
            "latencies": [{"reader": READER, "slot_s": 3_600, "latency_s": LATENCY_S}],
            "calls": len(ep["calls"]), "upstream_reads": {"used": ep["upstream"], "of": 12},
        }
        if ep["closed"]:
            v["transcript"] = ep["envelope"]
            v["answers"] = [dict(a, checked_here={"holds": True, "detail": "stand-in"}) for a in ep["answers"]]
            v["log"] = {"path": f"/memories/by_attester/{PUBKEY_B32[:8]}/rlvr/episodes/{handle_of(ep['id'])}.json"}
        else:
            v["answers"] = {"count": len(ep["answers"]), "shown": "when the episode closes"}
        return v

    def call(self, eid: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        ep = self.episodes.get(eid)

        def err(code: str, msg: str) -> Dict[str, Any]:
            return {"content": [{"type": "text", "text": f"{code}: {msg}"}],
                    "structuredContent": {"code": code, "message": msg}, "isError": True}

        if ep is None:
            return err("episode_unknown", "no such episode on this node")
        if ep["closed"]:
            return err("episode_closed", "this episode is closed; its transcript is signed")
        bound = ep["as_of"]
        served, body = [], {}
        if name == "episode":
            body = {k: v for k, v in self.view(ep).items() if k not in ("mcp", "transcript")}
        elif name == "weather_series":
            day0, day1 = day_unix(args["from"]), day_unix(args["to"])
            hour = args.get("hour")
            points, withheld = [], 0
            for d in range(day0, day1 + 1, 86_400):
                for h in ([hour] if hour is not None else range(24)):
                    slot = d + h * 3_600
                    if slot > bound or slot + LATENCY_S > bound:
                        withheld += 1
                        continue
                    cid, v = self.reading(args["cell"], slot)
                    if v is None:
                        continue
                    served.append(cid)
                    points.append({"token": f"emem:fact:{args['cell']}:{cid}", "cid": cid, "value": v, "unit": "degC",
                                   "valid": iso(slot), "available": iso(slot + LATENCY_S)})
            body = {"cell": args["cell"], "band": args["band"], "reader": READER, "bound": iso(bound),
                    "points": points, "withheld": [{"code": "episode_not_yet_published", "count": withheld}] if withheld else []}
        elif name == "answer":
            if self.not_scored_first > 0:
                self.not_scored_first -= 1
                return err("episode_not_scored", "the answer is not taken, and may be sent again: the upstream read failed")
            if self.refuse_after and len(ep["answers"]) >= self.refuse_after[0]:
                return err(self.refuse_after[1], "a refusal of the stand-in")
            cid = args.get("task")
            task = next((t for t in ep["tasks"] if t.cid() == cid), None)
            if task is None:
                return err("episode_task_not_assigned", "the episode assigns its tasks, and this one is not among them")
            if any(json.loads(a["body"])["task"] == cid for a in ep["answers"]) or cid in ep.get("void_answered", set()):
                return err("episode_already_answered", "one answer per task per episode: the first is the one scored")
            fc = Forecast.from_value(args.get("forecast"))
            ocid, y, valid, hist, ref, s = self.score(task, fc)
            if y is None:
                ep.setdefault("void_answered", set()).add(cid)
                body = {"accepted": True, "task": cid, "status": "void", "result": "void: no valid observation"}
            else:
                rbody = {
                    "v": "emem.rlvr.replay_reward.v1", "mode": "replay", "episode": handle_of(eid), "deck": DECK.cid(),
                    "task": cid, "task_cbor_hex": task.canonical_cbor().hex(), "as_of": ep["as_of"], "lock": task.lock,
                    "forecast": fc.to_value(), "outcome": {"value": y, "valid": valid, "fact": f"emem:fact:{task.cell}:{ocid}"},
                    "reference": {"rule": task.reference.to_value(), "forecast": ref.to_value(),
                                  "inputs": [{"valid": sl, "fact": f"emem:fact:{task.cell}:{c}"} for sl, c, _ in hist]},
                    "scored": s.to_value(), "reward": s.reward, "scorer": "rlvr_reward@1", "answered_at": NOW,
                    "board": "none", "anchor": "none needed",
                }
                text = _json.dumps(rbody)
                digest = preimage_v1(b"emem.rlvr.replay_reward.v1", ((1, blake3(text.encode())), (2, PUBKEY)))
                record = {"schema": "emem.rlvr.replay_reward.v1.envelope", "task": cid, "cid": b32(blake3(text.encode())),
                          "body": text, "pubkey_b32": PUBKEY_B32, "sig_b32": b32(SECRET.sign(digest))}
                ep["answers"].append(record)
                body = {"accepted": True, "task": cid, "record": record["cid"], "result": "scored now"}
        else:
            return err("episode_unknown_tool", f"this episode offers episode, weather_series, answer; not {name}")
        ep["calls"].append({"seq": len(ep["calls"]), "tool": name, "args": args, "bound": bound, "served": served})
        body["transcript"] = {"seq": len(ep["calls"]) - 1, "served_by_this_call": len(served)}
        return {"content": [{"type": "text", "text": json.dumps(body)}], "structuredContent": body, "isError": False}

    def close(self, eid: str) -> Tuple[int, Dict[str, Any]]:
        ep = self.episodes.get(eid)
        if ep is None:
            return 404, {"message": "episode_unknown: no episode", "details": {"code": "episode_unknown"}}
        if not ep["closed"]:
            ep["closed"] = NOW
            t = {"schema": "emem.rlvr.transcript.v1", "episode": handle_of(eid), "deck": DECK.cid(), "mode": "replay",
                 "as_of": ep["as_of"], "calls": ep["calls"], "answers": [a["cid"] for a in ep["answers"]],
                 "responder": PUBKEY_B32}
            text = json.dumps(t, separators=(",", ":"))
            cid = b32(blake3(text.encode()))
            digest = preimage_v1(b"emem.rlvr.transcript.v1", ((1, blake3(text.encode())), (2, PUBKEY)))
            ep["envelope"] = {"token": f"emem:episode:{handle_of(eid)}:{cid}", "cid": cid, "body": text,
                              "pubkey_b32": PUBKEY_B32, "sig_b32": b32(SECRET.sign(digest))}
        return 200, self.view(ep)


def _handler(world: World):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, status: int, body: Any, headers: Optional[Dict[str, str]] = None, ctype="application/json"):
            raw = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            parts = [p for p in u.path.split("/") if p]
            with world.lock:
                world.requests.append(("GET", u.path, None))
                if u.path == "/v1/rlvr/decks":
                    return self.send(200, {"schema": "emem.rlvr.decks.v1", "decks": [world.deck_json()]})
                if u.path == "/v1/rlvr/tasks":
                    day = q.get("day")
                    d = day_unix(day) // 86_400 if day else NOW // 86_400 + 4
                    return self.send(200, {"deck": DECK_NAME, "deck_cid": DECK.cid(), "day": iso(d * 86_400)[:10],
                                           "tasks": [world.task_json(t) for t in DECK.tasks_for_day(d)]})
                if parts[:3] == ["v1", "rlvr", "trace"] and len(parts) == 4:
                    if parts[3] not in (LIVE_KEY, LIVE_KEY[:8]):
                        return self.send(404, {"message": "rlvr_no_commit: no commit", "details": {"code": "rlvr_no_commit"}})
                    size = int(q["size"]) if "size" in q else None
                    if q.get("format") == "jsonl":
                        text, headers = world.lines(size)
                        return self.send(200, text, headers, "application/x-ndjson; charset=utf-8")
                    return self.send(200, world.trace(size))
                if parts[:3] == ["v1", "rlvr", "result"] and len(parts) == 5:
                    r = world.result(parts[3]) if parts[4] in (LIVE_KEY, LIVE_KEY[:8]) else None
                    if r is None:
                        return self.send(404, {"message": "rlvr_no_commit: no commit", "details": {"code": "rlvr_no_commit"}})
                    return self.send(200, r)
                if parts[:2] == ["v1", "facts"] and len(parts) == 3:
                    raw = world.facts.get(parts[2])
                    if raw is None:
                        return self.send(404, {"message": "cid_not_found"})
                    return self.send(200, raw, ctype="application/cbor")
                if parts[:3] == ["v1", "rlvr", "episodes"] and len(parts) == 4:
                    ep = world.episodes.get(parts[3])
                    return self.send(200, world.view(ep)) if ep else self.send(404, {"message": "episode_unknown"})
                if parts[:3] == ["v1", "rlvr", "transcripts"] and len(parts) == 4:
                    ep = next((e for e in world.episodes.values() if handle_of(e["id"]) == parts[3] and e["closed"]), None)
                    if ep is None:
                        return self.send(404, {"message": "episode_unknown: none", "details": {"code": "episode_unknown"}})
                    v = world.view(ep)
                    v.pop("episode")
                    return self.send(200, v)
            return self.send(404, {"message": "no route"})

        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"null")
            auth = self.headers.get("authorization")
            parts = [p for p in u.path.split("/") if p]
            with world.lock:
                world.requests.append(("POST", u.path, auth))
                needs_key = u.path in ("/v1/rlvr/episodes", "/v1/rlvr/episodes/close", "/v1/rlvr/commit")
                if needs_key and auth != f"Bearer {API_KEY}":
                    return self.send(401, {"code": "unauthorized", "message": "sign_in_required: an episode needs a signed-in account with the publish scope",
                                           "details": {"code": "sign_in_required"}})
                if u.path == "/v1/rlvr/episodes":
                    status, v, headers = world.open(body)
                    return self.send(status, v, headers)
                if u.path == "/v1/rlvr/episodes/close":
                    status, v = world.close(body.get("episode"))
                    return self.send(status, v)
                if parts[:2] == ["rlvr", "e"] and len(parts) == 4 and parts[3] == "mcp":
                    rid, method, params = body.get("id"), body.get("method"), body.get("params") or {}
                    if method == "tools/list":
                        result = {"tools": [{"name": n} for n in ("episode", "locate", "recall", "recall_polygon", "weather_series", "answer")]}
                    elif method == "tools/call":
                        result = world.call(parts[2], params.get("name"), params.get("arguments") or {})
                    else:
                        return self.send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}})
                    return self.send(200, {"jsonrpc": "2.0", "id": rid, "result": result})
            return self.send(404, {"message": "no route"})

    return H


class Standin:
    """`with Standin() as s:` serves a World on 127.0.0.1 at `s.url`."""

    def __init__(self, **world_kw: Any) -> None:
        self.world = World(**world_kw)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.world))
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "Standin":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
