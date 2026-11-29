"""JSON exactly as Rust's `serde_json` 1.0.154 writes and reads it.

Writing (`to_vec`, compact): no spaces, struct fields in declaration order,
strings escaped by serde_json's table, and an f64 printed by `zmij` 1.0.21,
which serde_json 1.0.154 calls (`Formatter::write_f64`). Its layout:

- a value with decimal exponent E in -5..=15 prints in plain notation, with
  ".0" when it is a whole number: 3.0, 0.5, 1234.0, 0.00001;
- any other value prints as d.ddde+E or d.ddde-E with no padding of the
  exponent: 1e-7, 2.220446049250313e-16, 1e+16, 1.7976931348623157e+308;
- NaN and the infinities print as null.

The digits are the shortest that read back to the same f64. Python's
`repr` gives those same digits; only the layout differs (repr writes 1e-07,
and switches to an exponent below 1e-4 where zmij still writes 0.00001), so
this module takes repr's digits and lays them out as zmij does.

Reading follows serde_json with the `float_roundtrip` feature the emem
workspace enables: numbers are correctly rounded, a number out of range is
an error, NaN and Infinity are not JSON, and a lone surrogate is refused.
"""

from __future__ import annotations

import json
import math
import sys
from typing import Any, Dict, List

if sys.float_repr_style != "short":  # pragma: no cover - every CPython build since 3.1
    raise ImportError("ememdev.rlvr needs the shortest float repr")


def format_f64(x: float) -> str:
    """An f64 as serde_json prints it; non-finite values print as null."""
    if not math.isfinite(x):
        return "null"
    if x == 0.0:
        return "-0.0" if math.copysign(1.0, x) < 0 else "0.0"
    r = repr(float(x))
    sign = ""
    if r[0] == "-":
        sign, r = "-", r[1:]
    if "e" in r:
        mant, exp_text = r.split("e")
        exp = int(exp_text)
    else:
        mant, exp = r, 0
    if "." in mant:
        ip, fp = mant.split(".")
    else:
        ip, fp = mant, ""
    digits = ip + fp
    point = len(ip) + exp
    lead = len(digits) - len(digits.lstrip("0"))
    digits = digits[lead:].rstrip("0")
    point -= lead
    e = point - 1
    n = len(digits)
    if -5 <= e <= 15:
        if n - 1 <= e:
            s = digits + "0" * (e + 1 - n) + ".0"
        elif e >= 0:
            s = digits[: e + 1] + "." + digits[e + 1 :]
        else:
            s = "0." + "0" * (-e - 1) + digits
    else:
        s = digits[0] + ("." + digits[1:] if n > 1 else "")
        s += ("e+" if e >= 0 else "e-") + str(abs(e))
    return sign + s


_ESC = {
    0x08: "\\b",
    0x09: "\\t",
    0x0A: "\\n",
    0x0C: "\\f",
    0x0D: "\\r",
    0x22: '\\"',
    0x5C: "\\\\",
}


def quote(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if o in _ESC:
            out.append(_ESC[o])
        elif o < 0x20:
            out.append(f"\\u00{o:02x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def dumps(v: Any) -> str:
    """Compact JSON of a serde-shaped value (see `_cbor` for the shape)."""
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return format_f64(v)
    if isinstance(v, str):
        return quote(v)
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(dumps(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(quote(k) + ":" + dumps(x) for k, x in v.items()) + "}"
    raise TypeError(f"no serde shape for {type(v).__name__}")


class Obj(dict):
    """A JSON object that remembers which keys it saw twice. serde refuses a
    known struct field given twice and ignores unknown fields."""

    dups: frozenset = frozenset()


def _pairs(pairs: List[tuple]) -> Obj:
    o = Obj()
    seen: Dict[str, int] = {}
    for k, v in pairs:
        seen[k] = seen.get(k, 0) + 1
        o.setdefault(k, v)
    o.dups = frozenset(k for k, n in seen.items() if n > 1)
    return o


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _int(s: str) -> Any:
    # serde_json reads -0 as the float -0.0, so it is no unsigned integer.
    return -0.0 if s == "-0" else int(s)


def _float(s: str) -> float:
    f = float(s)
    if math.isinf(f):
        raise ValueError("number out of range")
    return f


def loads(data: Any) -> Any:
    """Parse JSON bytes or text as serde_json would, or raise ValueError."""
    if isinstance(data, (bytes, bytearray, memoryview)):
        try:
            data = bytes(data).decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError(f"invalid UTF-8: {e}") from e
    try:
        v = json.loads(
            data,
            object_pairs_hook=_pairs,
            parse_constant=_no_constant,
            parse_int=_int,
            parse_float=_float,
        )
    except ValueError:
        raise
    except Exception as e:  # pragma: no cover - json raises ValueError subclasses
        raise ValueError(str(e)) from e
    _check_text(v)
    return v


def _check_text(v: Any) -> None:
    if isinstance(v, str):
        try:
            v.encode("utf-8")
        except UnicodeEncodeError as e:
            raise ValueError("a lone surrogate in a string") from e
    elif isinstance(v, list):
        for x in v:
            _check_text(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            _check_text(k)
            _check_text(x)
