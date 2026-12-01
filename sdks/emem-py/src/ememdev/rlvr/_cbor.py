"""CBOR exactly as Rust's `ciborium` 0.2.2 writes a serde value.

The input is a serde-shaped value: a dict is a struct or map (keys in the
order given, never sorted), a list or tuple is a sequence, an int is an
integer, a float is an f64, a str is text. The rules that matter:

- every head is minimal (ciborium-ll `Title::from`);
- a float takes the shortest of f16, f32 and f64 whose value converts back
  to the same 64 bits (ciborium-ll `Header::Float`), so 0.5 is `f9 3800`,
  1.8 is `fb ...` and -0.0 is `f9 8000`.

No library "canonical" mode is used: those sort map keys, and serde writes
struct fields in declaration order.
"""

from __future__ import annotations

import struct
from typing import Any

from ._common import U64_MAX, f64_bits


def _head(major: int, n: int, out: bytearray) -> None:
    if n <= 23:
        out.append((major << 5) | n)
    elif n <= 0xFF:
        out.append((major << 5) | 24)
        out.append(n)
    elif n <= 0xFFFF:
        out.append((major << 5) | 25)
        out += n.to_bytes(2, "big")
    elif n <= 0xFFFFFFFF:
        out.append((major << 5) | 26)
        out += n.to_bytes(4, "big")
    else:
        out.append((major << 5) | 27)
        out += n.to_bytes(8, "big")


def f16_from_f64_bits(val: int) -> int:
    """half 2.7.1 `f64_to_f16_fallback`, bit for bit."""
    x = (val >> 32) & 0xFFFFFFFF
    sign = x & 0x80000000
    exp = x & 0x7FF00000
    man = x & 0x000FFFFF
    if exp == 0x7FF00000:
        nan_bit = 0 if (man == 0 and (val & 0xFFFFFFFF) == 0) else 0x0200
        return ((sign >> 16) | 0x7C00 | nan_bit | (man >> 10)) & 0xFFFF
    half_sign = sign >> 16
    unbiased_exp = (exp >> 20) - 1023
    half_exp = unbiased_exp + 15
    if half_exp >= 0x1F:
        return (half_sign | 0x7C00) & 0xFFFF
    if half_exp <= 0:
        if 10 - half_exp > 21:
            return half_sign & 0xFFFF
        man = man | 0x00100000
        half_man = man >> (11 - half_exp)
        round_bit = 1 << (10 - half_exp)
        if (man & round_bit) != 0 and (man & (3 * round_bit - 1)) != 0:
            half_man += 1
        return (half_sign | half_man) & 0xFFFF
    half_exp_bits = half_exp << 10
    half_man = man >> 10
    round_bit = 0x00000200
    if (man & round_bit) != 0 and (man & (3 * round_bit - 1)) != 0:
        return ((half_sign | half_exp_bits | half_man) + 1) & 0xFFFF
    return (half_sign | half_exp_bits | half_man) & 0xFFFF


def f64_bits_from_f16(i: int) -> int:
    """half 2.7.1 `f16_to_f64_fallback`, bit for bit."""
    if i & 0x7FFF == 0:
        return (i << 48) & U64_MAX
    half_sign = i & 0x8000
    half_exp = i & 0x7C00
    half_man = i & 0x03FF
    if half_exp == 0x7C00:
        if half_man == 0:
            return (half_sign << 48) | 0x7FF0000000000000
        return (half_sign << 48) | 0x7FF8000000000000 | (half_man << 42)
    sign = half_sign << 48
    unbiased_exp = (half_exp >> 10) - 15
    if half_exp == 0:
        e = (16 - half_man.bit_length()) - 6
        exp = (1023 - 15 - e) << 52
        man = (half_man << (43 + e)) & 0xFFFFFFFFFFFFF
        return sign | exp | man
    exp = (unbiased_exp + 1023) << 52
    man = (half_man & 0x03FF) << 42
    return sign | exp | man


def _float(x: float, out: bytearray) -> None:
    bits = f64_bits(x)
    h = f16_from_f64_bits(bits)
    if f64_bits_from_f16(h) == bits:
        out.append(0xF9)
        out += h.to_bytes(2, "big")
        return
    try:
        b4 = struct.pack(">f", x)
    except OverflowError:
        b4 = b""
    if b4 and f64_bits(struct.unpack(">f", b4)[0]) == bits:
        out.append(0xFA)
        out += b4
        return
    out.append(0xFB)
    out += struct.pack(">d", x)


def _enc(v: Any, out: bytearray) -> None:
    if v is None:
        out.append(0xF6)
    elif v is True:
        out.append(0xF5)
    elif v is False:
        out.append(0xF4)
    elif isinstance(v, int):
        if v >= 0:
            if v > U64_MAX:
                raise ValueError(f"{v} does not fit a CBOR integer")
            _head(0, v, out)
        else:
            n = -1 - v
            if n > U64_MAX:
                raise ValueError(f"{v} does not fit a CBOR integer")
            _head(1, n, out)
    elif isinstance(v, float):
        _float(v, out)
    elif isinstance(v, str):
        b = v.encode("utf-8")
        _head(3, len(b), out)
        out += b
    elif isinstance(v, (list, tuple)):
        _head(4, len(v), out)
        for item in v:
            _enc(item, out)
    elif isinstance(v, dict):
        _head(5, len(v), out)
        for k, item in v.items():
            if not isinstance(k, str):
                raise TypeError("a serde struct or map key here is text")
            _enc(k, out)
            _enc(item, out)
    else:
        raise TypeError(f"no serde shape for {type(v).__name__}")


def encode(value: Any) -> bytes:
    """The CBOR ciborium writes for this serde-shaped value."""
    out = bytearray()
    _enc(value, out)
    return bytes(out)


def decode(data: bytes) -> Any:
    """Read one CBOR item with definite lengths, as a signed fact or a log
    entry holds it: maps become dicts, byte strings bytes, tags are dropped.
    Raises ValueError on an indefinite length, a reserved code, or bytes
    after the item."""
    b = bytes(data)

    def head(i: int):
        if i >= len(b):
            raise ValueError("the item ends early")
        ib = b[i]
        major, ai = ib >> 5, ib & 31
        i += 1
        if ai < 24:
            return major, ai, ai, i
        n = {24: 1, 25: 2, 26: 4, 27: 8}.get(ai)
        if n is None or i + n > len(b):
            raise ValueError("an indefinite length, a reserved code or a short head")
        return major, ai, int.from_bytes(b[i : i + n], "big"), i + n

    def item(i: int, depth: int):
        if depth > 64:
            raise ValueError("nested deeper than 64")
        major, ai, v, i = head(i)
        if major == 0:
            return v, i
        if major == 1:
            return -1 - v, i
        if major in (2, 3):
            if i + v > len(b):
                raise ValueError("a string runs past the end")
            raw = b[i : i + v]
            return (raw if major == 2 else raw.decode("utf-8")), i + v
        if major == 4:
            out = []
            for _ in range(v):
                x, i = item(i, depth + 1)
                out.append(x)
            return out, i
        if major == 5:
            m = {}
            for _ in range(v):
                k, i = item(i, depth + 1)
                x, i = item(i, depth + 1)
                m[tuple(k) if isinstance(k, list) else k] = x
            return m, i
        if major == 6:
            return item(i, depth + 1)
        if ai == 25:
            return struct.unpack(">e", v.to_bytes(2, "big"))[0], i
        if ai == 26:
            return struct.unpack(">f", v.to_bytes(4, "big"))[0], i
        if ai == 27:
            return struct.unpack(">d", v.to_bytes(8, "big"))[0], i
        simple = {20: False, 21: True, 22: None, 23: None}
        if v not in simple:
            raise ValueError(f"simple value {v}")
        return simple[v], i

    value, end = item(0, 0)
    if end != len(b):
        raise ValueError("bytes after the item")
    return value
