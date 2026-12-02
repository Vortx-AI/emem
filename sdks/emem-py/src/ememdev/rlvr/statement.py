"""Check what a node signed about a commit, without the node.

A port of `emem_rlvr::statement`. A node signs a statement when it takes a
reveal (`POST /v1/rlvr/reveal` answers it under `acknowledgement`) and when
a commit resolves with no reward record: unrevealed, late, unopened or void
(`GET /v1/rlvr/result/<task>/<key>` answers it under `statement`). Keep the
object as it came; `verify_statement` checks it against the node's key.

The signed bytes are `blake3("emem.rlvr.statement.v1\\n" || compact JSON)`
of the statement's fields in the order of `FIELDS`, every one present, and
Ed25519 over those 32 bytes.

It says the node said it. It does not say the node was right: the
statement's `entry_hash_b32` and `leaf_index` name the commit in the log,
and `proof.fixed_in_time` checks the anchor a late verdict disputes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from ._common import I64_MAX, I64_MIN, U64_MAX, b32, b32_decode, blake3, check_int

__all__ = [
    "V",
    "STATUSES",
    "FIELDS",
    "StatementVerdict",
    "canonical",
    "digest",
    "verify_statement",
]

V = "emem.rlvr.statement.v1"
DOMAIN = b"emem.rlvr.statement.v1\n"
STATUSES = ("revealed", "unrevealed", "late", "unopened", "void")
FIELDS = (
    "v",
    "node",
    "status",
    "deck",
    "task",
    "key",
    "leaf_index",
    "entry_hash_b32",
    "lock",
    "at",
    "reveal_until",
    "revealed_at",
    "anchored_at",
    "why",
)
_INTS = ("lock", "at")
_OPTIONAL_INTS = ("reveal_until", "revealed_at", "anchored_at")


@dataclass(frozen=True)
class StatementVerdict:
    """`ok` is True only when the signature was checked here and holds."""

    ok: bool
    status: str
    """`holds`, or why it does not: `not_a_statement`, `other_node`,
    `signature_rejected`, or `not_checked` (no `cryptography` here)."""
    why: str
    statement: Optional[Mapping[str, Any]] = None

    def __bool__(self) -> bool:
        return self.ok


def canonical(statement: Mapping[str, Any]) -> bytes:
    """The statement's compact JSON, as the node signed it. Raises
    `ValueError` or `TypeError` on anything that is not a statement."""
    if not isinstance(statement, Mapping) or set(statement) != set(FIELDS):
        raise ValueError("a statement has exactly the fields " + ", ".join(FIELDS))
    for f in FIELDS:
        v = statement[f]
        if f == "leaf_index":
            check_int(v, 0, U64_MAX, f)
        elif f in _INTS:
            check_int(v, I64_MIN, I64_MAX, f)
        elif f in _OPTIONAL_INTS:
            if v is not None:
                check_int(v, I64_MIN, I64_MAX, f)
        elif f == "why":
            if v is not None and not isinstance(v, str):
                raise TypeError("why must be a string or null")
        elif not isinstance(v, str):
            raise TypeError(f"{f} must be a string")
    if statement["v"] != V:
        raise ValueError(f"v must be {V}")
    if statement["status"] not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    ordered = {f: statement[f] for f in FIELDS}
    return json.dumps(ordered, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def digest(statement: Mapping[str, Any]) -> bytes:
    """The 32 bytes the node signs."""
    return blake3(DOMAIN, canonical(statement))


def verify_statement(signed: Mapping[str, Any], node_b32: str) -> StatementVerdict:
    """Whether `node_b32` (the node's Ed25519 key, base32, as
    `/.well-known/emem.json` states it) signed `signed`, an object with
    `statement` and `sig_b32`. Never raises on what it was given. The caller
    names the key: a statement under a key it brings itself proves nothing.
    """
    try:
        statement = signed["statement"]
        d = digest(statement)
        sig = b32_decode(signed["sig_b32"])
        key = b32_decode(node_b32)
        if len(sig) != 64 or len(key) != 32:
            raise ValueError("a signature is 64 bytes and a key is 32")
    except ImportError as e:
        return StatementVerdict(False, "not_checked", str(e))
    except Exception as e:
        return StatementVerdict(False, "not_a_statement", f"{type(e).__name__}: {e}")
    if statement["node"] != b32(key):
        return StatementVerdict(
            False, "other_node", f"the statement is of node {statement['node']}, not {node_b32}", statement
        )
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return StatementVerdict(
            False,
            "not_checked",
            "cryptography is not installed (pip install 'ememdev[signing]'); the signature was not checked",
            statement,
        )
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(sig, d)
    except InvalidSignature:
        return StatementVerdict(
            False, "signature_rejected", "the node's key does not sign these bytes", statement
        )
    except ValueError as e:
        return StatementVerdict(False, "not_a_statement", f"the key is not an Ed25519 key: {e}", statement)
    return StatementVerdict(True, "holds", "the node's key signed this statement", statement)
