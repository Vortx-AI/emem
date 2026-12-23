"""A deck: the rule that issues tasks, content-addressed so a lab can pin it.

A port of `crates/emem-rlvr/src/deck.rs`. The environment assigns tasks;
an agent does not choose them. The same deck issues the same tasks on any
machine: each day's cells are ranked by BLAKE3 over
b"emem.rlvr.deck.pick.v1" || seed (u64, big-endian) || day (i64,
big-endian) || cell (UTF-8).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Tuple, Optional

from . import _cbor, _json, _serde
from ._common import b32, blake3, f64, i64, text, u32, u64
from .task import (
    VERSION,
    VERSION_2,
    Form,
    Reference,
    Resolution,
    RewardRule,
    Task,
    _fold_zero,
    _json_f64,
    _json_i64,
    _json_text,
    _json_u32,
)

__all__ = ["Deck", "WindowDeck", "read_deck", "PICK_DOMAIN", "WINDOW_PICK_DOMAIN"]

PICK_DOMAIN = b"emem.rlvr.deck.pick.v1"


@dataclass(frozen=True)
class Deck:
    v: int
    family: str
    """A short family name, for people: `era5.t2m.nearest_hour`."""
    band: str
    reader: str
    cells: Tuple[str, ...]
    """The places, as cell64s, in a fixed order."""
    per_day: int
    """How many of `cells` each day uses, chosen by the seed."""
    target_hour: int
    """The hour of day (UTC) each target falls on."""
    half_window_s: int
    """Half the window around a target, seconds."""
    lead_hours: int
    """The lead, hours: the lock is the window's start minus this."""
    form: Form
    reference: Reference
    scale: float
    seed: int
    reward: Optional[RewardRule] = None
    """The reward rule its tasks name; without one the deck issues version 1
    tasks, and its bytes hold no such field."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "v", u32(self.v, "v"))
        if self.reward is not None and not isinstance(self.reward, RewardRule):
            raise TypeError("reward must be a RewardRule or None")
        for name in ("family", "band", "reader"):
            text(getattr(self, name), name)
        if isinstance(self.cells, str):
            raise TypeError("cells must be a sequence of strings")
        object.__setattr__(self, "cells", tuple(text(c, "cell") for c in self.cells))
        object.__setattr__(self, "per_day", u32(self.per_day, "per_day"))
        object.__setattr__(self, "target_hour", u32(self.target_hour, "target_hour"))
        object.__setattr__(self, "half_window_s", i64(self.half_window_s, "half_window_s"))
        object.__setattr__(self, "lead_hours", u32(self.lead_hours, "lead_hours"))
        if not isinstance(self.form, Form) or not isinstance(self.reference, Reference):
            raise TypeError("form and reference must be a Form and a Reference")
        object.__setattr__(self, "scale", f64(self.scale, "scale"))
        object.__setattr__(self, "seed", u64(self.seed, "seed"))

    def to_value(self) -> Any:
        return {
            "v": self.v,
            "family": self.family,
            "band": self.band,
            "reader": self.reader,
            "cells": list(self.cells),
            "per_day": self.per_day,
            "target_hour": self.target_hour,
            "half_window_s": self.half_window_s,
            "lead_hours": self.lead_hours,
            "form": self.form.to_value(),
            "reference": self.reference.to_value(),
            "scale": self.scale,
            "seed": self.seed,
            **({"reward": self.reward.to_value()} if self.reward is not None else {}),
        }

    @classmethod
    def from_value(cls, v: Any) -> "Deck":
        names = [
            "v", "family", "band", "reader", "cells", "per_day", "target_hour",
            "half_window_s", "lead_hours", "form", "reference", "scale", "seed",
        ]
        f = dict(zip(names, _serde.struct(v, names, "Deck")))
        cells = f["cells"]
        if not isinstance(cells, list):
            raise ValueError("invalid type for cells, expected a sequence")
        seed = f["seed"]
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("invalid type for seed, expected u64")
        return cls(
            v=_json_u32(f["v"], "v"),
            family=_json_text(f["family"], "family"),
            band=_json_text(f["band"], "band"),
            reader=_json_text(f["reader"], "reader"),
            cells=tuple(_json_text(c, "cell") for c in cells),
            per_day=_json_u32(f["per_day"], "per_day"),
            target_hour=_json_u32(f["target_hour"], "target_hour"),
            half_window_s=_json_i64(f["half_window_s"], "half_window_s"),
            lead_hours=_json_u32(f["lead_hours"], "lead_hours"),
            form=Form.from_value(f["form"]),
            reference=Reference.from_value(f["reference"]),
            scale=_json_f64(f["scale"], "scale"),
            seed=u64(seed, "seed"),
            reward=None if not isinstance(v, dict) or v.get("reward") is None else RewardRule.from_value(v["reward"]),
        )

    @classmethod
    def from_json(cls, data: Any) -> "Deck":
        return cls.from_value(_json.loads(data))

    def cid(self) -> str:
        """Content id over canonical CBOR, with negative zero folded to zero
        in every float, as `Task.canonical_cbor` does: two decks that issue
        the same tasks get the same cid."""
        value = self.to_value()
        value["scale"] = _fold_zero(self.scale)
        if self.form.kind == "quantiles":
            value["form"]["quantiles"]["levels"] = [_fold_zero(x) for x in self.form.levels]
        elif self.form.kind == "probability":
            value["form"]["probability"]["threshold"] = _fold_zero(self.form.threshold)  # type: ignore[arg-type]
        return b32(blake3(_cbor.encode(value)))

    def tasks_for_day(self, day: int) -> List[Task]:
        """The tasks whose targets fall on the UTC day `day` (days since
        1970-01-01)."""
        deck = self.cid()
        target = day * 86_400 + self.target_hour * 3_600
        window = (target - self.half_window_s, target + self.half_window_s)
        lock = window[0] - self.lead_hours * 3_600
        return [
            Task(
                v=VERSION_2 if self.reward is not None else VERSION,
                deck=deck,
                cell=cell,
                band=self.band,
                reader=self.reader,
                window=window,
                resolution=Resolution.nearest(target),
                lock=lock,
                form=self.form,
                reference=self.reference,
                scale=self.scale,
                reward=self.reward,
            )
            for cell in self._pick(day)
        ]

    def _pick(self, day: int) -> List[str]:
        """`per_day` cells for the day, without repeats, in the order the seed
        ranks them."""
        seed = self.seed.to_bytes(8, "big")
        day_be = i64(day, "day").to_bytes(8, "big", signed=True)
        ranked = sorted(
            ((blake3(PICK_DOMAIN, seed, day_be, c.encode("utf-8")), c.encode("utf-8"), c) for c in self.cells),
            key=lambda r: (r[0], r[1]),
        )
        out: List[str] = []
        prev = None
        for _, key, cell in ranked:
            if key == prev:
                continue
            prev = key
            out.append(cell)
        return out[: self.per_day]


WINDOW_PICK_DOMAIN = b"emem.rlvr.reasoning.pick.v1"


@dataclass(frozen=True)
class WindowDeck:
    """A deck whose tasks resolve from a window of whole UTC days: the first
    usable satellite pass in it, for the four satellite decks.

    The window is `window_days` days from the issue day, and the lock is
    `lead_days` before it opens. `second_reference` is shown on the board and
    never enters a reward."""

    v: int
    family: str
    band: str
    reader: str
    cells: Tuple[str, ...]
    per_day: int
    window_days: int
    lead_days: int
    resolution: str
    form: Form
    reference: Reference
    second_reference: Reference
    surface_filter: Optional[str]
    min_readings: int
    scale: float
    seed: int
    reward: RewardRule

    def __post_init__(self) -> None:
        for name in ("v", "per_day", "window_days", "lead_days", "min_readings"):
            object.__setattr__(self, name, u32(getattr(self, name), name))
        for name in ("family", "band", "reader"):
            text(getattr(self, name), name)
        if isinstance(self.cells, str):
            raise TypeError("cells must be a sequence of strings")
        object.__setattr__(self, "cells", tuple(text(c, "cell") for c in self.cells))
        if self.resolution not in ("first", "mean", "max", "min"):
            raise ValueError(f"unknown window resolution {self.resolution!r}")
        if self.surface_filter is not None:
            text(self.surface_filter, "surface_filter")
        object.__setattr__(self, "scale", f64(self.scale, "scale"))
        object.__setattr__(self, "seed", u64(self.seed, "seed"))

    def to_value(self) -> Any:
        return {
            "v": self.v,
            "family": self.family,
            "band": self.band,
            "reader": self.reader,
            "cells": list(self.cells),
            "per_day": self.per_day,
            "window_days": self.window_days,
            "lead_days": self.lead_days,
            "resolution": self.resolution,
            "form": self.form.to_value(),
            "reference": self.reference.to_value(),
            "second_reference": self.second_reference.to_value(),
            "void": {"surface_filter": self.surface_filter, "min_readings": self.min_readings},
            "scale": self.scale,
            "seed": self.seed,
            "reward": self.reward.to_value(),
        }

    @classmethod
    def from_value(cls, v: Any) -> "WindowDeck":
        names = [
            "v", "family", "band", "reader", "cells", "per_day", "window_days", "lead_days", "resolution",
            "form", "reference", "second_reference", "void", "scale", "seed", "reward",
        ]
        f = dict(zip(names, _serde.struct(v, names, "WindowDeck")))
        if not isinstance(f["cells"], list):
            raise ValueError("invalid type for cells, expected a sequence")
        if isinstance(f["seed"], bool) or not isinstance(f["seed"], int):
            raise ValueError("invalid type for seed, expected u64")
        if not isinstance(f["void"], dict):
            raise ValueError("invalid type for void, expected a map")
        return cls(
            v=_json_u32(f["v"], "v"),
            family=_json_text(f["family"], "family"),
            band=_json_text(f["band"], "band"),
            reader=_json_text(f["reader"], "reader"),
            cells=tuple(_json_text(c, "cell") for c in f["cells"]),
            per_day=_json_u32(f["per_day"], "per_day"),
            window_days=_json_u32(f["window_days"], "window_days"),
            lead_days=_json_u32(f["lead_days"], "lead_days"),
            resolution=_json_text(f["resolution"], "resolution"),
            form=Form.from_value(f["form"]),
            reference=Reference.from_value(f["reference"]),
            second_reference=Reference.from_value(f["second_reference"]),
            surface_filter=f["void"].get("surface_filter"),
            min_readings=_json_u32(f["void"].get("min_readings"), "min_readings"),
            scale=_json_f64(f["scale"], "scale"),
            seed=f["seed"],
            reward=RewardRule.from_value(f["reward"]),
        )

    def cid(self) -> str:
        """Content id over canonical CBOR, negative zero folded, as `Deck.cid`."""
        value = self.to_value()
        value["scale"] = _fold_zero(self.scale)
        if self.form.kind == "quantiles":
            value["form"]["quantiles"]["levels"] = [_fold_zero(x) for x in self.form.levels]
        elif self.form.kind == "probability":
            value["form"]["probability"]["threshold"] = _fold_zero(self.form.threshold)  # type: ignore[arg-type]
        return b32(blake3(_cbor.encode(value)))

    def tasks_for_day(self, day: int) -> List[Task]:
        """The tasks whose window opens on the UTC day `day` (days since
        1970-01-01)."""
        start = i64(day, "day") * 86_400
        deck = self.cid()
        return [
            Task(
                v=VERSION_2,
                deck=deck,
                cell=cell,
                band=self.band,
                reader=self.reader,
                window=(start, start + self.window_days * 86_400 - 1),
                resolution=Resolution(self.resolution),
                lock=start - self.lead_days * 86_400,
                form=self.form,
                reference=self.reference,
                scale=self.scale,
                reward=self.reward,
            )
            for cell in self._pick(day)
        ]

    def _pick(self, day: int) -> List[str]:
        seed = self.seed.to_bytes(8, "big")
        day_be = i64(day, "day").to_bytes(8, "big", signed=True)
        ranked = sorted(
            (blake3(WINDOW_PICK_DOMAIN, seed, day_be, c.encode("utf-8")), c.encode("utf-8"), c)
            for c in set(self.cells)
        )
        return [c for _, _, c in ranked[: self.per_day]]


def read_deck(v: Any) -> Any:
    """The `deck` object of `GET /v1/rlvr/decks` as a `Deck` or a
    `WindowDeck`, by its shape."""
    if isinstance(v, dict) and "window_days" in v:
        return WindowDeck.from_value(v)
    return Deck.from_value(v)
