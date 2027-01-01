"""Check a receipt, and the facts printed beside it, in this process.

Why this module exists
----------------------
`POST /v1/verify_receipt` asks emem.dev whether emem.dev's own signature is
good. That is useful and it is not verification: a caller who wants to know
that the responder is honest has just asked the responder. The argument of
the protocol is that you do not have to.

Two checks, and they are not the same
-------------------------------------
`verify_receipt_offline(receipt)` checks the SIGNATURE. It rebuilds the
canonical preimage under the rule the receipt's own `preimage_version` names,
hashes it with blake3, and checks the ed25519 signature against the key you
trust (`expected_key`; emem.dev's key by default). The signature covers the
request id, the time served, the primitive, the cells and the fact ids. It
does not cover the values printed beside the receipt: change a printed 0.42
to 9999 and the receipt still passes, as it should.

`verify_facts(response, signed_bytes)` checks the VALUES. A fact id is the
blake3 hash of the fact's signed bytes. So it takes those bytes, hashes them,
and compares the id, value, unit, band, cell and time with what the response
prints. Get the bytes from `GET /v1/facts/<id>` with
`Accept: application/cbor`, or let `Client.verify_facts(response)` get them.
Who hands you the bytes does not matter, because they must hash to the id.

Neither function uses the network, and neither raises: each returns a verdict
that says what was checked and what was not.

    from ememdev.verify import verify_facts, verify_receipt_offline

    v = verify_facts(response, signed_bytes)     # {fact id: bytes}
    if not v.ok:
        raise RuntimeError(v.why)

The key
-------
A receipt names its own signer, so a check against that name alone proves
nothing about WHO signed: anybody can sign with a fresh key and name it. The
default is `EMEM_DEV_KEY`, the key emem.dev publishes in
`https://emem.dev/.well-known/emem.json`. For another node, pass that node's
key as `expected_key`.

The self-test is not optional
-----------------------------
`self_test()` replays vectors emitted by the Rust signer, and no function
here returns a pass when it fails. A drifted encoder can only compute a wrong
digest, and a wrong digest reads as a forged receipt against one that is
perfectly sound. To tell a caller that genuine data was tampered with is a
worse failure than to decline to check it.

The TypeScript client carries the same checks, and both run the cases in
`tests/vectors/verify/`.
"""

from __future__ import annotations

import base64
import json
import math
import re
import struct
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence, Union

__all__ = [
    "EMEM_DEV_KEY",
    "Verdict",
    "FactCheck",
    "FactsVerdict",
    "verify_receipt_offline",
    "verify_facts",
    "fact_ids",
    "self_test",
    "CRYPTO_AVAILABLE",
]

#: emem.dev's responder key, as https://emem.dev/.well-known/emem.json
#: publishes it (`responder.pubkey_b32`). tools/verifiers/ pins the same one.
EMEM_DEV_KEY = "777er3yihgifqmv5hmc2wwmyszgddzderzhsx6rex4yoakwomvka"

try:  # the `signing` extra; absent in a bare install
    import blake3 as _blake3_mod
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    CRYPTO_AVAILABLE = True
except Exception:  # pragma: no cover - exercised by installs without the extra
    CRYPTO_AVAILABLE = False


def _b3(data: bytes) -> bytes:
    return _blake3_mod.blake3(data).digest()


def _hex(b: bytes) -> str:
    return b.hex()


def _b32decode(s: str) -> bytes:
    s = s.strip().rstrip("=").upper()
    return base64.b32decode(s + "=" * ((8 - len(s) % 8) % 8))


def _b32(b: bytes) -> str:
    return base64.b32encode(b).decode("ascii").rstrip("=").lower()


# ---------------------------------------------------------------- CBOR bits
# Only the four shapes a preimage needs, reproducing ciborium's canonical
# output: definite-length text, unsigned ints in shortest form, a definite
# array of text, and a definite map of string->string in a given key order.


def _cbor_head(major: int, n: int, out: bytearray) -> None:
    if n < 24:
        out.append((major << 5) | n)
    elif n < 0x100:
        out.append((major << 5) | 24)
        out.append(n)
    elif n < 0x10000:
        out.append((major << 5) | 25)
        out += n.to_bytes(2, "big")
    elif n < 0x100000000:
        out.append((major << 5) | 26)
        out += n.to_bytes(4, "big")
    else:
        out.append((major << 5) | 27)
        out += n.to_bytes(8, "big")


def _cbor_text(s: str, out: bytearray) -> None:
    b = s.encode()
    _cbor_head(3, len(b), out)
    out += b


def _cbor_uint(n: int, out: bytearray) -> None:
    _cbor_head(0, int(n), out)


def _cbor_array_text(items: Sequence[str], out: bytearray) -> None:
    _cbor_head(4, len(items), out)
    for s in items:
        _cbor_text(s, out)


def _cbor_map_str(pairs: Sequence[tuple], out: bytearray) -> None:
    _cbor_head(5, len(pairs), out)
    for k, v in pairs:
        _cbor_text(k, out)
        _cbor_text(v, out)


# ------------------------------------------------------- v1 segment layout
# Tags mirror emem-attest::receipt_tag / merkle_tag. Order is load-bearing:
# FIELD and MERKLE are appended AFTER fact_cids so a receipt without them
# hashes identically to one signed before those tags existed.

_RT = dict(
    REQUEST_ID=1, SERVED_AT=2, SCOPE=3, AS_OF=4, EDGES=5, MANIFEST=6,
    PRIMITIVE=7, CELLS=8, FACT_CIDS=9, FIELD=10, MERKLE=11,
)
_MT = dict(ROOT=1, LEAF_INDEX=2, PATH=3, RULE_VERSION=4, ABSENT=5)
_DOMAIN = b"emem.preimage.v1\x00"


def _u32le(n: int, out: bytearray) -> None:
    out += int(n).to_bytes(4, "little")


def _seg(tag: int, s: str, out: bytearray) -> None:
    b = s.encode()
    out.append(tag)
    _u32le(len(b), out)
    out += b


def _seg_list(tag: int, items: Sequence[str], out: bytearray) -> None:
    out.append(tag)
    _u32le(len(items), out)
    for s in items:
        b = s.encode()
        _u32le(len(b), out)
        out += b


def _seg_bytes(tag: int, data: bytes, out: bytearray) -> None:
    out.append(tag)
    _u32le(len(data), out)
    out += data


def _start(kind: str) -> bytearray:
    out = bytearray(_DOMAIN)
    d = kind.encode()
    _u32le(len(d), out)
    out += d
    return out


def _bytes_of(v: Any) -> bytes:
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, list):
        # bytes() refuses anything outside 0..255. Masking it instead would
        # accept a printed octet that differs from the signed one.
        if any(isinstance(x, bool) or not isinstance(x, int) for x in v):
            raise ValueError("a byte array holds something that is not an octet")
        return bytes(v)
    if isinstance(v, str):
        if len(v) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", v):
            return bytes.fromhex(v)
        return _b32decode(v)
    return b""


# ------------------------------------------------------------ sub-digests


def _manifest_hex(r: Mapping[str, Any]) -> str | None:
    sv = r.get("source_versions") or {}
    keys = sorted(sv)
    if not keys:
        return None
    out = bytearray()
    _cbor_map_str([(k, str(sv[k])) for k in keys], out)
    return _hex(_b3(bytes(out)))


def _edges_hex(r: Mapping[str, Any]) -> str | None:
    eds = sorted(str(x) for x in (r.get("edge_cids") or []))
    if not eds:
        return None
    out = bytearray()
    _cbor_array_text(eds, out)
    return _hex(_b3(bytes(out)))


def _scope_hex(r: Mapping[str, Any]) -> str | None:
    sc = r.get("scope")
    if not sc:
        return None
    pairs = [(k, str(sc[k])) for k in ("user_id", "agent_id", "run_id", "org_id")
             if sc.get(k) is not None]
    if not pairs:
        return None
    out = bytearray()
    _cbor_map_str(pairs, out)
    return _hex(_b3(bytes(out)))


def _as_of_hex(r: Mapping[str, Any]) -> str | None:
    a = r.get("as_of")
    if not a:
        return None
    n = (a.get("valid_time") is not None) + (a.get("transaction_time") is not None)
    if n == 0:
        return None
    out = bytearray()
    _cbor_head(5, n, out)
    if a.get("valid_time") is not None:
        _cbor_text("valid_time", out)
        _cbor_uint(a["valid_time"], out)
    if a.get("transaction_time") is not None:
        _cbor_text("transaction_time", out)
        _cbor_text(str(a["transaction_time"]), out)
    return _hex(_b3(bytes(out)))


def _field_hex(r: Mapping[str, Any]) -> str | None:
    f = r.get("field")
    if not f:
        return None
    out = _start("field")
    _seg(1, f.get("aoi_cid") or "", out)
    _seg(2, f.get("derivation_cid") or "", out)
    return _hex(_b3(bytes(out)))


def _merkle_binding_v2_hex(r: Mapping[str, Any]) -> str:
    out = _start("merkle")
    p = r.get("merkle_proof")
    if not p:
        # An explicit absence marker, not a skipped segment. If absence were
        # encoded by omission, stripping a proof would produce the same digest
        # as a receipt that never had one, and stripping would stay invisible.
        _seg_bytes(_MT["ABSENT"], b"", out)
    else:
        _seg_bytes(_MT["ROOT"], _bytes_of(p.get("root")), out)
        _seg_bytes(_MT["LEAF_INDEX"], int(p.get("leaf_index") or 0).to_bytes(4, "little"), out)
        path = b"".join(_bytes_of(h) for h in (p.get("path") or []))
        _seg_bytes(_MT["PATH"], path, out)
        _seg_bytes(_MT["RULE_VERSION"], bytes([int(p.get("version") or 0)]), out)
    return _hex(_b3(bytes(out)))


def _preimage_v1(r: Mapping[str, Any]) -> bytes:
    out = _start("receipt")
    _seg(_RT["REQUEST_ID"], r.get("request_id") or "", out)
    _seg(_RT["SERVED_AT"], r.get("served_at") or "", out)
    for tag, h in (
        (_RT["SCOPE"], _scope_hex(r)),
        (_RT["AS_OF"], _as_of_hex(r)),
        (_RT["EDGES"], _edges_hex(r)),
        (_RT["MANIFEST"], _manifest_hex(r)),
    ):
        if h:
            _seg(tag, h, out)
    _seg(_RT["PRIMITIVE"], r.get("primitive") or "", out)
    _seg_list(_RT["CELLS"], [str(c) for c in (r.get("cells") or [])], out)
    _seg_list(_RT["FACT_CIDS"], [str(c) for c in (r.get("fact_cids") or [])], out)
    fh = _field_hex(r)
    if fh:
        _seg(_RT["FIELD"], fh, out)
    if int(r.get("preimage_version") or 0) >= 2:
        _seg(_RT["MERKLE"], _merkle_binding_v2_hex(r), out)
    return bytes(out)


def _preimage_v0(r: Mapping[str, Any]) -> bytes:
    parts: list[bytes] = []
    parts.append((r.get("request_id") or "").encode())
    parts.append(b"|")
    parts.append((r.get("served_at") or "").encode())
    parts.append(b"|")
    for h in (_scope_hex(r), _as_of_hex(r), _edges_hex(r), _manifest_hex(r)):
        if h:
            parts.append(h.encode())
            parts.append(b"|")
    parts.append((r.get("primitive") or "").encode())
    parts.append(b"|")
    for c in (r.get("cells") or []):
        parts.append(str(c).encode())
        parts.append(b",")
    parts.append(b"|")
    for c in (r.get("fact_cids") or []):
        parts.append(str(c).encode())
        parts.append(b",")
    return b"".join(parts)


def _preimage(r: Mapping[str, Any]) -> bytes:
    return _preimage_v1(r) if int(r.get("preimage_version") or 0) >= 1 else _preimage_v0(r)


def _sig_bytes(r: Mapping[str, Any]) -> bytes | None:
    for key in ("signature", "sig_b32", "signature_b32"):
        v = r.get(key)
        if v is None:
            continue
        b = _bytes_of(v)
        if b:
            return b
    return None


def _named_key(r: Mapping[str, Any]) -> bytes | None:
    """The key the receipt names. It is written twice, and both must agree."""
    keys = []
    if r.get("responder_pubkey_b32"):
        keys.append(_b32decode(r["responder_pubkey_b32"]))
    if r.get("responder"):
        keys.append(_bytes_of(r["responder"]))
    if not keys:
        return None
    if any(k != keys[0] for k in keys):
        raise ValueError("the responder key of the receipt is not consistent")
    return keys[0]


# ---------------------------------------------------------------- the shape
# The preimage is built from the receipt's JSON. A list where a string
# belongs, or null in a list of ids, must not be coerced into something that
# hashes: that would let the receipt a person reads differ from the one signed.


def _shape_error(r: Mapping[str, Any]) -> str | None:
    def text(v: Any) -> bool:
        return v is None or isinstance(v, str)

    def texts(v: Any) -> bool:
        return v is None or (isinstance(v, list) and all(isinstance(x, str) for x in v))

    def whole(v: Any, top: int) -> bool:
        return v is None or (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= top)

    for k in ("request_id", "served_at", "primitive", "responder_pubkey_b32"):
        if not text(r.get(k)):
            return f"{k} is not text"
    for k in ("cells", "fact_cids", "edge_cids"):
        if not texts(r.get(k)):
            return f"{k} is not a list of text"
    if not whole(r.get("preimage_version"), 0xFFFF):
        return "preimage_version is not a number"
    for k in ("source_versions", "scope", "as_of", "field", "merkle_proof"):
        if r.get(k) is not None and not isinstance(r[k], Mapping):
            return f"{k} is not an object"
    for k in ("source_versions", "scope", "field"):
        if not all(isinstance(n, str) and text(v) for n, v in (r.get(k) or {}).items()):
            return f"{k} holds something that is not text"
    if any(v is None for v in (r.get("source_versions") or {}).values()):
        return "source_versions holds something that is not text"
    a = r.get("as_of") or {}
    if not whole(a.get("valid_time"), 2**64 - 1) or not text(a.get("transaction_time")):
        return "as_of is not a time"
    p = r.get("merkle_proof") or {}
    if not whole(p.get("leaf_index"), 2**32 - 1) or not whole(p.get("version"), 255):
        return "merkle_proof has a number out of range"
    if p.get("path") is not None and not isinstance(p["path"], list):
        return "merkle_proof.path is not a list"
    if int(r.get("preimage_version") or 0) == 0:
        # The old rule joins its parts with "|" and ",", so a part that holds
        # one of them could be read as two.
        parts = [r.get("request_id"), r.get("served_at"), r.get("primitive")]
        parts += (r.get("cells") or []) + (r.get("fact_cids") or [])
        if any("|" in (x or "") or "," in (x or "") for x in parts):
            return "a field holds a separator of the old preimage rule"
    return None


# ------------------------------------------------------------- self-test
# Ground truth emitted by the Rust signer. Identical to the vectors the
# browser verifier replays; if these move, both must move together.

_VECTORS = {
    "manifest": "de14467c03ed214d08ad536ba2923fed93dfd1d2af63c74d1b08131b00ea3915",
    "edges": "5a27c406ddc3b90b10c07edd1c0902a4901ede4c0efc48d6d792c92f85d8cca6",
    "scope": "6306e69a1f2e0df252a01f76785440c4f3d0704b3872a01bda85446256e8d45c",
    "as_of": "89593e75f23de38f21e520b65c8b86a032cd83f48335bbf95cb7b2b7debbc994",
}


def self_test() -> bool:
    """Do these encoders still agree with the Rust signer?"""
    if not CRYPTO_AVAILABLE:
        return False
    try:
        checks = (
            _manifest_hex({"source_versions": {"bands_cid": "bbb", "registry_cid": "rrr",
                                               "schema_cid": "sss", "sources_cid": "ooo"}})
            == _VECTORS["manifest"],
            _edges_hex({"edge_cids": ["e2", "e1"]}) == _VECTORS["edges"],
            _scope_hex({"scope": {"user_id": "u1", "run_id": "r9"}}) == _VECTORS["scope"],
            _as_of_hex({"as_of": {"valid_time": 1767225600,
                                  "transaction_time": "2026-05-29T00:00:00Z"}})
            == _VECTORS["as_of"],
        )
        return all(checks)
    except Exception:
        return False


_RECEIPT_CHECKED = (
    "the signature, by the key you trust",
    "the request id, the time served, the primitive, the cells and the fact ids",
)
_RECEIPT_NOT_CHECKED = (
    "the values, units, dates and other text printed beside the receipt: use verify_facts",
    "that the log holds the facts",
    "that a reading is right: a signature says who, not that it is true",
)
_FACTS_NOT_CHECKED = (
    "which reading is marked current, ages, band descriptions, answers in prose, and other text beside the facts",
    "that the facts answer the question you asked",
    "that the log holds the facts",
    "that a reading is right: a signature says who, not that it is true",
)


@dataclass(frozen=True)
class Verdict:
    """The result of checking a receipt, and never a claim that checking happened.

    `ok` is about the signature only. `values_checked` is always False here:
    the values printed beside a receipt are the business of `verify_facts`.
    """

    ok: bool
    state: str
    why: str
    digest_hex: str | None = None
    signer_b32: str | None = None
    preimage_version: int | None = None
    checked: tuple[str, ...] = ()
    not_checked: tuple[str, ...] = ("anything",)
    values_checked: bool = False

    def __bool__(self) -> bool:
        return self.ok


@dataclass(frozen=True)
class FactCheck:
    """One printed fact against its signed bytes.

    `differs` maps a field to `(printed, signed)`. `signed` holds the signed
    cell, band, tslot, value and unit when the bytes were read: use those
    when a check fails.
    """

    ok: bool
    state: str
    why: str
    where: str
    fact_cid: str | None = None
    compared: tuple[str, ...] = ()
    differs: Mapping[str, tuple[Any, Any]] | None = None
    signed: Mapping[str, Any] | None = None

    def __bool__(self) -> bool:
        return self.ok


@dataclass(frozen=True)
class FactsVerdict:
    """The result of checking a whole response: its receipts and its facts."""

    ok: bool
    state: str
    why: str
    receipts: tuple[Verdict, ...] = ()
    facts: tuple[FactCheck, ...] = ()
    checked: tuple[str, ...] = ()
    not_checked: tuple[str, ...] = ("anything",)
    values_checked: bool = False

    def __bool__(self) -> bool:
        return self.ok


def _blocked() -> tuple[str, str] | None:
    if not CRYPTO_AVAILABLE:
        return ("crypto_unavailable",
                "install the signing extra (pip install 'ememdev[signing]') "
                "to verify locally; nothing was checked")
    if not self_test():
        return ("self_test_failed",
                "these encoders disagree with the vectors the Rust signer "
                "emitted, so any digest computed here would be wrong. "
                "Nothing was checked.")
    return None


def verify_receipt_offline(
    receipt: Mapping[str, Any], expected_key: str | None = None
) -> Verdict:
    """Check a receipt's signature in this process. Never raises; no network.

    `expected_key` is the base32 key the receipt must be signed by. Without
    it, the key is emem.dev's (`EMEM_DEV_KEY`). A receipt that another key
    signed is refused with state `foreign_key`, whatever name it carries.

    `ok` is True only when this code rebuilt the digest and ed25519 accepted
    the signature over it by that key. It does NOT cover the values printed
    beside the receipt: `verify_facts` checks those. Every other outcome
    names itself, so a caller can never render a pass for a state where no
    cryptography ran.
    """
    stop = _blocked()
    if stop:
        return Verdict(False, *stop)
    if not isinstance(receipt, Mapping):
        return Verdict(False, "no_receipt", "no receipt to check")
    try:
        want = _b32decode(EMEM_DEV_KEY if expected_key is None else expected_key)
        if len(want) != 32:
            raise ValueError("wrong length")
    except Exception:
        return Verdict(False, "bad_expected_key",
                       "expected_key is not a base32 ed25519 public key. Nothing was checked.")
    try:
        wrong = _shape_error(receipt)
        if wrong:
            return Verdict(False, "malformed", f"this is not a receipt emem signs: {wrong}")
        version = int(receipt.get("preimage_version") or 0)
        if version > 2:
            return Verdict(False, "unsupported_version",
                           f"the receipt uses preimage rule {version}, which this version of "
                           "ememdev does not know. Upgrade it. Nothing was checked.",
                           preimage_version=version)
        sig = _sig_bytes(receipt)
        named = _named_key(receipt)
        if not sig or not named:
            return Verdict(False, "incomplete",
                           "the receipt carries no signature or no responder key")
        digest = _b3(_preimage(receipt))
        seen = (_hex(digest), _b32(named), version)
        if named != want:
            return Verdict(False, "foreign_key",
                           f"the receipt says {_b32(named)} signed it, and the key you trust is "
                           f"{_b32(want)}. Anybody can sign with a key of their own. If you "
                           f'asked a node you trust, pass expected_key="{_b32(named)}" once you see '
                           "that same key as responder.pubkey_b32 at that node's own "
                           "/.well-known/emem.json.", *seen)
        try:
            Ed25519PublicKey.from_public_bytes(want).verify(sig, digest)
        except InvalidSignature:
            return Verdict(False, "signature_rejected",
                           "the signature does not match the digest computed from "
                           "the receipt's own fields", *seen)
        return Verdict(True, "verified",
                       "the signature is good, by the key you trust. It covers the request id, "
                       "the time served, the primitive, the cells and the fact ids. The values "
                       "printed beside the receipt were NOT checked: use verify_facts for them",
                       *seen, checked=_RECEIPT_CHECKED, not_checked=_RECEIPT_NOT_CHECKED)
    except Exception as e:  # a malformed receipt is a refusal, not a crash
        return Verdict(False, "error", f"{type(e).__name__}: {e}")


# ------------------------------------------------------------ signed bytes


def _cbor_read(b: bytes) -> Any:
    """A strict reader for a fact's canonical CBOR: definite lengths only,
    no repeated key, nothing left over."""

    def take(i: int, n: int) -> int:
        if n > len(b) - i:
            raise ValueError("the bytes stop early")
        return i + n

    def item(i: int, depth: int) -> tuple[Any, int]:
        if depth > 32:
            raise ValueError("nested too deeply")
        take(i, 1)
        major, low = b[i] >> 5, b[i] & 31
        i += 1
        if low < 24:
            n, size = low, 0
        elif low < 28:
            size = 1 << (low - 24)
            end = take(i, size)
            n, i = int.from_bytes(b[i:end], "big"), end
        else:
            raise ValueError("a length is not definite")
        if major == 0:
            return n, i
        if major == 1:
            return -1 - n, i
        if major in (2, 3):
            end = take(i, n)
            return (b[i:end] if major == 2 else b[i:end].decode("utf-8")), end
        if major == 4:
            take(i, n)
            out = []
            for _ in range(n):
                v, i = item(i, depth + 1)
                out.append(v)
            return out, i
        if major == 5:
            take(i, n)
            obj: dict[str, Any] = {}
            for _ in range(n):
                k, i = item(i, depth + 1)
                v, i = item(i, depth + 1)
                if not isinstance(k, str) or k in obj:
                    raise ValueError("a key is repeated or is not text")
                obj[k] = v
            return obj, i
        if major == 7 and size in (2, 4, 8):
            return struct.unpack({2: ">e", 4: ">f", 8: ">d"}[size], n.to_bytes(size, "big"))[0], i
        if major == 7 and size == 0 and n in (20, 21, 22):
            return {20: False, 21: True, 22: None}[n], i
        raise ValueError("a CBOR type that no fact uses")

    value, end = item(0, 0)
    if end != len(b):
        raise ValueError("bytes are left over")
    return value


# ----------------------------------------------------------- printed facts

_FACT_ID = re.compile(r"[a-z2-7]{52}")
_FACT_LISTS = ("facts", "merged_facts")
_POINTER = "\x00pointer"  # marks an entry that names a fact and prints no value


def _walk(response: Any) -> tuple[list[Any], list[tuple[str, Mapping[str, Any]]]]:
    """Every receipt and every printed fact of a response, wherever it is.

    A printed fact is an object that names a fact id beside a value, an
    object with a cell, a band and a value, or any entry of a list called
    `facts`. An answer repeats a value in several places (`facts`,
    `direct_answer`, `answer_by_band`), and a person reads one of them, so
    each is checked. `current_by_band` points from a band to a fact, so the
    fact must be one of that band.
    """
    receipts: list[Any] = []
    facts: list[tuple[str, Mapping[str, Any]]] = []
    stack: list[tuple[str, Any, bool]] = [("", response, False)]
    while stack:
        path, node, listed = stack.pop()
        if isinstance(node, Mapping):
            if listed or ("value" in node and ("fact_cid" in node or "cid" in node or (
                    "band" in node and ("cell" in node or "cell64" in node)))):
                facts.append((path or "the response", node))
            below = []
            for k, v in node.items():
                here = f"{path}.{k}" if path else str(k)
                if k == "receipt":
                    if isinstance(v, Mapping):  # elsewhere the word is a line of advice
                        receipts.append(v)
                elif k in _FACT_LISTS and isinstance(v, list):
                    below += [(f"{here}[{i}]", x, True) for i, x in enumerate(v)]
                elif k == "current_by_band" and isinstance(v, Mapping):
                    facts += [(f"{here}.{b}", {_POINTER: True, "fact_cid": c, "band": b}) for b, c in v.items()]
                elif k == "answer_by_band" and isinstance(v, Mapping):
                    below += [(f"{here}.{b}", {"band_key": b, **x} if isinstance(x, Mapping) else x, False)
                              for b, x in v.items()]
                else:
                    below.append((here, v, False))
            stack += reversed(below)
        elif isinstance(node, list):
            stack += reversed([(f"{path}[{i}]", x, False) for i, x in enumerate(node)])
        elif listed:
            facts.append((path, {}))
    return receipts, facts


def _printed_id(f: Mapping[str, Any]) -> Any:
    return f["fact_cid"] if f.get("fact_cid") is not None else f.get("cid")


def fact_ids(response: Any) -> list[str]:
    """The ids whose signed bytes `verify_facts` needs for this response."""
    receipts, facts = _walk(response)
    ids = [_printed_id(f) for _, f in facts]
    if any(i is None for i in ids):  # found by its contents, so all are needed
        for r in receipts:
            if isinstance(r.get("fact_cids"), list):
                ids += r["fact_cids"]
    return list(dict.fromkeys(i for i in ids if isinstance(i, str) and _FACT_ID.fullmatch(i)))


def _short32(signed: float) -> float | None:
    """The shortest decimal that names this 32-bit number, or None when the
    number needs 64 bits. The open record route prints it: 3539.0422 for the
    signed 3539.042236328125."""
    def cut(x: float) -> float | None:
        try:
            return struct.unpack(">f", struct.pack(">f", x))[0]
        except OverflowError:
            return None

    if cut(signed) != signed:
        return None
    return next((q for q in (float(f"{signed:.{k}g}") for k in range(1, 10)) if cut(q) == signed), None)


def _same(printed: Any, signed: Any) -> bool:
    if isinstance(signed, float) and not math.isfinite(signed):
        return printed is None  # JSON has no NaN; the node prints null
    if isinstance(printed, bool) or isinstance(signed, bool):
        return printed is signed
    if isinstance(signed, (int, float)):
        # Equal, or that one short form. A number that is only near is another number.
        return isinstance(printed, (int, float)) and (
            printed == signed or (isinstance(signed, float) and printed == _short32(signed)))
    if isinstance(signed, bytes):
        return isinstance(printed, list) and printed == list(signed)
    if isinstance(signed, list):
        return (isinstance(printed, list) and len(printed) == len(signed)
                and all(_same(p, s) for p, s in zip(printed, signed)))
    if isinstance(signed, dict):
        return (isinstance(printed, Mapping) and set(printed) == set(signed)
                and all(_same(printed[k], v) for k, v in signed.items()))
    return type(printed) is type(signed) and printed == signed


def _same_time(printed: Any, signed: Any) -> bool:
    """Equal, or the same instant cut to the second or to the day."""
    if not isinstance(printed, str) or not isinstance(signed, str):
        return False
    short = printed[:-1] if printed.endswith("Z") else printed
    return printed == signed or (len(short) in (10, 19) and signed.startswith(short))


def _same_verbatim(printed: Any, signed: Any) -> bool:
    if isinstance(signed, str):
        return printed == signed
    try:
        return _same(json.loads(printed), signed)
    except (TypeError, ValueError, RecursionError):
        return False


def _compare(printed: Mapping[str, Any], signed: Mapping[str, Any], cid: str
             ) -> tuple[list[str], dict[str, tuple[Any, Any]]]:
    compared: list[str] = []
    differs: dict[str, tuple[Any, Any]] = {}

    def put(name: str, shown: Any, meant: Any, same: bool) -> None:
        compared.append(name)
        if not same:
            differs[name] = (shown, meant)

    if "value" in printed:
        put("value", printed["value"], signed.get("value"), _same(printed["value"], signed.get("value")))
    for name, keys in (
        ("unit", ("unit",)), ("band", ("band", "band_key")), ("cell", ("cell", "cell64")),
        ("tslot", ("tslot",)), ("tslot_window", ("tslot_window",)), ("signed_at", ("signed_at",)),
        ("kind", ("kind",)), ("confidence", ("confidence",)), ("reason_cid", ("reason_cid",)),
        ("signer", ("signer",)), ("op", ("op",)), ("parents", ("parents",)),
    ):
        for key in keys:
            if printed.get(key) is not None:  # null says nothing, so it cannot say something false
                put(name, printed[key], signed.get(name), _same(printed[key], signed.get(name)))
    if printed.get("value_verbatim") is not None:
        v = printed["value_verbatim"]
        put("value_verbatim", v, signed.get("value"), _same_verbatim(v, signed.get("value")))
    if printed.get("signer_pubkey_b32") is not None:
        key = _b32(bytes(signed.get("signer") or b""))
        put("signer_pubkey_b32", printed["signer_pubkey_b32"], key, printed["signer_pubkey_b32"] == key)
    sources = [s for s in signed.get("sources") or [] if isinstance(s, dict)]
    for key in ("observed_at", "captured_at"):
        if printed.get(key) is not None:
            times = [s["captured_at"] for s in sources if s.get("captured_at")]
            put("observed_at", printed[key], times[0] if times else None,
                any(_same_time(printed[key], t) for t in times))
    if isinstance(printed.get("sources"), list):
        shown = printed["sources"]
        put("sources", shown, sources, len(shown) <= len(sources) and all(
            isinstance(p, Mapping) and any(
                all(p.get(k) is None or _same(p[k], s.get(k)) for k in ("scheme", "id", "cid", "hash", "captured_at", "url"))
                for s in sources) for p in shown))
    if isinstance(printed.get("derivation"), Mapping):
        d, meant = printed["derivation"], signed.get("derivation") or {}
        put("derivation", d, meant, all(d.get(k) is None or _same(d[k], meant.get(k)) for k in ("fn_key", "args")))
    if printed.get("memory_token") is not None:
        token = f"emem:fact:{signed.get('cell')}:{cid}"
        put("memory_token", printed["memory_token"], token, printed["memory_token"] == token)
    if printed.get("cid_v1") is not None:
        v1 = "b" + _b32(b"\x01\x55\x1e\x20" + _b32decode(cid))
        put("cid_v1", printed["cid_v1"], v1, printed["cid_v1"] == v1)
    return compared, differs


#: `{fact id: signed bytes}`, or a function that returns the bytes of an id
#: (None when it does not have them).
SignedBytes = Union[Mapping[str, bytes], Callable[[str], "bytes | None"]]


def verify_facts(
    response: Mapping[str, Any],
    signed_bytes: SignedBytes | None = None,
    *,
    expected_key: str | None = None,
) -> FactsVerdict:
    """Check the facts a response prints against their signed bytes.

    Never raises for a bad response, and does not use the network. It checks
    each receipt as `verify_receipt_offline` does, by `expected_key`. Then,
    for each fact the response prints: its id is one a receipt lists, the
    bytes you give hash to that id, and the printed value, unit, band, cell
    and time are the ones in those bytes.

    `ok` is True only when all of that ran and held for every printed fact.
    Bytes that are missing are never a pass: the state is `missing_bytes`.
    `Client.verify_facts(response)` gets the bytes for you.
    """
    stop = _blocked()
    if stop:
        return FactsVerdict(False, *stop)
    try:
        receipts, printed = _walk(response)
    except Exception as e:
        return FactsVerdict(False, "error", f"{type(e).__name__}: {e}")
    if not receipts:
        return FactsVerdict(False, "no_receipt",
                            "the response has no receipt, so nothing says who signed its facts")
    seen = tuple(verify_receipt_offline(r, expected_key) for r in receipts)
    for v in seen:
        if not v.ok:
            return FactsVerdict(False, v.state, f"a receipt was refused: {v.why}", seen)
    if all(_POINTER in f for _, f in printed):
        return FactsVerdict(False, "no_facts",
                            "the receipt is good, and the response prints no fact that this check "
                            "can read, so no value was checked",
                            seen, (), _RECEIPT_CHECKED, _RECEIPT_NOT_CHECKED)

    listed = dict.fromkeys(c for r in receipts for c in r.get("fact_cids") or [])
    read: dict[str, tuple[str, Any]] = {}

    def signed_fact(cid: str) -> tuple[str, Any]:
        if cid not in read:
            read[cid] = _open(cid, signed_bytes)
        return read[cid]

    # A pointer to a fact this response does not carry is not a printed value.
    printed = [(w, f) for w, f in printed if _POINTER not in f or f["fact_cid"] in tuple(listed)]
    try:
        facts = tuple(_check_fact(where, f, listed, signed_fact) for where, f in printed)
    except Exception as e:  # hostile input is a refusal, not a crash
        return FactsVerdict(False, "error", f"{type(e).__name__}: {e}", seen)
    bad = [f for f in facts if not f.ok]
    if bad:
        order = ("mismatch", "bad_bytes", "not_in_receipt", "malformed", "missing_bytes")
        first = min(bad, key=lambda f: order.index(f.state))
        return FactsVerdict(False, first.state,
                            f"{len(bad)} of {len(facts)} printed facts did not pass. "
                            f"{first.where}: {first.why}",
                            seen, facts, _RECEIPT_CHECKED, _FACTS_NOT_CHECKED)
    names = ("value", "unit", "band", "cell", "tslot", "signed_at", "observed_at")
    fields = ", ".join(n for n in names if any(n in f.compared for f in facts))
    absent = ", ".join(n for n in names if not any(n in f.compared for f in facts))
    left = ((f"fields this response does not print: {absent}",) if absent else ()) + _FACTS_NOT_CHECKED
    return FactsVerdict(True, "facts_verified",
                        "the signature is good, by the key you trust, and wherever the "
                        f"response prints a fact ({len(facts)}), what it prints is "
                        f"what was signed. Compared where printed: {fields}",
                        seen, facts,
                        _RECEIPT_CHECKED + (f"the printed facts against their signed bytes, where printed: {fields}",),
                        left, "value" in fields.split(", "))


def _open(cid: str, signed_bytes: SignedBytes | None) -> tuple[str, Any]:
    try:
        if signed_bytes is None:
            body = None
        elif callable(signed_bytes):
            body = signed_bytes(cid)
        else:
            body = signed_bytes.get(cid)
    except Exception as e:
        return "missing_bytes", f"the signed bytes of {cid} could not be read: {type(e).__name__}: {e}"
    if body is None:
        return "missing_bytes", f"the signed bytes of {cid} were not given, so its value was not checked"
    if not isinstance(body, (bytes, bytearray)):
        return "bad_bytes", f"what was given for {cid} is not bytes"
    if _b32(_b3(bytes(body))) != cid:
        return "bad_bytes", f"the bytes given for {cid} do not hash to that id"
    try:
        fact = _cbor_read(bytes(body))
        if not isinstance(fact, dict) or not isinstance(fact.get("cell"), str):
            raise ValueError("it is not a fact")
    except Exception as e:
        return "bad_bytes", f"the signed bytes of {cid} cannot be read: {e}"
    return "ok", fact


def _check_fact(where: str, f: Mapping[str, Any], listed: Iterable[str],
                signed_fact: Callable[[str], tuple[str, Any]]) -> FactCheck:
    cid = _printed_id(f)
    if cid is None:
        return _check_unnamed(where, f, listed, signed_fact)
    if not isinstance(cid, str) or not _FACT_ID.fullmatch(cid):
        return FactCheck(False, "malformed", "it names something that is not a fact id", where)
    if cid not in listed:
        return FactCheck(False, "not_in_receipt", f"no receipt here lists the fact {cid}", where, cid)
    state, fact = signed_fact(cid)
    if state != "ok":
        return FactCheck(False, state, fact, where, cid)
    return _judge(where, f, cid, fact)


def _judge(where: str, f: Mapping[str, Any], cid: str, fact: Mapping[str, Any]) -> FactCheck:
    compared, differs = _compare(f, fact, cid)
    signed = {k: fact.get(k) for k in ("cell", "band", "tslot", "value", "unit", "signed_at")}
    if differs:
        said = "; ".join(f"{k}: printed {_short(p)}, signed {_short(s)}" for k, (p, s) in differs.items())
        return FactCheck(False, "mismatch", said, where, cid, tuple(compared), differs, signed)
    if "value" not in compared and _POINTER not in f and fact.get("kind") != "absence":
        return FactCheck(False, "malformed", "it prints no value to compare", where, cid,
                         tuple(compared), None, signed)
    return FactCheck(True, "match", "every printed field is the signed one", where, cid,
                     tuple(compared), None, signed)


def _check_unnamed(where: str, f: Mapping[str, Any], listed: Iterable[str],
                   signed_fact: Callable[[str], tuple[str, Any]]) -> FactCheck:
    """A fact printed without its id (`/v1/recall_polygon` does this): look
    for the one signed fact that says the same."""
    if not all(f.get(k) is not None for k in ("cell", "band")):
        return FactCheck(False, "malformed", "it prints no fact id, and no cell and band to find one by", where)
    missing = None
    near: FactCheck | None = None
    for cid in listed:
        state, fact = signed_fact(cid)
        if state != "ok":
            if missing is None:
                missing = FactCheck(False, state, fact, where, cid)
            continue
        if fact.get("cell") != f["cell"] or fact.get("band") != f["band"]:
            continue
        got = _judge(where, f, cid, fact)
        if got.ok:
            return got
        # The nearest one is what the printed fact most likely was.
        if near is None or len(got.differs or ()) < len(near.differs or ()):
            near = got
    # A failed check is falsy, so these are compared with None.
    for found in (missing, near):
        if found is not None:
            return found
    return FactCheck(False, "not_in_receipt",
                     "no receipt here lists a fact with this cell and band", where)


def _short(v: Any) -> str:
    s = repr(v)
    return s if len(s) <= 80 else s[:77] + "..."
