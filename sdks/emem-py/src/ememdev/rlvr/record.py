"""Re-derive a node-signed reward record from the bytes it cites.

A port of `recheck` in `crates/emem-api-rest/src/rlvr.rs`, for
`rlvr_reward@1`, `rlvr_reward@2` and `rlvr_reward@3` records. It takes what
`GET /v1/rlvr/result/<task>/<pk8>` serves (the record's body under
`reward.body`, and the proof bundle's task, note, log entry and reveal)
and the canonical CBOR of every fact the record cites, which
`GET /v1/facts/<cid>` serves (`export.fetch_facts`). Every parent must hash
to the id the record cites, the cited reference readings must be exactly the
rule's, and the forecast, outcome, reference forecast, score and reward must
come out as the record says, within 1e-9 relative.

For a satellite deck the cited passes must lie, in order, in the ranges the
rule reads. The rule cannot say how many passes there were, so a pass the
record leaves out does not show here; `Recheck.detail` counts those cited.

It does not check the node's signature over the record (the result route
says whether it holds) or the anchor that fixed the commit in time
(`proof.fixed_in_time` checks the bundle).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

from . import _cbor, _sat
from ._common import b32, blake3
from .baseline import reference as make_reference
from .baseline import shift_years
from .commit import Commit, Sealed, path
from .score import Forecast, recipe, reward
from .task import Reading, Task

__all__ = ["RECIPES", "Recheck", "reference_slots", "recheck", "recheck_result"]

RECIPES = ("rlvr_reward@1", "rlvr_reward@2", "rlvr_reward@3")
TASK_PREFIX = "emem:task:"
LOG_PREFIX = "emem:log:"
REL = 1e-9


@dataclass(frozen=True)
class Recheck:
    holds: bool
    detail: str


def reference_slots(task: Task) -> List[int]:
    """The hours a reference reads: for climatology, the target hour on each
    day within half_width_days of the target's date in each earlier year;
    for persistence, the last whole hour before the lock."""
    r = task.reference
    if r.kind == "climatology":
        c = task.centre()
        h = r.half_width_days
        return [shift_years(c, -k) + d * 86_400 for k in range(1, r.years + 1) for d in range(-h, h + 1)]
    if r.kind == "available_persistence":
        return [((task.lock - r.latency_s - 1) // 3_600) * 3_600]
    return [((task.lock - 1) // 3_600) * 3_600]


def _reference_kind(task: Task) -> Dict[str, Any]:
    r = task.reference
    if r.kind == "climatology":
        return {"kind": "climatology", "years": r.years, "half_width_days": r.half_width_days}
    if r.kind == "available_persistence":
        return {"kind": "available_persistence", "latency_s": r.latency_s}
    return {"kind": "persistence"}


def _close(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= REL * max(abs(a), abs(b), 1.0)
    return a == b


def _differences(want: Any, got: Any, at: str, out: List[str]) -> None:
    """As the node's rule: every key of `want`, numbers within 1e-9
    relative, anything else exactly."""
    if isinstance(want, Mapping):
        for k, x in want.items():
            _differences(x, got.get(k) if isinstance(got, Mapping) else None, f"{at}.{k}", out)
    elif isinstance(want, list) and isinstance(got, list) and len(want) == len(got):
        for i, (x, y) in enumerate(zip(want, got)):
            _differences(x, y, f"{at}[{i}]", out)
    elif not _close(want, got):
        out.append(f"{at}: recomputed {want!r}, the record says {got!r}")


def _reading(task: Task, token: str, raw: Optional[bytes]) -> Any:
    """(valid, value) of a cited fact: its bytes hash to the cid, and it is
    the task's band at its cell, read with the task's pinned reader."""
    cid = token.rsplit(":", 1)[-1]
    if raw is None:
        raise ValueError(f"no bytes for {token}")
    if b32(blake3(raw)) != cid:
        raise ValueError(f"the bytes given for {token} do not hash to its cid")
    f = _cbor.decode(raw)
    if not isinstance(f, dict) or f.get("cell") != task.cell or f.get("band") != task.band:
        raise ValueError(f"{token}: not a reading of the task's band at its cell")
    spec = _sat.spec_for(task.band, task.reader)
    if spec is not None:
        return _pass(spec, token, f)
    slot = f.get("tslot")
    if not isinstance(slot, int):
        raise ValueError(f"{token}: no tslot")
    kind = f.get("kind")
    if kind == "absence":
        return slot * 3_600, None
    if kind != "primary":
        raise ValueError(f"{token} is a {kind} fact, not a reading")
    fn_key = (f.get("derivation") or {}).get("fn_key")
    if fn_key != task.reader:
        raise ValueError(f"{token}: read with {fn_key}, not the task's pinned reader {task.reader}")
    v = f.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{token}: a value that is not a number")
    return slot * 3_600, float(v)


def _pass(spec: "_sat.Spec", token: str, f: Mapping[str, Any]) -> Any:
    """(acquired, value) of a cited satellite pass the deck's filter keeps."""
    fn_key = (f.get("derivation") or {}).get("fn_key")
    if f.get("kind") != "primary":
        raise ValueError(f"{token} is not a pass of {spec.band}")
    if fn_key != spec.reader and fn_key not in spec.also:
        raise ValueError(f"{token}: read with {fn_key}, not the task's pinned reader {spec.reader}")
    v = f.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{token}: a value that is not a number")
    at = _sat.captured(f)
    if at is None:
        raise ValueError(f"{token}: the fact states no acquisition time")
    why = _sat.why_unusable(spec, f)
    if why is not None:
        raise ValueError(f"{token} is not a usable pass: {why}")
    return at, float(v)


def recheck(
    claim: Mapping[str, Any],
    task_cbor: bytes,
    entry_cbor: bytes,
    note: bytes,
    commit: bytes,
    salt: bytes,
    facts: Mapping[str, bytes],
) -> Recheck:
    """Re-derive the record `claim` (its body: fn_key, inputs, cell, band,
    value, ...) from its parents' bytes."""
    try:
        return Recheck(True, _recheck(claim, task_cbor, entry_cbor, note, commit, salt, facts))
    except ValueError as e:
        return Recheck(False, str(e))


def _recheck(claim, task_cbor, entry_cbor, note, commit_bytes, salt, facts) -> str:
    fn_key = claim.get("fn_key")
    if fn_key not in RECIPES:
        raise ValueError(f"a {fn_key} record, not one of {RECIPES}")
    inputs = claim.get("inputs") or []
    if len(inputs) < 3:
        raise ValueError("a reward cites the task, the commit's log leaf and the outcome first")
    t0, l1, o2 = inputs[0], inputs[1], inputs[2]
    if not t0.startswith(TASK_PREFIX):
        raise ValueError(f"{t0} is not a task")
    task_cid = t0[len(TASK_PREFIX):]
    if b32(blake3(task_cbor)) != task_cid:
        raise ValueError("the task's bytes do not hash to the cid the record cites")
    task = Task.from_value(_cbor.decode(task_cbor))
    task.validate()
    if task.cell != claim.get("cell") or task.band != claim.get("band"):
        raise ValueError("the record's cell or band is not the task's")
    if fn_key != recipe(task):
        raise ValueError(f"a {fn_key} record for a task scored by {recipe(task)}")
    if not l1.startswith(LOG_PREFIX) or ":" not in l1[len(LOG_PREFIX):]:
        raise ValueError(f"{l1} is not a log leaf")
    leaf, entry_b32 = l1[len(LOG_PREFIX):].split(":", 1)
    if b32(blake3(entry_cbor)) != entry_b32:
        raise ValueError("the log entry's bytes do not hash to the entry the record cites")
    entry = _cbor.decode(entry_cbor)
    if entry.get("content_blake3") != blake3(note):
        raise ValueError("the note's bytes are not the content its log entry names")
    key = entry.get("attester_pubkey_b32") or ""
    at = entry.get("path") or ""
    sealed = Sealed.parse(note)
    if sealed.task != task_cid:
        raise ValueError("the commit is for another task")
    c = Commit.parse(commit_bytes)
    if len(salt) != 32:
        raise ValueError("the revealed salt is not 32 bytes")
    if not sealed.opens(c, salt):
        raise ValueError("the revealed commit and salt do not open the sealed note")
    if at != path(key.lower()[:8], task.deck, task_cid):
        raise ValueError(f"the note is at {at}, not its key's commit path")
    oslot, ovalue = _reading(task, o2, facts.get(o2.rsplit(":", 1)[-1]))
    outcome = None if ovalue is None else task.resolve([Reading(oslot, ovalue)])
    readings, slots = [], []
    for tok in inputs[3:]:
        slot, value = _reading(task, tok, facts.get(tok.rsplit(":", 1)[-1]))
        slots.append(slot)
        if value is not None:
            readings.append(Reading(slot, value))
    want_slots = reference_slots(task)
    spec = _sat.spec_for(task.band, task.reader)
    if spec is not None:
        inside = _sat.ranges(spec, want_slots)
        if not all(a < b for a, b in zip(slots, slots[1:])) or not all(
            t < task.lock and any(a <= t <= b for a, b in inside) for t in slots
        ):
            raise ValueError(
                f"the record cites {len(slots)} reference passes; not every one lies, in order, in a range the rule reads before the lock"
            )
    elif slots != want_slots:
        raise ValueError(
            f"the record cites {len(slots)} reference readings; the rule reads {len(want_slots)}, at other hours"
        )
    ref = make_reference(task, readings)
    if ref is None:
        raise ValueError("the cited readings make no reference")
    scored = reward(task, c.forecast, ref, outcome)
    want: Dict[str, Any] = {
        "task": task_cid,
        "deck": task.deck,
        "key": key,
        "path": at,
        "content_blake3_b32": b32(blake3(note)),
        "leaf_index": int(leaf),
        "entry_hash_b32": entry_b32,
        "lock": task.lock,
        "forecast": c.forecast.to_value(),
        "track": c.track.value if hasattr(c.track, "value") else c.track,
        "outcome": {"value": outcome, "valid": oslot, "fact_cid": o2.rsplit(":", 1)[-1]},
        "reference": {"rule": _reference_kind(task), "forecast": ref.to_value(), "readings": len(slots)},
        "scored": scored.to_value(),
        "reward": scored.reward,
        "scale": task.scale,
    }
    if task.reward is not None:
        want["reward_rule"] = task.reward.to_value()
    diffs: List[str] = []
    _differences(want, claim.get("value") or {}, "value", diffs)
    if diffs:
        raise ValueError("; ".join(diffs[:4]))
    return (
        f"re-run by {fn_key} from the bytes it cites: outcome {outcome}, the reference from "
        f"{len(slots)} readings, reward {scored.reward}"
    )


def recheck_result(result: Mapping[str, Any], facts: Mapping[str, bytes]) -> Recheck:
    """Re-derive the record a `GET /v1/rlvr/result/<task>/<pk8>` answer
    serves, from its proof bundle and the cited facts' bytes."""
    rw = result.get("reward") or {}
    body = rw.get("body")
    bundle = result.get("proof_bundle") or {}
    commit = bundle.get("commit") or {}
    reveal = commit.get("reveal") or {}
    if not body or not reveal:
        return Recheck(False, "the answer holds no record or no reveal")
    return recheck(
        body,
        bytes.fromhex(bundle["task_cbor_hex"]),
        bytes.fromhex(commit["entry_cbor_hex"]),
        commit["note"].encode("utf-8"),
        bytes.fromhex(reveal["commit_hex"]),
        bytes.fromhex(reveal["salt_hex"]),
        facts,
    )
