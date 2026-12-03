"""A time proof: an entry was in the log by an outside authority's clock.

A port of `crates/emem-rlvr/src/proof.rs`. Three checks, each against
bytes a third party can fetch:

1. the entry is at `leaf_index` in a head (an inclusion proof);
2. an anchored head is a prefix of that head (a consistency proof), and the
   entry's index is below the anchored size;
3. an RFC 3161 token stamps the anchored head's `anchor.message`.

The token's genTime is then a time by which the entry existed. As in Rust,
`existed_by` and `fixed_in_time` do not check the authority's signature on
the token: `ememdev.rlvr.tsa.verify_token` does, against a CA file you pass.
Without that check, anyone could have made the token.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from typing import Any, List, Mapping, Optional, Sequence

from . import anchor
from ._common import RustError, b32, b32_decode, u64, variant
from ._translog import leaf_hash, verify_consistency, verify_inclusion
from .anchor import AnchorError, Token
from .task import Task

__all__ = ["TimeProof", "ProofError", "existed_by", "fixed_in_time"]

# What an anchor's fields are in versions 1 and 2 of the anchored text.
_ANCHOR_FIELDS = {"anchor_size", "anchor_root_b32", "anchor_sha256_root_b64", "anchor_origin"}


def _newer_sdk(what: str) -> str:
    from .. import __version__

    return (
        f"{what} is of an anchor version this SDK (ememdev {__version__}) does not read. It reads "
        "emem.anchor.v1 and emem.anchor.v2 (v2 needs ememdev 2.5.0 or later). For a later "
        "version, install a newer ememdev"
    )


def _h32(v: Any, what: str) -> bytes:
    b = bytes(v)
    if len(b) != 32:
        raise ValueError(f"{what} is 32 bytes, not {len(b)}")
    return b


@dataclass(frozen=True)
class TimeProof:
    """What a verifier needs to show an entry existed by an anchor's time."""

    log_pubkey_b32: str
    """The log's key, as the anchored message names it."""
    entry_hash: bytes
    """The entry's hash (blake3 of the logged attestation's CBOR)."""
    leaf_index: int
    head_size: int
    """The head the inclusion proof is against."""
    head_root: bytes
    inclusion: Sequence[bytes]
    anchor_size: int
    """The anchored head, and the consistency proof from it to the head."""
    anchor_root: bytes
    consistency: Sequence[bytes]
    token: Token = field(repr=False)
    """The authority's token over the anchored head."""
    anchor_sha256_root: Optional[bytes] = None
    """For an `emem.anchor.v2` anchor: the SHA-256 twin's root at anchor_size."""
    anchor_origin: Optional[str] = None
    """For an `emem.anchor.v2` anchor: the twin's checkpoint origin."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_hash", _h32(self.entry_hash, "entry_hash"))
        object.__setattr__(self, "head_root", _h32(self.head_root, "head_root"))
        object.__setattr__(self, "anchor_root", _h32(self.anchor_root, "anchor_root"))
        object.__setattr__(self, "inclusion", tuple(_h32(h, "an inclusion node") for h in self.inclusion))
        object.__setattr__(self, "consistency", tuple(_h32(h, "a consistency node") for h in self.consistency))
        for name in ("leaf_index", "head_size", "anchor_size"):
            object.__setattr__(self, name, u64(getattr(self, name), name))
        if not isinstance(self.token, Token):
            raise TypeError("token must be an anchor.Token (from parse_response)")
        if (self.anchor_sha256_root is None) != (self.anchor_origin is None):
            raise ValueError("a version 2 anchor names both the SHA-256 root and the origin")
        if self.anchor_sha256_root is not None:
            object.__setattr__(
                self, "anchor_sha256_root", _h32(self.anchor_sha256_root, "anchor_sha256_root")
            )

    @classmethod
    def from_json(cls, proof: Any, token: Token) -> "TimeProof":
        """Build a proof from the JSON emem.dev's log routes give (the shape
        of `tests/vectors/rlvr/proof-12345.json`) and a parsed token."""
        if isinstance(proof, (bytes, bytearray, str)):
            proof = json.loads(proof)
        if not isinstance(proof, Mapping):
            raise ValueError("a time proof is a JSON object")
        unknown = sorted(k for k in proof if k.startswith("anchor_") and k not in _ANCHOR_FIELDS)
        if unknown:
            raise ValueError(_newer_sdk(f"a proof with the field {unknown[0]}"))

        def nodes(key: str) -> List[bytes]:
            v = proof[key]
            if not isinstance(v, list):
                raise ValueError(f"{key} is a list of base32 hashes")
            return [b32_decode(s) for s in v]

        return cls(
            log_pubkey_b32=str(proof["log_pubkey_b32"]),
            entry_hash=b32_decode(proof["entry_hash_b32"]),
            leaf_index=proof["leaf_index"],
            head_size=proof["head_size"],
            head_root=b32_decode(proof["head_root_b32"]),
            inclusion=nodes("inclusion_b32"),
            anchor_size=proof["anchor_size"],
            anchor_root=b32_decode(proof["anchor_root_b32"]),
            consistency=nodes("consistency_b32"),
            token=token,
            anchor_sha256_root=(
                base64.b64decode(proof["anchor_sha256_root_b64"], validate=True)
                if proof.get("anchor_sha256_root_b64") is not None
                else None
            ),
            anchor_origin=proof.get("anchor_origin"),
        )

    def anchored_message(self) -> bytes:
        """The bytes the token must stamp: `anchor.message` of the anchored
        head, or `anchor.message_v2` when the anchor names the SHA-256 twin.
        `openssl ts -verify -data` takes this file."""
        if self.anchor_sha256_root is not None and self.anchor_origin is not None:
            return anchor.message_v2(
                self.log_pubkey_b32,
                self.anchor_size,
                b32(self.anchor_root),
                self.anchor_sha256_root,
                self.anchor_origin,
            ).encode("utf-8")
        return anchor.message(self.log_pubkey_b32, self.anchor_size, b32(self.anchor_root)).encode("utf-8")


class ProofError(RustError, ValueError):
    """The broken link of a time proof. Each case is a subclass named as the
    Rust `ProofError` variant."""

    AfterAnchor: type
    Inclusion: type
    Consistency: type
    Anchor: type
    Late: type


@variant(ProofError)
class _AfterAnchor(ProofError):
    def __init__(self, index: int, size: int) -> None:
        super().__init__(
            f"leaf {index} is not below the anchored size {size}, so the anchor does not cover it"
        )
        self.index, self.size = index, size


@variant(ProofError)
class _Inclusion(ProofError):
    def __init__(self) -> None:
        super().__init__("the inclusion proof does not reach the head's root")


@variant(ProofError)
class _Consistency(ProofError):
    def __init__(self) -> None:
        super().__init__("the anchored head is not a prefix of the head")


@variant(ProofError)
class _Anchor(ProofError):
    def __init__(self, error: AnchorError) -> None:
        super().__init__(f"the token: {error}")
        self.error = error


@variant(ProofError)
class _Late(ProofError):
    def __init__(self, anchored: int, lock: int) -> None:
        super().__init__(f"anchored at {anchored}, not before the task's lock {lock}")
        self.anchored, self.lock = anchored, lock


def existed_by(p: TimeProof) -> int:
    """The time by which the entry existed, by the authority's clock, in
    Unix seconds. Raises the ProofError case of the first broken link."""
    if p.leaf_index >= p.anchor_size:
        raise ProofError.AfterAnchor(p.leaf_index, p.anchor_size)
    leaf = leaf_hash(p.entry_hash)
    if not verify_inclusion(leaf, p.leaf_index, p.head_size, p.inclusion, p.head_root):
        raise ProofError.Inclusion()
    if not verify_consistency(p.anchor_size, p.anchor_root, p.head_size, p.head_root, p.consistency):
        raise ProofError.Consistency()
    try:
        anchor.check(p.token, anchor.imprint(p.anchored_message()), None)
    except AnchorError as e:
        raise ProofError.Anchor(e) from e
    return p.token.gen_time_unix


def fixed_in_time(task: Task, p: TimeProof) -> int:
    """`existed_by`, then the task's lock: the commit was fixed in time only
    if the authority's time is strictly before the lock. Returns that time.

    The authority's signature is not checked here (see the module text)."""
    anchored = existed_by(p)
    if not task.in_time(anchored):
        raise ProofError.Late(anchored, task.lock)
    return anchored
