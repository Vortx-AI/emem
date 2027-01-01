"""Offline replay packs: read, check and score them, and build or fetch them.

A pack (`emem.rlvr.pack.v1`) is a deck's replay tasks for a range of days,
built once by a node (`POST /v1/rlvr/packs`) so a lab trains at its own
volume with no call to emem per rollout. A pack folder holds:

- `tasks.parquet`: one row per task, with its canonical CBOR, its lock and
  window, its status, its outcome and its reference forecast;
- `readings.parquet`: one row per reading a task cites, with its role
  (`context`, `reference` or `outcome`), whether a replay bound at the task's
  lock admits it, its value and its fact cid;
- `facts.parquet`: the canonical CBOR of every fact cited;
- `croissant.json`: a Croissant 1.1 card (fields, the split by lock, the
  licence and attribution of each source);
- `index.md`: a `pointer.v1` note the node wrote under its own key, one row
  per file above (length and BLAKE3) under one Merkle root;
- `manifest.json`: the build's answer, with the node's signature over the
  note.

`Pack.reward(task, forecast)` gives the reward `rlvr_replay_reward@1` gives
the same forecast in a replay episode, from these files alone.
A file is hashed against its row in the note before it is parsed.
`Pack.verify()` checks the files against the signed note and every row
against the bytes it cites. `observation` and `item` give what an agent may
see: the task and the readings its bound admits, never the outcome.

    from ememdev.rlvr.pack import Pack, download

    download(ROOT, "pack/")                        # refuses another root
    pack = Pack("pack/")
    assert all(c.holds for c in pack.verify(pubkey_b32=PINNED, root=ROOT))
    for cid in pack.task_ids(split="train"):
        obs = pack.observation(cid)
        forecast = my_policy(obs)                  # {"quantiles": [...]}
        r = pack.reward(cid, forecast).reward      # None for a void task

The files are standard Parquet: pyarrow, DuckDB or Polars read them too.
This module reads them with the standard library (`_parquet`). Reading a
pack needs blake3 (a dependency of ememdev), the signature check
`cryptography` (the `signing` extra). A check that cannot run for want of
either fails: `holds` is False. With a pinned key, a pack with no signature
fails too.

Replay is leak-limited: a model whose training data reaches past a task's
lock may hold its outcome. The outcome is an ERA5 reanalysis value read
through the Open-Meteo archive, an estimate, not a thermometer reading.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import re
import stat
import struct
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import _cbor
from ._common import MEAN_RULE
from ._http import Http, RlvrHTTPError
from ._parquet import read_table
from .baseline import moved_usual, reference as make_reference
from .evals import _PICKED, reward_words, usual_words
from .export import Check, _b32, _b32d, _ed25519, _fact_reading, _preimage_v1
from .notice import say_notice
from .score import Forecast, Scored, reward as score_reward, score as score_of
from .task import Reading, Task

__all__ = [
    "PACK_SCHEMA",
    "TREE_FILES",
    "Pack",
    "PackError",
    "build",
    "download",
    "check_against_node",
    "tree_root",
]

PACK_SCHEMA = "emem.rlvr.pack.v1"
PACK_DOMAIN = b"emem.rlvr.pack.v1"
TREE_FILES = ("tasks.parquet", "readings.parquet", "facts.parquet", "croissant.json")
NOTE_FILE = "index.md"
MANIFEST_FILE = "manifest.json"
ROLES = ("context", "reference", "outcome")
SPLITS = ("train", "valid", "test")
COLUMNS = {
    "tasks.parquet": (
        "task", "deck", "deck_cid", "day", "place_id", "place", "cell", "band", "reader", "lock",
        "window_start", "window_end", "target", "newest_admissible", "form_json", "reference_rule_json",
        "task_json", "task_cbor", "status", "outcome", "outcome_valid", "outcome_fact",
        "reference_forecast_json", "reference_score", "split",
    ),
    "readings.parquet": ("task", "role", "valid", "available", "admitted", "value", "fact"),
    "facts.parquet": ("fact", "cell", "band", "valid", "cbor"),
}
# A pack's note and manifest are text; a larger one is not read.
MAX_TEXT = 4 << 20
# What reading a file a stranger wrote can raise.
BAD = (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError)
# The unit a prompt names, for the bands a deck asks about today.
UNITS = {
    "era5.t2m": "degrees Celsius",
    "era5.t2m_grid": "degrees Celsius",
    "ghcn.tmax": "degrees Celsius",
    "ghcn.tmax_settled": "degrees Celsius",
    "sentinel1_raw": "dB (Sentinel-1 VV backscatter)",
    "indices.ndsi": "NDSI, from -1 to 1",
    "indices.nbr": "NBR, from -1 to 1",
    "modis.ndvi_mean": "NDVI, from -1 to 1",
    "s2.ndvi_change_30d": "NDVI, the middle of the 30 days that end on the day, minus the middle of the 30 days that end 32 days earlier",
}
HOUR_S = 3_600


class PackError(ValueError):
    """A pack file that is missing, is not the file the note lists, or does
    not read as a pack."""


def _read(path: Path, most: int) -> Optional[bytes]:
    """A regular file's bytes, at most `most` of them; None when there is no
    such file or it is larger. A device or a pipe is not read."""
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > most:
            return None
        with open(path, "rb") as f:
            data = f.read(st.st_size + 1)
    except OSError:
        return None
    return data if len(data) <= most else None


def _blake3(*parts: bytes) -> bytes:
    from ._common import blake3

    return blake3(*parts)


def _have_blake3() -> bool:
    try:
        import blake3  # noqa: F401
    except ImportError:
        return False
    return True


def _unix(iso: str) -> int:
    return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))


def _iso(t: Optional[int]) -> Optional[str]:
    if t is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# -- the index note ------------------------------------------------------------


def _front(text: str, key: str) -> Optional[str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        if line.startswith(key + ":"):
            return line[len(key) + 1:].strip()
    return None


def _index_rows(text: str) -> List[Tuple[str, str, int, int, str]]:
    """The pointer rows of a note, as `GET /v1/tree` reads them:
    `| label | url | offset | length | blake3 |`."""
    out = []
    for line in text.splitlines():
        if not (line.startswith("| ") and line.endswith(" |")):
            continue
        cells = line[2:-2].split(" | ")
        if len(cells) not in (5, 6):
            continue
        label, url, off, ln, h = cells[0], cells[1], cells[2], cells[3], cells[4].strip()
        if not label.strip() or label.strip() == "what" or not off.isdigit() or not ln.isdigit():
            continue
        out.append((label.strip(), "" if url == "·" else url, int(off), int(ln), h))
    return out


def _leaf(url: str, offset: int, length: int, hash32: bytes) -> bytes:
    return _blake3(url.encode("utf-8"), struct.pack(">Q", offset), struct.pack(">Q", length), hash32)


def tree_root(leaves: Sequence[bytes]) -> bytes:
    """The note tree's root: `node = blake3(left || right)`, an odd node
    promoted unchanged (crates/emem-api-rest/src/tree.rs)."""
    if not leaves:
        raise ValueError("no leaves")
    level = list(leaves)
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level), 2):
            nxt.append(_blake3(level[i], level[i + 1]) if i + 1 < len(level) else level[i])
        level = nxt
    return level[0]


# -- the pack ------------------------------------------------------------------


class Pack:
    """A pack folder, read once into memory.

    Each file's length and BLAKE3 are checked against its row in the note
    before a byte of it is parsed, and the bytes checked are the ones parsed.
    A file that does not match raises PackError when its rows are asked for."""

    def __init__(self, path: Any) -> None:
        self.path = Path(path)
        note = _read(self.path / NOTE_FILE, MAX_TEXT)
        if note is None:
            raise PackError(f"{self.path / NOTE_FILE} is missing, or is not a pack's note")
        self.note = note
        self.manifest: Optional[Dict[str, Any]] = None
        self.manifest_error: Optional[str] = None
        mp = self.path / MANIFEST_FILE
        if mp.exists():
            try:
                got = json.loads(_read(mp, MAX_TEXT) or b"")
                if not isinstance(got, dict):
                    raise ValueError("not a JSON object")
                self.manifest = got
            except (ValueError, RecursionError) as e:
                self.manifest_error = str(e)
        self._rows = _index_rows(self._text)
        self._files: Dict[str, bytes] = {}
        self._bad: Dict[str, str] = {}
        listed = {label: (off, ln, h) for label, _, off, ln, h in self._rows}
        for name in TREE_FILES:
            if name not in listed:
                self._bad[name] = f"the note does not list {name}"
                continue
            off, ln, h = listed[name]
            data = _read(self.path / name, ln)
            if data is None:
                self._bad[name] = f"{name} is missing, or is longer than its row says"
            elif not _have_blake3():
                self._bad[name] = f"{name} was not checked: blake3 is not installed (pip install blake3)"
            elif off != 0 or ln != len(data) or _b32(_blake3(data)) != h:
                self._bad[name] = f"{name} does not match its row"
            else:
                self._files[name] = data
        self._tables: Dict[str, List[Dict[str, Any]]] = {}
        self._facts: Optional[Dict[str, Dict[str, Any]]] = None
        self._by_task: Optional[Dict[str, Dict[str, Any]]] = None
        self._by_role: Optional[Dict[str, Dict[str, List[Dict[str, Any]]]]] = None
        self._task: Dict[str, Task] = {}
        self._ref: Dict[str, Optional[Forecast]] = {}

    def __len__(self) -> int:
        return len(self.tasks)

    @property
    def _text(self) -> str:
        return self.note.decode("utf-8")

    def _table(self, name: str) -> List[Dict[str, Any]]:
        if name not in self._tables:
            if name in self._bad:
                raise PackError(self._bad[name])
            names, rows = read_table(self._files[name])
            if tuple(names) != COLUMNS[name]:
                raise PackError(f"{name} has the columns {names}, not a pack's")
            self._tables[name] = rows
        return self._tables[name]

    @property
    def tasks(self) -> List[Dict[str, Any]]:
        return self._table("tasks.parquet")

    @property
    def readings(self) -> List[Dict[str, Any]]:
        return self._table("readings.parquet")

    @property
    def by_task(self) -> Dict[str, Dict[str, Any]]:
        """Task cid -> its row."""
        if self._by_task is None:
            rows = self.tasks
            by = {r["task"]: r for r in rows}
            if len(by) != len(rows):
                raise PackError("tasks.parquet lists a task twice")
            self._by_task = by
        return self._by_task

    @property
    def _roles(self) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
        if self._by_role is None:
            by: Dict[str, Dict[str, List[Dict[str, Any]]]] = {cid: {r: [] for r in ROLES} for cid in self.by_task}
            for r in self.readings:
                if r["task"] not in by or r["role"] not in ROLES:
                    raise PackError(f"readings.parquet holds a {r['role']!r} reading of {r['task']!r}, which the pack does not list")
                by[r["task"]][r["role"]].append(r)
            self._by_role = by
        return self._by_role

    @property
    def facts(self) -> Dict[str, Dict[str, Any]]:
        """Fact cid -> its row (`cell`, `band`, `valid`, `cbor`)."""
        if self._facts is None:
            self._facts = {r["fact"]: r for r in self._table("facts.parquet")}
        return self._facts

    @property
    def root(self) -> Optional[str]:
        return _front(self._text, "root")

    def task(self, cid: str) -> Task:
        if cid not in self._task:
            self._task[cid] = Task.from_value(json.loads(self.by_task[cid]["task_json"]))
        return self._task[cid]

    def task_ids(self, split: Optional[str] = None, status: Optional[str] = "resolved") -> List[str]:
        """Task cids in pack order, of one split and status (None: any)."""
        return [
            r["task"]
            for r in self.tasks
            if (split is None or r["split"] == split) and (status is None or r["status"] == status)
        ]

    def readings_of(self, cid: str, role: str, admitted_only: bool = False) -> List[Dict[str, Any]]:
        rows = self._roles[cid][role]
        if not admitted_only:
            return list(rows)
        lock = self.task(cid).lock
        return [r for r in rows if r["admitted"] and r["valid"] <= lock and r["available"] <= lock]

    def outcome(self, cid: str) -> Optional[float]:
        """The value the task resolves to, by the task's own rule over its
        outcome readings; None for a void task."""
        rs = [Reading(r["valid"], r["value"]) for r in self.readings_of(cid, "outcome") if r["value"] is not None]
        return self.task(cid).resolve(rs)

    def reference(self, cid: str) -> Optional[Forecast]:
        """The reference forecast, rebuilt from the reference readings in the
        order the replay answer reads them."""
        if cid not in self._ref:
            rs = [Reading(r["valid"], r["value"]) for r in self.readings_of(cid, "reference") if r["value"] is not None]
            self._ref[cid] = make_reference(self.task(cid), rs)
        return self._ref[cid]

    def reward(self, cid: str, forecast: Any) -> Scored:
        """`rlvr_replay_reward@1` for `forecast` on task `cid`, from the pack
        alone: clip((S_ref - S) / scale, -1, 1); an abstention 0; a forecast
        that does not fit the form -1. A void task (no observation in its
        window) is checked first and has no reward, whatever the forecast,
        as the replay answer orders it."""
        if cid not in self.by_task:
            raise KeyError(f"no task {cid} in this pack")
        y = self.outcome(cid)
        if y is None:
            return Scored.void()
        ref = self.reference(cid)
        if ref is None:
            raise ValueError(f"task {cid}: its readings make no reference, so the node does not score it")
        f = forecast if isinstance(forecast, Forecast) else Forecast.from_value(forecast)
        return score_reward(self.task(cid), f, ref, y)

    def simple_rules(self, cid: str) -> Dict[str, Forecast]:
        """The forecasts of the rules that need no training, by name, from
        what a forecaster may see: `usual` (the reference, reward 0),
        `newest` (the newest reading with the usual spread) and `moved_usual`
        (`baseline.moved_usual`). On a task that asks no quantiles, `usual`
        alone."""
        usual = self.reference(cid)
        if usual is None:
            return {}
        out = {"usual": usual}
        if usual.kind == "quantiles":
            seen = [r["value"] for r in self.readings_of(cid, "context", admitted_only=True) if r["value"] is not None]
            newest = seen[-1] if seen else None
            out["newest"] = moved_usual(usual, newest, 1.0)
            out["moved_usual"] = moved_usual(usual, newest)
        return out

    def observation(self, cid: str) -> Dict[str, Any]:
        """What an agent may see for task `cid` at its lock: the task, and the
        context and reference readings the bound admits. Never the outcome.
        The lock, window, cell and form are read from the task's own bytes."""
        r = self.by_task[cid]
        t = self.task(cid)
        if t.cid() != cid:
            raise PackError(f"the task's bytes hash to {t.cid()}, not {cid}")
        target = t.resolution.target if t.resolution.kind == "nearest" else None
        view = lambda role: [  # noqa: E731
            {"valid": x["valid"], "valid_iso": _iso(x["valid"]), "value": x["value"], "fact": x["fact"]}
            for x in self.readings_of(cid, role, admitted_only=True)
        ]
        return {
            "task": cid,
            "task_json": json.loads(r["task_json"]),
            "deck": r["deck"],
            "place": r["place"],
            "place_id": r["place_id"],
            "cell": t.cell,
            "band": t.band,
            "reader": t.reader,
            "lock": t.lock,
            "lock_iso": _iso(t.lock),
            "target": target,
            "target_iso": _iso(target),
            "window": list(t.window),
            "form": t.form.to_value(),
            "bound": {"as_of": t.lock, "newest_admissible": r["newest_admissible"]},
            "context": view("context"),
            "reference_inputs": view("reference"),
            "split": r["split"],
        }

    def asked(self, cid: str, n: int = 3, last: int = 14) -> List[Tuple[str, str, str]]:
        """The readings a prompt with `cite` asks the model to state: the
        newest `n` that have a value, of the newest `last` admitted context
        readings, as (cell, band, time). A reading without a value (a signed
        absence, `None` in the prompt) is not asked for: nobody can state it.
        It is the `asked` of `claims.grounded_reward`. For a prompt made with
        another `last`, pass the same `last` here."""
        o = self.observation(cid)
        have = [c for c in (o["context"][-last:] if last > 0 else []) if c["value"] is not None]
        return [(o["cell"], o["band"], c["valid_iso"]) for c in have[-n:]] if n > 0 else []

    def prompt(self, cid: str, last: int = 14, usual: bool = False, cite: bool = False) -> str:
        """A question for a language model, from `observation` only: the task,
        and the newest `last` context readings. With `usual` it also states
        the usual range (the reference the reward is measured against, made
        from earlier years) and the reward rule, so a model knows what it is
        paid for. With `cite` each reading carries its `emem:fact:` token, and
        the prompt also asks for the readings of `asked`, each with its token.
        When none of them has a value, it asks for none."""
        o = self.observation(cid)
        levels = (o["form"].get("quantiles") or {}).get("levels")
        ctx = o["context"][-last:] if last else []
        token = lambda c: f" [emem:fact:{o['cell']}:{c['fact']}]" if cite else ""  # noqa: E731
        lines = [f"{c['valid_iso']}: {c['value']}{token(c)}" for c in ctx]
        unit = UNITS.get(o["band"], "the band's unit")
        if levels is not None:
            ask = (
                f"Give the {', '.join(str(x) for x in levels)} quantiles of the value in {unit}, "
                f"as {len(levels)} non-decreasing numbers in that order, as JSON: {{\"quantiles\": [...]}}."
            )
        else:
            p = o["form"].get("probability") or {}
            ask = f"Give the probability, from 0 to 1, that the value is {p.get('op')} {p.get('threshold')}."
        if o["target"] is not None:
            which, same = f"the reading nearest {o['target_iso']} UTC", " at the same hour"
        else:
            a, b = (_iso(x) for x in o["window"])
            which, same = f"{_PICKED[self.task(cid).resolution.kind]} between {a} and {b} UTC", ""
        klass = ", an ERA5 reanalysis value, not a station reading" if o["band"].startswith("era5.") else ""
        return (
            f"Forecast {o['band']} (read with {o['reader']}{klass}) at {o['place'] or o['cell']} "
            f"(cell {o['cell']}), {which}. It is now {o['lock_iso']}; "
            f"readings published by now end at {_iso(o['bound']['newest_admissible'])}. "
            f"The last {len(lines)} readings{same}:\n" + "\n".join(lines) + (self._usual_text(cid) if usual else "") + f"\n{ask}"
            + (self._cite_text(cid, ctx) if cite and any(c["value"] is not None for c in ctx) else "")
        )

    def _cite_text(self, cid: str, ctx: Sequence[Mapping[str, Any]]) -> str:
        times = ", ".join(at for _, _, at in self.asked(cid, last=len(ctx)))
        unit = self._facts_unit(next(c["fact"] for c in reversed(ctx) if c["value"] is not None))
        example = json.dumps({"cell": "...", "band": "...", "when": "...", "value": 0.0, "unit": unit, "cite": "emem:fact:..."})
        return (
            f"\nIn the same JSON object, under \"claims\", state the readings of {times}, "
            f"one object for each, and cite the token printed beside it: {example}."
        )

    def _facts_unit(self, fact: str) -> str:
        return str(_cbor.decode(self.facts[fact]["cbor"]).get("unit") or "")

    def _usual_text(self, cid: str) -> str:
        t = self.task(cid)
        ref = self.reference(cid)
        said = usual_words(t.form.to_value(), None if ref is None else ref.to_value())
        return f"\n{said}\n{reward_words(t.to_value())}" if said else f"\n{reward_words(t.to_value())}"

    def item(self, cid: str, usual: bool = False, cite: bool = False) -> Dict[str, Any]:
        """An evaluation item in the shape `evals.parse_answer` reads."""
        o = self.observation(cid)
        return {
            "id": cid,
            "input": self.prompt(cid, usual=usual, cite=cite),
            "task": o["task_json"],
            "metadata": {k: o[k] for k in ("deck", "place", "cell", "band", "reader", "lock", "target", "window", "split")},
        }

    # -- checks ------------------------------------------------------------

    def verify(self, pubkey_b32: Optional[str] = None, root: Optional[str] = None) -> List[Check]:
        """Check the pack with no call to any server: the files against the
        node's note and its root (the one you asked for, when you pass
        `root`), the note's signature (under the key you pin), every fact
        against its cid, every reading against its fact, its task and the
        bound, every task against its bytes, its outcome, its reference and
        its split, and the Croissant card's checksums.

        With `pubkey_b32`, a pack whose signature is missing or cannot be
        checked fails. Without it `signature` says who signed, and is None
        for a pack nobody signed."""
        out: List[Check] = []
        out.append(self._check_files())
        out.append(self._check_root(root))
        out.append(self._check_signature(pubkey_b32))
        facts_ok, values = self._guard("facts", self._check_facts)
        out.append(facts_ok)
        out.append(self._guard("readings", lambda: (self._check_readings(values or {}), None))[0])
        out.append(self._guard("tasks", lambda: (self._check_tasks(), None))[0])
        out.append(self._guard("croissant", lambda: (self._check_card(), None))[0])
        return out

    @staticmethod
    def _guard(name: str, check: Callable[[], Tuple[Check, Any]]) -> Tuple[Check, Any]:
        try:
            return check()
        except BAD + (ImportError,) as e:
            return Check(name, False, f"not checked: {type(e).__name__}: {e}"), None

    def _check_files(self) -> Check:
        bad = [self._bad[n] for n in TREE_FILES if n in self._bad]
        names = [r[0] for r in self._rows]
        if tuple(names) != TREE_FILES:
            bad.append(f"the note lists {names}, not {list(TREE_FILES)}")
        return Check("files", not bad, "; ".join(bad) or f"{len(names)} files match their rows in index.md")

    def _check_root(self, asked: Optional[str]) -> Check:
        if not _have_blake3():
            return Check("root", False, "blake3 is not installed (pip install blake3)")
        stated = self.root
        try:
            got = _b32(tree_root([_leaf(url, off, ln, _b32d(h)) for _, url, off, ln, h in self._rows]))
        except BAD as e:
            return Check("root", False, f"the rows make no root: {e}")
        if got != stated:
            return Check("root", False, "the rows do not fold to the note's root")
        if asked is not None and stated != asked:
            return Check("root", False, f"the note's root is {stated}, not {asked}, the one asked for")
        return Check("root", True, f"the rows fold to the stated root {stated}" + (", the one asked for" if asked else ""))

    def _check_signature(self, pinned: Optional[str]) -> Check:
        unsigned: Optional[bool] = None if pinned is None else False
        if self.manifest is None:
            return Check("signature", unsigned, self.manifest_error or "no manifest.json with the note's signature")
        sig = (self.manifest.get("index") or {}) if isinstance(self.manifest.get("index"), dict) else {}
        sig = sig.get("signature")
        if not isinstance(sig, dict):
            return Check("signature", unsigned, "manifest.json holds no signature of the note")
        if pinned is not None and sig.get("pubkey_b32") != pinned:
            return Check("signature", False, f"signed by {sig.get('pubkey_b32')}, not the key you pinned")
        if not _have_blake3():
            return Check("signature", False, "blake3 is not installed (pip install blake3)")
        try:
            key = _b32d(sig["pubkey_b32"])
            digest = _preimage_v1(PACK_DOMAIN, ((1, _blake3(self.note)), (2, key)))
            if digest.hex() != sig.get("digest_hex"):
                return Check("signature", False, "the note's digest is not the one signed")
            ok = _ed25519(key, _b32d(sig["sig_b32"]), digest)
        except BAD as e:
            return Check("signature", False, f"the signature does not read: {e}")
        if ok is None:
            return Check("signature", False, "cryptography is not installed (pip install 'ememdev[signing]')")
        who = "the key you pinned" if pinned else f"{sig['pubkey_b32']} (pin it to check who signed)"
        return Check("signature", ok, f"Ed25519 by {who} over PreimageV1(emem.rlvr.pack.v1)" if ok else "the signature does not hold")

    def _check_facts(self) -> Tuple[Check, Dict[str, Tuple[int, Optional[float]]]]:
        values: Dict[str, Tuple[int, Optional[float]]] = {}
        bad = []
        for cid, row in self.facts.items():
            try:
                values[cid] = _fact_reading(cid, row["cbor"], row["cell"], row["band"])
            except BAD as e:
                bad.append(str(e))
        detail = "; ".join(bad[:3]) or f"{len(self.facts)} facts hash to their cids"
        return Check("facts", not bad, detail), values

    def _check_readings(self, values: Mapping[str, Tuple[int, Optional[float]]]) -> Check:
        if not values:
            return Check("readings", False, "no fact was checked")
        bound = (self.manifest or {}).get("bound")
        latency = bound.get("latency_s") if isinstance(bound, dict) else None
        bad = []
        for r in self.readings:
            row = self.by_task.get(r["task"])
            got = values.get(r["fact"])
            if row is None or got is None:
                bad.append(f"a reading of {r['task']} cites {r['fact']}, which the pack does not hold")
                continue
            t = self.task(r["task"])
            fact = self.facts[r["fact"]]
            if (fact["cell"], fact["band"]) != (t.cell, t.band):
                bad.append(f"{r['fact']} is {fact['band']} at {fact['cell']}, its task reads {t.band} at {t.cell}")
            if got != (r["valid"], r["value"]):
                bad.append(f"{r['fact']} holds {got}, the row says {(r['valid'], r['value'])}")
            lat = r["available"] - r["valid"]
            if latency is not None and lat != latency:
                bad.append(f"{r['fact']} states a latency of {lat} s, the pack {latency} s")
            if lat < 0 or lat != t.lock - row["newest_admissible"]:
                bad.append(f"{r['fact']} states a latency of {lat} s, its task {t.lock - row['newest_admissible']} s")
            if r["admitted"] != (r["valid"] <= t.lock and r["available"] <= t.lock):
                bad.append(f"{r['fact']} is marked admitted={r['admitted']} against the lock")
            if r["role"] == "outcome" and r["admitted"]:
                bad.append(f"an outcome reading of {r['task']} is admitted")
        return Check("readings", not bad, "; ".join(bad[:3]) or f"{len(self.readings)} readings are their facts' values at their task's cell and band, and the bound flags hold")

    def _split_bounds(self) -> Tuple[int, int]:
        """The split's boundaries, from the card (its bytes are under the
        note's root) and, when the manifest states them, the same there."""
        card = json.loads(self._card_bytes())
        text = next((r.get("description") or "" for r in card.get("recordSet") or [] if r.get("@id") == "splits"), "")
        at = r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)"
        m = re.search(rf"valid_from {at}, test_from {at}\.", text)
        if m is None:
            raise PackError("the card does not state valid_from and test_from")
        split = (self.manifest or {}).get("split")
        if isinstance(split, dict) and (split.get("valid_from"), split.get("test_from")) != m.groups():
            raise PackError("the card and the manifest state different split boundaries")
        return _unix(m.group(1)), _unix(m.group(2))

    def _check_row(self, r: Mapping[str, Any], t: Task, bounds: Tuple[int, int]) -> List[str]:
        """What a task's row says that the task's own bytes do not."""
        bad = []
        target = t.resolution.target if t.resolution.kind == "nearest" else None
        for name, want in (
            ("deck_cid", t.deck),
            ("cell", t.cell),
            ("band", t.band),
            ("reader", t.reader),
            ("lock", t.lock),
            ("window_start", t.window[0]),
            ("window_end", t.window[1]),
            ("target", target),
        ):
            if r[name] != want:
                bad.append(f"{name} is {r[name]}, the task's bytes say {want}")
        if json.loads(r["form_json"]) != t.form.to_value():
            bad.append("form_json is not the task's form")
        if json.loads(r["reference_rule_json"]) != t.reference.to_value():
            bad.append("reference_rule_json is not the task's reference")
        split = "test" if t.lock >= bounds[1] else "valid" if t.lock >= bounds[0] else "train"
        if r["split"] != split:
            bad.append(f"split is {r['split']}, its lock is in {split}")
        return bad

    def _check_tasks(self) -> Check:
        bad = []
        bounds = self._split_bounds()
        places: Dict[str, Tuple[Any, Any]] = {}
        cells: Dict[Any, str] = {}
        first: Dict[str, int] = {}
        for r in self.tasks:
            cid = r["task"]
            try:
                t = self.task(cid)
                if t.canonical_cbor() != r["task_cbor"]:
                    bad.append(f"{cid}: task_json does not make task_cbor")
                if t.cid() != cid:
                    bad.append(f"{cid}: the bytes hash to {t.cid()}")
                bad += [f"{cid}: {w}" for w in self._check_row(r, t, bounds)]
                # The bytes name a place by its cell, so a place's name and id
                # must go with one cell and no other.
                place = (r["place_id"], r["place"])
                if places.setdefault(t.cell, place) != place:
                    bad.append(f"{cid}: {t.cell} is named {place} and {places[t.cell]}")
                if r["place_id"] is not None and cells.setdefault(r["place_id"], t.cell) != t.cell:
                    bad.append(f"{cid}: place {r['place_id']} is at {t.cell} and {cells[r['place_id']]}")
                first[r["split"]] = min(t.lock, first.get(r["split"], t.lock))
                y = self.outcome(cid)
                if (y is None) != (r["status"] == "void") or (y is not None and y != r["outcome"]):
                    bad.append(f"{cid}: the outcome readings resolve to {y}, the row says {r['outcome']} ({r['status']})")
                if y is not None:
                    cites = [x["fact"] for x in self.readings_of(cid, "outcome") if x["value"] == y]
                    if r["outcome_fact"] not in cites:
                        bad.append(f"{cid}: the outcome fact is not an outcome reading of that value")
                ref = self.reference(cid)
                want = json.loads(r["reference_forecast_json"]) if r["reference_forecast_json"] else None
                if (ref.to_value() if ref else None) != want:
                    bad.append(f"{cid}: the reference readings make {ref.to_value() if ref else None}, the row {want}")
                if y is not None and ref is not None and score_of(t, ref, y) != r["reference_score"]:
                    bad.append(f"{cid}: the reference scores {score_of(t, ref, y)}, the row {r['reference_score']}")
                if any(x["valid"] >= t.lock for x in self.readings_of(cid, "reference")):
                    bad.append(f"{cid}: a reference reading is valid at or after the lock")
            except BAD as e:
                bad.append(f"{cid} does not read: {e}")
        for r in self.tasks:
            later = [first[s] for s in SPLITS[SPLITS.index(r["split"]) + 1:] if s in first] if r["split"] in SPLITS else []
            if later and r["window_end"] >= min(later):
                bad.append(f"{r['task']}: its window reaches a later split's first lock")
        n = len(self.tasks)
        return Check("tasks", not bad, "; ".join(bad[:3]) or f"{n} tasks rebuild from their bytes, outcome readings and reference readings, and their columns and splits are the bytes'")

    def _card_bytes(self) -> bytes:
        if "croissant.json" in self._bad:
            raise PackError(self._bad["croissant.json"])
        return self._files["croissant.json"]

    def _check_card(self) -> Check:
        card = json.loads(self._card_bytes())
        bad = []
        listed = set()
        for d in card.get("distribution") or []:
            name = d.get("contentUrl")
            listed.add(name)
            if name not in TREE_FILES[:3]:
                bad.append(f"the card lists {name!r}, which is not a pack's table")
            elif name in self._bad:
                bad.append(self._bad[name])
            elif hashlib.sha256(self._files[name]).hexdigest() != d.get("sha256"):
                bad.append(f"{name} does not match its sha256")
        if listed != set(TREE_FILES[:3]):
            bad.append("the card does not list the pack's three tables")
        if card.get("conformsTo") != "http://mlcommons.org/croissant/1.1":
            bad.append(f"conformsTo is {card.get('conformsTo')}")
        return Check("croissant", not bad, "; ".join(bad) or "every file the card lists matches its sha256")


# -- building and fetching -------------------------------------------------------


def build(
    deck: str,
    start: str,
    end: str,
    *,
    http: Optional[Http] = None,
    fill: int = 0,
    context_days: Optional[int] = None,
    pace_s: float = 10.0,
    max_calls: int = 200,
    log: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Ask a node to build a pack, again while it says readings are missing,
    one call at a time and `pace_s` apart. With `fill` each call may read that
    many runs upstream. Returns the manifest. An upstream failure (502) or a
    pack that makes no progress ends the loop with RlvrHTTPError: a failing
    source is not asked again in a loop. Needs an account key with the
    publish scope."""
    http = http or Http()
    say_notice(deck, http)
    once = replace(http, retries=0)
    body: Dict[str, Any] = {"deck": deck, "from": start, "to": end, "fill": fill}
    if context_days is not None:
        body["context_days"] = context_days
    last_missing = None
    for n in range(max_calls):
        got = once.post_json("/v1/rlvr/packs", body, auth=True)
        if log:
            log(got)
        if got.get("complete"):
            return got
        missing = (got.get("missing") or {}).get("readings")
        # A run the source holds no values for is read again on every call, so
        # a call that leaves as many readings missing ends the loop.
        if fill == 0 or (last_missing is not None and missing >= last_missing):
            raise RlvrHTTPError(202, "pack_incomplete", f"{missing} readings are missing and the last call added none", "/v1/rlvr/packs", got)
        last_missing = missing
        http.sleep(pace_s)
    raise RlvrHTTPError(202, "pack_incomplete", f"still incomplete after {max_calls} calls", "/v1/rlvr/packs")


def download(root: str, dest: Any, *, http: Optional[Http] = None) -> Path:
    """Fetch a pack's six files into `dest` (open route). The note's root must
    be `root`, and each file must match its row; otherwise PackError, and
    nothing is written. `Pack.verify` with the key you pin says who signed."""
    http = http or Http()
    got: Dict[str, bytes] = {}
    for name in (NOTE_FILE, MANIFEST_FILE) + TREE_FILES:
        got[name] = http.request("GET", f"/v1/rlvr/packs/{root}/{name}", accept="*/*").body
    text = got[NOTE_FILE].decode("utf-8")
    rows = _index_rows(text)
    if tuple(r[0] for r in rows) != TREE_FILES:
        raise PackError(f"the note served for {root} does not list a pack's files")
    folded = _b32(tree_root([_leaf(url, off, ln, _b32d(h)) for _, url, off, ln, h in rows]))
    if _front(text, "root") != root or folded != root:
        raise PackError(f"the note served for {root} is of {_front(text, 'root')} (its rows fold to {folded})")
    for name, _, off, ln, h in rows:
        if off != 0 or ln != len(got[name]) or _b32(_blake3(got[name])) != h:
            raise PackError(f"{name}, as served, does not match its row in the note")
    out = Path(dest)
    out.mkdir(parents=True, exist_ok=True)
    for name, body in got.items():
        (out / name).write_bytes(body)
    return out


def check_against_node(
    pack: Pack,
    policy: Callable[[Pack, str], Any],
    *,
    http: Optional[Http] = None,
    limit: Optional[int] = None,
    days: Optional[Sequence[str]] = None,
    pace_s: float = 0.0,
) -> Dict[str, Any]:
    """Score `policy`'s forecasts both ways: in replay episodes on the node
    (one per task day, opened one second before the day's lock, so its bound
    is the pack's) and from the pack alone. Counts the tasks whose rewards
    are equal as floats. The node's answers are read from its signed replay
    reward records. `days` (YYYY-MM-DD) limits it to those task days. Needs
    an account key with the publish scope; the episodes read nothing
    upstream when the node holds the pack's readings."""
    from .env import ReplayEnv

    http = http or Http()
    env = ReplayEnv(pack.tasks[0]["deck"], http=http)
    by_day: Dict[str, List[str]] = defaultdict(list)
    for cid in pack.task_ids(status=None):
        row = pack.by_task[cid]
        if row["status"] != "no_reference" and (days is None or row["day"] in days):
            by_day[row["day"]].append(cid)
    rows: List[Dict[str, Any]] = []
    done = 0
    for day in sorted(by_day):
        if limit is not None and done >= limit:
            break
        cids = by_day[day]
        lock = min(pack.by_task[c]["lock"] for c in cids)
        _, info = env.reset(as_of=_iso(lock - 1))
        opened = {t["cid"] for t in (info["opened"].get("tasks") or [])}
        action = {c: policy(pack, c) for c in cids if c in opened}
        _, _, _, _, step = env.step(action)
        for c in cids:
            mine = pack.reward(c, action[c]) if c in action else None
            body = step["bodies"].get(c) or {}
            node = body.get("reward")
            rows.append(
                {
                    "task": c,
                    "day": day,
                    "forecast": action.get(c),
                    "status_pack": mine.status if mine else None,
                    "status_node": step["status"].get(c),
                    "reward_pack": mine.reward if mine else None,
                    "reward_node": node,
                    "record": next((x.get("cid") for x in step["records"] if json.loads(x.get("body") or "{}").get("task") == c), None),
                    "equal": (mine is not None and mine.reward == node and (mine.status == "void") == (step["status"].get(c) == "void")),
                }
            )
            done += 1
        if pace_s:
            http.sleep(pace_s)
    equal = sum(1 for r in rows if r["equal"])
    with_reward = [r for r in rows if r["reward_node"] is not None]
    return {
        "tasks": len(rows),
        "equal": equal,
        "with_reward": len(with_reward),
        "equal_with_reward": sum(1 for r in with_reward if r["equal"]),
        "max_abs_diff": max((abs(r["reward_pack"] - r["reward_node"]) for r in with_reward if r["reward_pack"] is not None), default=None),
        "rows": rows,
    }


def probe_policy(pack: Pack, cid: str) -> Dict[str, Any]:
    """A fixed forecast from what the task admits: the newest context
    reading, spread by the reference's own spread around its median. It
    exists to exercise the reward, never to forecast well."""
    o = pack.observation(cid)
    ref = pack.reference(cid)
    last = o["context"][-1]["value"] if o["context"] else None
    if ref is None or last is None or ref.kind != "quantiles":
        return "abstain"  # type: ignore[return-value]
    q = list(ref.value)
    mid = q[len(q) // 2]
    return {"quantiles": [last + (x - mid) for x in q]}


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def summarize(pack: Pack, forecasts: Mapping[str, Any], tasks: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """The mean reward of `forecasts` (task cid -> forecast) by `rlvr_mean@2`,
    and the count by status. With `tasks`, each of them counts, and one that
    `forecasts` does not name counts as an abstention. Without it the mean is
    over the forecasts given, and `leaves_out` says how many tasks of the pack
    with an outcome they do not name: compare two models on the same tasks."""
    cids = list(forecasts) if tasks is None else list(dict.fromkeys(tasks))
    by: Dict[str, int] = defaultdict(int)
    rs = []
    for cid in cids:
        s = pack.reward(cid, forecasts.get(cid, "abstain"))
        by[s.status] += 1
        if _finite(s.reward):
            rs.append(s.reward)
    named = set(cids)
    return {
        "by_status": dict(by),
        "mean_reward": (sum(rs) / len(rs)) if rs else None,
        "mean_rule": MEAN_RULE,
        "n": len(rs),
        "leaves_out": sum(1 for c in pack.task_ids() if c not in named),
    }
