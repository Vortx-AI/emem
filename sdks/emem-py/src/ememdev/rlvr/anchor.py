"""Time anchors: a tree head time-stamped by an outside authority.

A port of `crates/emem-rlvr/src/anchor.rs`. An RFC 3161 token over the
anchored `message` says that the authority saw the message's SHA-256 at its
own clock reading (genTime). An anchor at size N and time t shows that every
leaf below N existed by t.

`parse_response` reads a token without checking the authority's signature,
as the Rust crate does. `ememdev.rlvr.tsa.verify_token` checks that
signature against a CA file you choose.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from typing import Optional

from . import _der as der
from ._common import RustError, rust_debug_str, u64, variant

__all__ = [
    "DOMAIN",
    "DOMAIN_V2",
    "AnchorError",
    "Token",
    "message",
    "message_v2",
    "imprint",
    "request",
    "parse_response",
    "check",
    "generalized_time_unix",
    "days_from_civil",
]

DOMAIN = "emem.anchor.v1"
"""The first line of every anchored message."""

# DER of the sha256 AlgorithmIdentifier: OID 2.16.840.1.101.3.4.2.1, NULL.
SHA256_ALG = bytes.fromhex("300d06096086480165030402010500")
OID_SHA256 = "2.16.840.1.101.3.4.2.1"
OID_SIGNED_DATA = "1.2.840.113549.1.7.2"
OID_TST_INFO = "1.2.840.113549.1.9.16.1.4"


class AnchorError(RustError, ValueError):
    """Why a time-stamp response or token was refused. Each case is a
    subclass named as the Rust `AnchorError` variant."""

    Der: type
    Refused: type
    NotATimeStamp: type
    WrongImprint: type
    WrongHash: type
    WrongNonce: type
    BadTime: type


@variant(AnchorError)
class _Der(AnchorError):
    def __init__(self, why: str) -> None:
        super().__init__(f"malformed DER: {why}")
        self.why = why


@variant(AnchorError)
class _Refused(AnchorError):
    def __init__(self, status: int) -> None:
        super().__init__(f"the authority refused the request (PKIStatus {status})")
        self.status = status


@variant(AnchorError)
class _NotATimeStamp(AnchorError):
    def __init__(self) -> None:
        super().__init__("the token does not hold a TSTInfo")


@variant(AnchorError)
class _WrongImprint(AnchorError):
    def __init__(self) -> None:
        super().__init__("the token stamps a different hash")


@variant(AnchorError)
class _WrongHash(AnchorError):
    def __init__(self, alg: str) -> None:
        super().__init__(f"the token stamps with {alg}, not sha256")
        self.alg = alg


@variant(AnchorError)
class _WrongNonce(AnchorError):
    def __init__(self) -> None:
        super().__init__("the token's nonce is not the request's")


@variant(AnchorError)
class _BadTime(AnchorError):
    def __init__(self, text: str) -> None:
        super().__init__(f"unreadable genTime {rust_debug_str(text)}")
        self.text = text


def message(log_pubkey_b32: str, tree_size: int, root_b32: str) -> str:
    """The text a tree head is anchored as. Each line ends with a line feed,
    so a verifier can write it to a file byte for byte."""
    return f"{DOMAIN}\nlog {log_pubkey_b32}\nsize {u64(tree_size, 'tree_size')}\nroot {root_b32}\n"


DOMAIN_V2 = "emem.anchor.v2"
"""The first line of an anchored message that also names the SHA-256 twin."""


def message_v2(
    log_pubkey_b32: str, tree_size: int, root_b32: str, sha256_root: bytes, origin: str
) -> str:
    """Version 2: version 1's lines, then the SHA-256 twin's root (base64, as
    its C2SP checkpoint writes it) and the twin's origin. One token over this
    text fixes both roots of the same head in time."""
    if len(sha256_root) != 32:
        raise ValueError("the SHA-256 root is 32 bytes")
    return (
        f"{DOMAIN_V2}\nlog {log_pubkey_b32}\nsize {u64(tree_size, 'tree_size')}\nroot {root_b32}\n"
        f"sha256 {base64.b64encode(bytes(sha256_root)).decode()}\norigin {origin}\n"
    )


def imprint(msg: bytes) -> bytes:
    """The SHA-256 an authority is asked to stamp."""
    if isinstance(msg, str):
        msg = msg.encode("utf-8")
    return hashlib.sha256(bytes(msg)).digest()


def request(imprint_: bytes, nonce: Optional[int] = None) -> bytes:
    """An RFC 3161 TimeStampReq (version 1, sha256, certReq true), with a
    nonce when one is given. Without a nonce the bytes equal what
    `openssl ts -query -sha256 -cert -no_nonce` writes."""
    imprint_ = bytes(imprint_)
    if len(imprint_) != 32:
        raise ValueError("an imprint is 32 bytes")
    mi = bytearray(SHA256_ALG)
    der.push_tlv(mi, der.OCTET_STRING, imprint_)
    body = bytearray()
    der.push_tlv(body, der.INTEGER, b"\x01")
    der.push_tlv(body, der.SEQUENCE, bytes(mi))
    if nonce is not None:
        der.push_tlv(body, der.INTEGER, der.uint_content(u64(nonce, "nonce")))
    body += b"\x01\x01\xff"
    out = bytearray()
    der.push_tlv(out, der.SEQUENCE, bytes(body))
    return bytes(out)


@dataclass(frozen=True)
class Token:
    """What a granted response says, read without checking the authority's
    signature: that check needs the authority's certificate chain."""

    status: int
    """PKIStatus: 0 granted, 1 granted with modifications."""
    token_der: bytes
    """The TimeStampToken (a CMS ContentInfo), the bytes to keep and serve."""
    policy: str
    """The policy the authority stamped under, dotted."""
    hash_alg: str
    """The hash algorithm of the stamped imprint, dotted."""
    imprint: bytes
    """The stamped imprint."""
    serial: bytes
    """The authority's serial number, as big-endian bytes."""
    gen_time: str
    """genTime as the authority wrote it, YYYYMMDDHHMMSS[.f*]Z."""
    gen_time_unix: int
    """genTime in whole seconds since 1970-01-01T00:00:00Z, fraction dropped."""
    nonce: Optional[bytes] = None
    """The nonce the authority echoed, as INTEGER content bytes."""


def _int_u64(content: bytes) -> int:
    if not content or len(content) > 9 or (len(content) == 9 and content[0] != 0):
        raise AnchorError.Der("INTEGER out of range")
    if content[0] & 0x80:
        raise AnchorError.Der("negative INTEGER")
    return int.from_bytes(content, "big")


def parse_response(resp: bytes) -> Token:
    """Read a TimeStampResp. Raises an `AnchorError` case."""
    resp = bytes(resp)
    outer = der.expect(resp, der.SEQUENCE, "TimeStampResp")
    status_info = der.expect(outer.content, der.SEQUENCE, "PKIStatusInfo")
    status_int = der.expect(status_info.content, der.INTEGER, "PKIStatus")
    status = _int_u64(status_int.content)
    if status > 1:
        raise AnchorError.Refused(status)
    if not status_info.rest:
        raise AnchorError.NotATimeStamp()
    token = der.expect(status_info.rest, der.SEQUENCE, "TimeStampToken")
    token_der = der.raw(status_info.rest, token)
    return _read_token(token_der, status)


def _read_token(token_der: bytes, status: int) -> Token:
    """The fields of a TimeStampToken, in the order `parse_response` reads
    them, so the same bytes fail with the same error."""
    token = der.expect(token_der, der.SEQUENCE, "TimeStampToken")
    ctype = der.expect(token.content, der.OID, "contentType")
    if der.oid_text(ctype.content) != OID_SIGNED_DATA:
        raise AnchorError.NotATimeStamp()
    explicit = der.expect(ctype.rest, der.CTX0_CONSTRUCTED, "content [0]")
    signed = der.expect(explicit.content, der.SEQUENCE, "SignedData")
    version = der.expect(signed.content, der.INTEGER, "SignedData.version")
    digests = der.expect(version.rest, der.SET, "digestAlgorithms")
    encap = der.expect(digests.rest, der.SEQUENCE, "encapContentInfo")
    etype = der.expect(encap.content, der.OID, "eContentType")
    if der.oid_text(etype.content) != OID_TST_INFO:
        raise AnchorError.NotATimeStamp()
    econtent = der.expect(etype.rest, der.CTX0_CONSTRUCTED, "eContent [0]")
    octets = der.expect(econtent.content, der.OCTET_STRING, "eContent")
    return _read_tst_info(octets.content, status, token_der)


def _read_tst_info(tst_der: bytes, status: int, token_der: bytes) -> Token:
    tst = der.expect(tst_der, der.SEQUENCE, "TSTInfo")
    tst_version = der.expect(tst.content, der.INTEGER, "TSTInfo.version")
    policy = der.expect(tst_version.rest, der.OID, "policy")
    mi = der.expect(policy.rest, der.SEQUENCE, "messageImprint")
    alg = der.expect(mi.content, der.SEQUENCE, "hashAlgorithm")
    alg_oid = der.expect(alg.content, der.OID, "hashAlgorithm.algorithm")
    hashed = der.expect(alg.rest, der.OCTET_STRING, "hashedMessage")
    serial = der.expect(mi.rest, der.INTEGER, "serialNumber")
    gen = der.expect(serial.rest, der.GENERALIZED_TIME, "genTime")
    try:
        gen_time = gen.content.decode("utf-8")
    except UnicodeDecodeError:
        raise AnchorError.BadTime("not ASCII") from None
    gen_time_unix = generalized_time_unix(gen_time)

    # After genTime: accuracy (SEQUENCE), ordering (BOOLEAN), nonce (INTEGER),
    # tsa [0], extensions [1]; only the nonce is read.
    rest = gen.rest
    nonce: Optional[bytes] = None
    while rest:
        t = der.read(rest)
        if t.tag == der.INTEGER:
            nonce = t.content
        rest = t.rest

    return Token(
        status=status,
        token_der=bytes(token_der),
        policy=der.oid_text(policy.content),
        hash_alg=der.oid_text(alg_oid.content),
        imprint=hashed.content,
        serial=serial.content,
        gen_time=gen_time,
        gen_time_unix=gen_time_unix,
        nonce=nonce,
    )


def check(token: Token, imprint_: bytes, nonce: Optional[int] = None) -> None:
    """The checks the responder makes before it keeps a token: sha256, the
    imprint it asked for, and its own nonce echoed. Raises an AnchorError."""
    if token.hash_alg != OID_SHA256:
        raise AnchorError.WrongHash(token.hash_alg)
    if bytes(token.imprint) != bytes(imprint_):
        raise AnchorError.WrongImprint()
    if nonce is not None:
        if token.nonce is None or bytes(token.nonce) != der.uint_content(u64(nonce, "nonce")):
            raise AnchorError.WrongNonce()


def _days_in_month(y: int, m: int) -> int:
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0:
        return 29
    return 28


def generalized_time_unix(s: str) -> int:
    """YYYYMMDDHHMMSS[.f*]Z as whole seconds since the Unix epoch. RFC 3161
    requires the Z form; any other form raises AnchorError.BadTime."""
    bad = AnchorError.BadTime(s)
    b = s.encode("utf-8")
    if len(b) < 15 or b[-1:] != b"Z":
        raise bad

    def digits(lo: int, hi: int) -> int:
        part = b[lo:hi]
        if len(part) != hi - lo or not all(0x30 <= c <= 0x39 for c in part):
            raise bad
        return int(part)

    y, mo, d = digits(0, 4), digits(4, 6), digits(6, 8)
    h, mi, sec = digits(8, 10), digits(10, 12), digits(12, 14)
    frac = b[14:-1]
    if frac and not (
        len(frac) >= 2 and frac[:1] == b"." and all(0x30 <= c <= 0x39 for c in frac[1:])
    ):
        raise bad
    if not 1 <= mo <= 12 or d < 1 or d > _days_in_month(y, mo) or h > 23 or mi > 59 or sec > 59:
        raise bad
    return days_from_civil(y, mo, d) * 86_400 + h * 3_600 + mi * 60 + sec


def days_from_civil(y: int, m: int, d: int) -> int:
    """Days since 1970-01-01 of a proleptic Gregorian date (Howard Hinnant's
    algorithm)."""
    from ._common import tdiv, trem

    y = y - 1 if m <= 2 else y
    era = y // 400
    yoe = y - era * 400
    mp = trem(m + 9, 12)
    doy = tdiv(153 * mp + 2, 5) + d - 1
    doe = yoe * 365 + tdiv(yoe, 4) - tdiv(yoe, 100) + doy
    return era * 146_097 + doe - 719_468
