"""Small pieces every rlvr module shares: base32, BLAKE3, integer ranges,
Rust's integer division and float ordering, and error variants."""

from __future__ import annotations

import base64
import math
import struct
from typing import Any, Callable, Type, TypeVar

U32_MAX = 0xFFFFFFFF
U64_MAX = 0xFFFFFFFFFFFFFFFF
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1

E = TypeVar("E", bound=type)


def b32(data: bytes) -> str:
    """Lower-case base32 without padding, the encoding every emem cid uses."""
    return base64.b32encode(bytes(data)).decode("ascii").rstrip("=").lower()


def b32_decode(text: str) -> bytes:
    """Read lower-case base32 without padding, refusing a non-canonical form
    (upper case, padding, or set trailing bits)."""
    if not isinstance(text, str):
        raise ValueError("base32 text must be a string")
    try:
        out = base64.b32decode(text.upper() + "=" * (-len(text) % 8))
    except Exception as e:
        raise ValueError(f"not base32: {text!r}") from e
    if b32(out) != text:
        raise ValueError(f"not canonical lower-case base32: {text!r}")
    return out


def blake3(*parts: bytes) -> bytes:
    """BLAKE3-256 of the concatenation of `parts`."""
    try:
        import blake3 as _b3
    except ImportError as e:  # pragma: no cover - a core dependency since 2.4.8
        raise ImportError(
            "ememdev.rlvr needs blake3 for content ids, deck picks and the log's "
            "hashes: pip install blake3",
            name="blake3",
        ) from e
    h = _b3.blake3()
    for p in parts:
        h.update(bytes(p))
    return h.digest()


def check_int(v: Any, lo: int, hi: int, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise TypeError(f"{what} must be an integer, not {type(v).__name__}")
    if not lo <= v <= hi:
        raise ValueError(f"{what} {v} is out of range")
    return int(v)


def u32(v: Any, what: str) -> int:
    return check_int(v, 0, U32_MAX, what)


def u64(v: Any, what: str) -> int:
    return check_int(v, 0, U64_MAX, what)


def i64(v: Any, what: str) -> int:
    return check_int(v, I64_MIN, I64_MAX, what)


def f64(v: Any, what: str) -> float:
    """A float field. An int is taken as the float it names, as serde does for
    an f64 field, so `scale=2` encodes as the float 2.0, never as an integer."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise TypeError(f"{what} must be a number, not {type(v).__name__}")
    return float(v)


def text(v: Any, what: str) -> str:
    if not isinstance(v, str):
        raise TypeError(f"{what} must be a string, not {type(v).__name__}")
    v.encode("utf-8")  # a lone surrogate is no Rust String
    return v


def tdiv(a: int, b: int) -> int:
    """Rust's `/` on signed integers: the quotient rounded toward zero."""
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def trem(a: int, b: int) -> int:
    """Rust's `%` on signed integers: the remainder takes the dividend's sign."""
    return a - b * tdiv(a, b)


def f64_bits(x: float) -> int:
    return struct.unpack(">Q", struct.pack(">d", x))[0]


def total_key(x: float) -> int:
    """An integer that orders floats as Rust's `f64::total_cmp` does."""
    bits = struct.unpack(">q", struct.pack(">d", x))[0]
    return bits ^ 0x7FFFFFFFFFFFFFFF if bits < 0 else bits


def fdiv(a: float, b: float) -> float:
    """IEEE 754 division, as Rust's `/` on f64: dividing by zero gives an
    infinity or NaN where Python would raise."""
    if b != 0.0:
        return a / b
    if math.isnan(a) or a == 0.0:
        return math.nan
    return math.copysign(math.inf, a) * math.copysign(1.0, b)


def rust_debug_str(s: str) -> str:
    """A string as Rust's `{:?}` prints it, for error text."""
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\0":
            out.append("\\0")
        elif o < 0x20 or o == 0x7F:
            out.append(f"\\u{{{o:x}}}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def variant(base: Type[Exception]) -> Callable[[E], E]:
    """Attach an error class to `base` under its own name without the leading
    underscore, so `TaskError.Window` reads like Rust's `TaskError::Window`."""

    def attach(cls: E) -> E:
        name = cls.__name__.lstrip("_")
        cls.__name__ = name
        cls.__qualname__ = f"{base.__qualname__}.{name}"
        setattr(base, name, cls)
        return cls

    return attach


class RustError(Exception):
    """Errors compare equal when they are the same case with the same fields,
    as the Rust enums derive PartialEq."""

    def _fields(self) -> tuple:
        return self.args

    def __eq__(self, other: object) -> bool:
        return type(self) is type(other) and self._fields() == other._fields()  # type: ignore[attr-defined]

    def __ne__(self, other: object) -> bool:
        return not self == other

    __hash__ = Exception.__hash__


MEAN_RULE = "rlvr_mean@2"
"""How a mean reward over many tasks is made: each task given counts, unless it
is void or its outcome is not read yet. A task with no answer counts as an
abstention, 0, and an answer that was refused counts the task's floor."""
FIRST_MEAN_RULE = "rlvr_mean@1"
"""The rule before `ememdev` 2.5.3: the mean over the tasks that were answered.
Do not compare it with `MEAN_RULE`."""
