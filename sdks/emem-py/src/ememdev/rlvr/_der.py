"""A strict DER reader, only as much as an RFC 3161 response needs.

A port of `crates/emem-rlvr/src/der.rs`. Each call reads one
tag-length-value and refuses indefinite lengths, lengths that run past the
input, and high tag numbers, so a malformed or BER-encoded response fails
here rather than being half read.
"""

from __future__ import annotations

from typing import List, NamedTuple

SEQUENCE = 0x30
SET = 0x31
INTEGER = 0x02
OCTET_STRING = 0x04
OID = 0x06
GENERALIZED_TIME = 0x18
CTX0_CONSTRUCTED = 0xA0


class Tlv(NamedTuple):
    """One element: its tag, its content bytes, and the bytes after it."""

    tag: int
    content: bytes
    rest: bytes


def _bad(why: str) -> Exception:
    from .anchor import AnchorError

    return AnchorError.Der(why)


def read(data: bytes) -> Tlv:
    data = bytes(data)
    if not data:
        raise _bad("empty input")
    tag = data[0]
    if tag & 0x1F == 0x1F:
        raise _bad("high tag number")
    if len(data) < 2:
        raise _bad("no length")
    first = data[1]
    after_len = data[2:]
    if first < 0x80:
        length = first
    else:
        n = first & 0x7F
        if n == 0:
            raise _bad("indefinite length")
        if n > 4 or len(after_len) < n:
            raise _bad("length too long")
        length = int.from_bytes(after_len[:n], "big")
        if length < 0x80 or (n > 1 and after_len[0] == 0):
            raise _bad("length not minimal")
        after_len = after_len[n:]
    if len(after_len) < length:
        raise _bad("length past end")
    return Tlv(tag, after_len[:length], after_len[length:])


def expect(data: bytes, tag: int, what: str) -> Tlv:
    """Read one element and require its tag."""
    t = read(data)
    if t.tag != tag:
        raise _bad(f"{what}: tag {t.tag:#04x}, expected {tag:#04x}")
    return t


def raw(data: bytes, t: Tlv) -> bytes:
    """The whole encoding of the element `t` read from the front of `data`."""
    return bytes(data)[: len(data) - len(t.rest)]


def oid_text(content: bytes) -> str:
    """Dotted text of an OBJECT IDENTIFIER's content bytes."""
    subs: List[int] = []
    cur = 0
    pending = False
    for byte in bytes(content):
        if not pending and byte == 0x80:
            raise _bad("OID arc not minimal")
        if cur > (0xFFFFFFFFFFFFFFFF >> 7):
            raise _bad("OID arc too large")
        cur = (cur << 7) | (byte & 0x7F)
        pending = True
        if byte & 0x80 == 0:
            subs.append(cur)
            cur = 0
            pending = False
    if pending:
        raise _bad("OID ends mid-arc")
    if not subs:
        raise _bad("empty OID")
    first, rest = subs[0], subs[1:]
    if first <= 39:
        a, b = 0, first
    elif first <= 79:
        a, b = 1, first - 40
    else:
        a, b = 2, first - 80
    return ".".join([str(a), str(b)] + [str(v) for v in rest])


def push_len(out: bytearray, length: int) -> None:
    """Encode a definite length."""
    if length < 0x80:
        out.append(length)
    else:
        body = length.to_bytes((length.bit_length() + 7) // 8, "big")
        out.append(0x80 | len(body))
        out += body


def push_tlv(out: bytearray, tag: int, content: bytes) -> None:
    """Encode one element."""
    out.append(tag)
    push_len(out, len(content))
    out += content


def uint_content(v: int) -> bytes:
    """The content bytes of a non-negative INTEGER: minimal, with a leading
    zero when the top bit is set."""
    if not 0 <= v <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{v} is not a u64")
    b = v.to_bytes(8, "big")
    skip = min(len(b) - len(b.lstrip(b"\x00")), 7)
    body = b[skip:]
    return (b"\x00" + body) if body[0] & 0x80 else body
