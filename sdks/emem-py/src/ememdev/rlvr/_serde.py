"""Reading serde's JSON shapes back into values: structs and externally
tagged enums, as serde derive accepts them."""

from __future__ import annotations

from typing import Any, List, Sequence, Tuple

UNIT = object()


def struct(v: Any, names: Sequence[str], what: str) -> List[Any]:
    """The values of a struct's fields, in declaration order. serde takes a
    map (unknown keys ignored, a known key twice refused) or a sequence of
    exactly the fields."""
    if isinstance(v, list):
        if len(v) != len(names):
            raise ValueError(f"invalid length {len(v)}, expected struct {what} with {len(names)} elements")
        return list(v)
    if not isinstance(v, dict):
        raise ValueError(f"invalid type, expected struct {what}")
    dups = getattr(v, "dups", frozenset())
    out = []
    for n in names:
        if n in dups:
            raise ValueError(f"duplicate field `{n}`")
        if n not in v:
            raise ValueError(f"missing field `{n}`")
        out.append(v[n])
    return out


def variant(v: Any, what: str) -> Tuple[str, Any]:
    """An externally tagged enum value: `"name"` for a unit variant, or
    `{"name": payload}`. Returns the name and the payload, or UNIT."""
    if isinstance(v, str):
        return v, UNIT
    if isinstance(v, dict) and len(v) == 1 and not getattr(v, "dups", None):
        (k, x), = v.items()
        return k, x
    raise ValueError(f"invalid type, expected enum {what}")


def unit(name: str, payload: Any, what: str) -> None:
    if payload is not UNIT and payload is not None:
        raise ValueError(f"invalid type, expected unit variant {what}::{name}")


def payload(name: str, payload_: Any, what: str) -> Any:
    if payload_ is UNIT:
        raise ValueError(f"invalid type: unit variant, expected {what}::{name} with a value")
    return payload_
