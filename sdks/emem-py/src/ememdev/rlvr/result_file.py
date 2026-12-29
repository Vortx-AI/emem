"""The proof inside a result a person saved from the RLVR page or from
`GET /v1/rlvr/result/<task>/<key>`, public or private.

Such a file holds everything the time proof needs: the task, the logged
entry, the inclusion proof and the authority's token. `open_result` finds
them, and first checks that they are about one forecast: the task's bytes
make the task's cid, the entry holds this commitment, and the reveal opens
it. `ememdev rlvr verify-proof RESULT.json` then checks the time.

It does not check who wrote the entry, or the reward: a reward record is
checked with `/verify`, or `statement.verify_statement` for a statement.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

from . import _cbor
from ._common import b32, b32_decode, blake3
from ._translog import leaf_hash, verify_inclusion
from .commit import Commit, CommitError, Sealed, seal
from .task import Task

__all__ = ["ResultFile", "ResultFileError", "holds_proof", "open_result"]

_PRIVATE_DOMAIN = b"emem.rlvr.private.v1\n"
_PRIVATE_KIND = "emem.salted_commitment.v1"
_BATCH_KIND = "emem.salted_commitment_batch.v1"
_BATCH_LEAVES = 65_536
_BATCH_DEPTH = 16


class ResultFileError(ValueError):
    """The file holds no proof yet, or its parts are not about one forecast."""


@dataclass(frozen=True)
class ResultFile:
    task: Task
    time_proof: Mapping[str, Any]
    response: bytes
    """The authority's TimeStampResp."""
    forecast: Optional[Any]
    """The revealed forecast, in the wire form. None before the reveal."""
    says: List[str]
    """What was checked, in words."""


def _bundle(v: Any) -> Optional[Mapping[str, Any]]:
    if not isinstance(v, Mapping):
        return None
    for b in (v.get("proof_bundle"), v.get("proof"), v):
        if isinstance(b, Mapping) and "task_cbor_hex" in b:
            return b
    return None


def holds_proof(v: Any) -> bool:
    """Whether this JSON is a result, or the proof a result holds, rather
    than the bare time proof."""
    return _bundle(v) is not None or (isinstance(v, Mapping) and ("proof_bundle" in v or "deck_name" in v))


def open_result(v: Any) -> ResultFile:
    """Find the proof in a saved result and check that its parts fit."""
    b = _bundle(v)
    if b is None:
        raise ResultFileError("this result holds no proof yet: save it again after the lock")
    if not b.get("time_proof") or not (b.get("anchor") or {}).get("response_b64"):
        why = b.get("late_because") or "no authority's time is in it yet"
        raise ResultFileError(f"this result holds no time proof: {why}")
    try:
        return _open(b)
    except CommitError as e:
        raise ResultFileError(f"the reveal does not read: {e}") from e
    except (KeyError, TypeError, AttributeError, binascii.Error, UnicodeError, IndexError) as e:
        raise ResultFileError(f"the proof lacks a part or does not read: {type(e).__name__} {e}") from e


def _need(ok: bool, why: str) -> None:
    if not ok:
        raise ResultFileError(why)


def _open(b: Mapping[str, Any]) -> ResultFile:
    raw = bytes.fromhex(b["task_cbor_hex"])
    task = Task.from_value(_cbor.decode(raw))
    cid = b32(blake3(raw))
    _need(task.cid() == cid, "the task's bytes are not the canonical bytes of the task they hold")
    private = "commitment_hex" in b
    entry_hex = b["entry_cbor_hex"] if private else b["commit"]["entry_cbor_hex"]
    entry = bytes.fromhex(entry_hex)
    _need(
        b32(blake3(entry)) == b["time_proof"]["entry_hash_b32"],
        "the logged entry is not the one the time proof is about",
    )
    fields = _cbor.decode(entry)
    if private:
        opened = _private(b, cid, fields)
    else:
        opened = _public(b, cid, fields)
    says = [f"the logged entry holds the commitment to task {cid}"]
    if opened is None:
        says.append("the forecast is not revealed in this file, so the proof is about a sealed one")
    else:
        says.append("the reveal opens the commitment, and gives the forecast below")
    return ResultFile(
        task,
        b["time_proof"],
        base64.b64decode(b["anchor"]["response_b64"], validate=True),
        None if opened is None else opened.forecast.to_value(),
        says,
    )


def _public(b: Mapping[str, Any], cid: str, entry: Mapping[str, Any]) -> Optional[Commit]:
    note = b["commit"]["note"]
    _need(entry["content_blake3"] == blake3(note.encode("utf-8")), "the logged entry is not for this note")
    got = b["commit"].get("reveal") or {}
    if not got.get("commit_hex"):
        _need(Sealed.parse(note).task == cid, "the sealed note names another task")
        return None
    c = Commit.parse(bytes.fromhex(got["commit_hex"]))
    _need(c.task == cid, "the revealed forecast is for another task")
    _need(Sealed.parse(note).opens(c, bytes.fromhex(got["salt_hex"])), "the reveal does not open the sealed note")
    return c


def entry_holds(proof: Mapping[str, Any], entry: Mapping[str, Any], commitment: bytes) -> bool:
    """Whether the decoded log entry of a private proof holds `commitment`: as
    the root of the batch it was logged in, or, for a forecast from before the
    batches, by itself. The size of a batch is fixed, so any other size, index
    or length of path is refused."""
    if entry.get("kind") != _BATCH_KIND:
        return entry == {"kind": _PRIVATE_KIND, "commitment": commitment}
    at = proof["batch"]
    index, root = at["index"], entry.get("root")
    try:
        path = [b32_decode(h) for h in at["path_b32"]]
    except ValueError:
        return False
    return (
        entry == {"kind": _BATCH_KIND, "root": root}
        and isinstance(root, bytes)
        and b32(root) == at["root_b32"]
        and at["size"] == _BATCH_LEAVES
        and type(index) is int
        and 0 <= index < _BATCH_LEAVES
        and len(path) == _BATCH_DEPTH
        and all(len(h) == 32 for h in path)
        and verify_inclusion(leaf_hash(commitment), index, _BATCH_LEAVES, path, root)
    )


def _private(b: Mapping[str, Any], cid: str, entry: Mapping[str, Any]) -> Optional[Commit]:
    r = b["record"]
    record = {k: r[k] for k in ("v", "deck", "task", "key", "seal")}
    _need(record["task"] == cid, "the record names another task")
    made = blake3(_PRIVATE_DOMAIN, bytes.fromhex(b["salt_hex"]), _cbor.encode(record))
    _need(made.hex() == b["commitment_hex"], "the record and its salt do not make the commitment")
    _need(entry_holds(b, entry, made), "the logged entry is not for this commitment")
    got = b.get("reveal") or {}
    if not got.get("commit_hex"):
        return None
    c = Commit.parse(bytes.fromhex(got["commit_hex"]))
    _need(c.task == cid, "the revealed forecast is for another task")
    _need(b32(seal(c, bytes.fromhex(got["salt_hex"]))) == record["seal"], "the reveal does not open the record's seal")
    return c
