"""A task: what is forecast, where, by when, and how it resolves.

A port of `crates/emem-rlvr/src/task.rs`. A forecast counts only if its
commit was anchored before `Task.lock`, and the lock is at or before the
start of the window an outcome must fall in, so every reading that can
resolve the task is valid at or after the lock.

The cid is BLAKE3 over the task's canonical CBOR, which this module writes
byte for byte as the Rust crate does (see `_cbor`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

from . import _cbor, _json, _serde
from ._common import (
    RustError,
    b32,
    blake3,
    f64,
    fdiv,
    i64,
    tdiv,
    text,
    total_key,
    u32,
    variant,
)

__all__ = [
    "VERSION",
    "VERSION_2",
    "MAX_LEVELS",
    "MIN_MEMBERS",
    "MAX_MEMBERS",
    "REWARD_2",
    "REWARD_3",
    "REWARD_4",
    "MAX_LATENCY_S",
    "MAX_CLIMATOLOGY_YEARS",
    "MAX_HALF_WIDTH_DAYS",
    "RewardRule",
    "Task",
    "Resolution",
    "Form",
    "Op",
    "Reference",
    "Reading",
    "TaskError",
]

VERSION = 1
"""The shape version of a task scored by `rlvr_reward@1`."""
VERSION_2 = 2
"""The shape version of a task that names its reward rule (`RewardRule`)."""
MAX_LEVELS = 19
MIN_MEMBERS = 2
MAX_MEMBERS = 100
REWARD_2 = "rlvr_reward@2"
REWARD_3 = "rlvr_reward@3"
"""`rlvr_reward@2`, but quantiles that decrease are sorted and then scored,
where @2 gives them the floor."""
REWARD_4 = "rlvr_reward@4"
"""Proposed, and named by no deck: every number held to the limits its rule
names, with no floor and no clip on a scored forecast (`score.check_limits`,
proofs/Emem/Limits.lean). `Task.validate` refuses it."""
MAX_LATENCY_S = 366 * 86_400
"""The longest publication delay an available persistence may name."""
MAX_CLIMATOLOGY_YEARS = 100
MAX_HALF_WIDTH_DAYS = 183
"""The least half width at which two yearly climatology windows overlap."""


class Op(str, Enum):
    """The comparison a probability task's event makes."""

    GT = "gt"
    GE = "ge"
    LT = "lt"
    LE = "le"

    def holds(self, value: float, threshold: float) -> bool:
        if self is Op.GT:
            return value > threshold
        if self is Op.GE:
            return value >= threshold
        if self is Op.LT:
            return value < threshold
        return value <= threshold

    @classmethod
    def from_value(cls, v: Any) -> "Op":
        name, p = _serde.variant(v, "Op")
        try:
            op = cls(name)
        except ValueError:
            raise ValueError(f"unknown variant `{name}`, expected one of gt, ge, lt, le") from None
        _serde.unit(name, p, "Op")
        return op


@dataclass(frozen=True)
class Resolution:
    """How the outcome is picked from the readings in the window.

    `nearest`: the reading nearest `target` (the smallest gap, then the
    earlier reading, then the smaller value); `first`: the first reading;
    `mean`, `max`, `min`: of every reading in the window."""

    kind: str
    target: Optional[int] = None

    KINDS = ("nearest", "first", "mean", "max", "min")

    def __post_init__(self) -> None:
        if self.kind not in self.KINDS:
            raise ValueError(f"unknown resolution {self.kind!r}")
        if self.kind == "nearest":
            object.__setattr__(self, "target", i64(self.target, "target"))
        elif self.target is not None:
            raise ValueError(f"a {self.kind} resolution has no target")

    @classmethod
    def nearest(cls, target: int) -> "Resolution":
        return cls("nearest", target)

    @classmethod
    def first(cls) -> "Resolution":
        return cls("first")

    @classmethod
    def mean(cls) -> "Resolution":
        return cls("mean")

    @classmethod
    def max(cls) -> "Resolution":
        return cls("max")

    @classmethod
    def min(cls) -> "Resolution":
        return cls("min")

    def to_value(self) -> Any:
        if self.kind == "nearest":
            return {"nearest": {"target": i64(self.target, "target")}}
        return self.kind

    @classmethod
    def from_value(cls, v: Any) -> "Resolution":
        name, p = _serde.variant(v, "Resolution")
        if name == "nearest":
            (target,) = _serde.struct(_serde.payload(name, p, "Resolution"), ["target"], "Resolution::Nearest")
            return cls.nearest(_json_i64(target, "target"))
        if name in cls.KINDS:
            _serde.unit(name, p, "Resolution")
            return cls(name)
        raise ValueError(f"unknown variant `{name}` of Resolution")


@dataclass(frozen=True)
class RewardRule:
    """How a version 2 task turns a score into a reward: `recipe` is
    `rlvr_reward@2` or `rlvr_reward@3`, `floor` the least reward a commit can earn (finite,
    below 0), which a malformed or unrevealed commit earns. `limits` is for
    the proposed `rlvr_reward@4` alone, and a rule without it has the bytes it
    always had: the values `[lo, hi]` every number is held to."""

    recipe: str
    floor: float
    limits: Optional[Tuple[float, float]] = None

    def __post_init__(self) -> None:
        text(self.recipe, "recipe")
        object.__setattr__(self, "floor", f64(self.floor, "floor"))
        if self.limits is not None:
            lo, hi = self.limits
            object.__setattr__(self, "limits", (f64(lo, "limits[0]"), f64(hi, "limits[1]")))

    def to_value(self) -> Any:
        out: Dict[str, Any] = {"recipe": self.recipe, "floor": self.floor}
        if self.limits is not None:
            out["limits"] = list(self.limits)
        return out

    @classmethod
    def from_value(cls, v: Any) -> "RewardRule":
        limits = None
        if isinstance(v, dict):
            if "limits" in getattr(v, "dups", ()):
                raise ValueError("duplicate field `limits`")
            limits = v.get("limits")
        elif isinstance(v, list) and len(v) == 3:
            v, limits = v[:2], v[2]
        recipe, floor = _serde.struct(v, ["recipe", "floor"], "RewardRule")
        if limits is not None:
            limits = _json_f64_list(limits, "limits")
            if len(limits) != 2:
                raise ValueError("invalid length, expected an array of length 2")
        return cls(_json_text(recipe, "recipe"), _json_f64(floor, "floor"), None if limits is None else tuple(limits))


@dataclass(frozen=True)
class Form:
    """What a forecast states: quantiles at `levels`, strictly increasing
    inside (0, 1); the probability that the outcome satisfies
    `op threshold`; or `members` draws (an ensemble, version 2 only)."""

    kind: str
    levels: Tuple[float, ...] = ()
    op: Optional[Op] = None
    threshold: Optional[float] = None
    members: Optional[int] = None

    def __post_init__(self) -> None:
        if self.kind == "quantiles":
            if isinstance(self.levels, (str, bytes)):
                raise TypeError("levels must be a sequence of numbers")
            object.__setattr__(self, "levels", tuple(f64(x, "level") for x in self.levels))
            if self.op is not None or self.threshold is not None:
                raise ValueError("a quantile form has no op or threshold")
        elif self.kind == "probability":
            object.__setattr__(self, "op", Op(self.op))
            object.__setattr__(self, "threshold", f64(self.threshold, "threshold"))
            if self.levels:
                raise ValueError("a probability form has no levels")
        elif self.kind == "ensemble":
            object.__setattr__(self, "members", u32(self.members, "members"))
            if self.levels or self.op is not None or self.threshold is not None:
                raise ValueError("an ensemble form has only members")
        else:
            raise ValueError(f"unknown form {self.kind!r}")
        if self.kind != "ensemble" and self.members is not None:
            raise ValueError(f"a {self.kind} form has no members")

    @classmethod
    def quantiles(cls, levels: Iterable[float]) -> "Form":
        return cls("quantiles", tuple(levels))

    @classmethod
    def probability(cls, op: Any, threshold: float) -> "Form":
        return cls("probability", (), Op(op), threshold)

    @classmethod
    def ensemble(cls, members: int) -> "Form":
        return cls("ensemble", members=members)

    def to_value(self) -> Any:
        if self.kind == "quantiles":
            return {"quantiles": {"levels": [f64(x, "level") for x in self.levels]}}
        if self.kind == "ensemble":
            return {"ensemble": {"members": u32(self.members, "members")}}
        return {"probability": {"op": Op(self.op).value, "threshold": f64(self.threshold, "threshold")}}

    @classmethod
    def from_value(cls, v: Any) -> "Form":
        name, p = _serde.variant(v, "Form")
        if name == "quantiles":
            (levels,) = _serde.struct(_serde.payload(name, p, "Form"), ["levels"], "Form::Quantiles")
            return cls.quantiles(_json_f64_list(levels, "levels"))
        if name == "probability":
            op, threshold = _serde.struct(
                _serde.payload(name, p, "Form"), ["op", "threshold"], "Form::Probability"
            )
            return cls.probability(Op.from_value(op), _json_f64(threshold, "threshold"))
        if name == "ensemble":
            (members,) = _serde.struct(_serde.payload(name, p, "Form"), ["members"], "Form::Ensemble")
            return cls.ensemble(_json_u32(members, "members"))
        raise ValueError(f"unknown variant `{name}` of Form")


@dataclass(frozen=True)
class Reference:
    """The forecast a reward is measured against: a climatology of the same
    days in past years, persistence (the last reading before the lock), or
    available persistence (the last reading valid before `lock - latency_s`,
    which a forecaster could hold at the lock)."""

    kind: str
    years: Optional[int] = None
    half_width_days: Optional[int] = None
    latency_s: Optional[int] = None

    def __post_init__(self) -> None:
        if self.kind == "climatology":
            object.__setattr__(self, "years", u32(self.years, "years"))
            object.__setattr__(self, "half_width_days", u32(self.half_width_days, "half_width_days"))
        elif self.kind == "persistence":
            if self.years is not None or self.half_width_days is not None:
                raise ValueError("persistence has no years or half width")
        elif self.kind == "available_persistence":
            if self.years is not None or self.half_width_days is not None:
                raise ValueError("persistence has no years or half width")
            object.__setattr__(self, "latency_s", u32(self.latency_s, "latency_s"))
        else:
            raise ValueError(f"unknown reference {self.kind!r}")
        if self.kind != "available_persistence" and self.latency_s is not None:
            raise ValueError(f"a {self.kind} reference has no latency")

    @classmethod
    def climatology(cls, years: int, half_width_days: int) -> "Reference":
        return cls("climatology", years, half_width_days)

    @classmethod
    def persistence(cls) -> "Reference":
        return cls("persistence")

    @classmethod
    def available_persistence(cls, latency_s: int) -> "Reference":
        return cls("available_persistence", latency_s=latency_s)

    def to_value(self) -> Any:
        if self.kind == "climatology":
            return {
                "climatology": {
                    "years": u32(self.years, "years"),
                    "half_width_days": u32(self.half_width_days, "half_width_days"),
                }
            }
        if self.kind == "available_persistence":
            return {"available_persistence": {"latency_s": u32(self.latency_s, "latency_s")}}
        return "persistence"

    @classmethod
    def from_value(cls, v: Any) -> "Reference":
        name, p = _serde.variant(v, "Reference")
        if name == "climatology":
            years, hw = _serde.struct(
                _serde.payload(name, p, "Reference"), ["years", "half_width_days"], "Reference::Climatology"
            )
            return cls.climatology(_json_u32(years, "years"), _json_u32(hw, "half_width_days"))
        if name == "persistence":
            _serde.unit(name, p, "Reference")
            return cls.persistence()
        if name == "available_persistence":
            (latency,) = _serde.struct(
                _serde.payload(name, p, "Reference"), ["latency_s"], "Reference::AvailablePersistence"
            )
            return cls.available_persistence(_json_u32(latency, "latency_s"))
        raise ValueError(f"unknown variant `{name}` of Reference")


@dataclass(frozen=True)
class Reading:
    """One signed reading of the task's band at its cell: when it is valid
    (Unix seconds) and its value."""

    valid: int
    value: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "valid", i64(self.valid, "valid"))
        object.__setattr__(self, "value", f64(self.value, "value"))

    def to_value(self) -> Any:
        return {"valid": self.valid, "value": self.value}

    @classmethod
    def from_value(cls, v: Any) -> "Reading":
        valid, value = _serde.struct(v, ["valid", "value"], "Reading")
        return cls(_json_i64(valid, "valid"), _json_f64(value, "value"))


class TaskError(RustError, ValueError):
    """A task that cannot be issued. Each case is a subclass named as the
    Rust `TaskError` variant: `TaskError.Version`, `TaskError.Window`, ..."""

    Version: type
    Window: type
    LockAfterWindow: type
    Target: type
    Levels: type
    Number: type
    Years: type
    Empty: type
    Reward: type
    Members: type
    ClimatologyWindow: type
    Latency: type


@variant(TaskError)
class _Version(TaskError):
    def __init__(self, v: int) -> None:
        super().__init__(f"shape version {v}, this reader knows {VERSION} and {VERSION_2}")
        self.v = v


@variant(TaskError)
class _Window(TaskError):
    def __init__(self) -> None:
        super().__init__("the window ends before it starts")


@variant(TaskError)
class _LockAfterWindow(TaskError):
    def __init__(self) -> None:
        super().__init__(
            "the lock is after the window starts, so an outcome could predate the forecast"
        )


@variant(TaskError)
class _Target(TaskError):
    def __init__(self) -> None:
        super().__init__("a nearest target outside the window")


@variant(TaskError)
class _Levels(TaskError):
    def __init__(self) -> None:
        super().__init__(
            f"quantile levels must be 1 to {MAX_LEVELS} values strictly increasing inside (0, 1)"
        )


@variant(TaskError)
class _Number(TaskError):
    def __init__(self) -> None:
        super().__init__(
            "a threshold or scale that is not a finite number, or a scale that is not positive"
        )


@variant(TaskError)
class _Years(TaskError):
    def __init__(self) -> None:
        super().__init__("a climatology of no years")


@variant(TaskError)
class _Empty(TaskError):
    def __init__(self) -> None:
        super().__init__("an empty cell, band or reader")


@variant(TaskError)
class _Reward(TaskError):
    def __init__(self) -> None:
        super().__init__(
            "a version 1 task names no reward rule and asks for no ensemble; a version 2 task names rlvr_reward@2 or @3 with a finite floor below 0"
        )


@variant(TaskError)
class _Members(TaskError):
    def __init__(self) -> None:
        super().__init__(f"an ensemble must have {MIN_MEMBERS} to {MAX_MEMBERS} members")


@variant(TaskError)
class _ClimatologyWindow(TaskError):
    def __init__(self) -> None:
        super().__init__(
            f"a climatology of more than {MAX_CLIMATOLOGY_YEARS} years, or a half width of "
            f"{MAX_HALF_WIDTH_DAYS} days or more, whose yearly windows overlap"
        )


@variant(TaskError)
class _Latency(TaskError):
    def __init__(self) -> None:
        super().__init__(f"an available persistence with a latency over {MAX_LATENCY_S} seconds")


def _fold_zero(f: float) -> float:
    return 0.0 if f == 0.0 else f


def fmax(a: float, b: float) -> float:
    """`f64::max`: NaN loses; -0.0 orders below +0.0, as the aarch64 FMAXNM
    instruction emem.dev runs on does (Rust leaves the zero case open)."""
    if math.isnan(a):
        return b
    if math.isnan(b):
        return a
    if a == b == 0.0:
        return a if math.copysign(1.0, a) > 0 else b
    return b if b > a else a


def fmin(a: float, b: float) -> float:
    """`f64::min`, with -0.0 below +0.0 (see `fmax`)."""
    if math.isnan(a):
        return b
    if math.isnan(b):
        return a
    if a == b == 0.0:
        return a if math.copysign(1.0, a) < 0 else b
    return b if b < a else a


@dataclass(frozen=True)
class Task:
    """One forecasting task. Field order is the CBOR and JSON field order."""

    v: int
    deck: str
    cell: str
    band: str
    reader: str
    window: Tuple[int, int]
    resolution: Resolution
    lock: int
    form: Form
    reference: Reference
    scale: float
    reward: Optional[RewardRule] = None
    """From shape version 2: the reward rule. A version 1 task has none, and
    its bytes hold no such field."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "v", u32(self.v, "v"))
        if self.reward is not None and not isinstance(self.reward, RewardRule):
            raise TypeError("reward must be a RewardRule or None")
        for name in ("deck", "cell", "band", "reader"):
            text(getattr(self, name), name)
        w = tuple(self.window)
        if len(w) != 2:
            raise ValueError("a window is two instants")
        object.__setattr__(self, "window", (i64(w[0], "window[0]"), i64(w[1], "window[1]")))
        if not isinstance(self.resolution, Resolution):
            raise TypeError("resolution must be a Resolution")
        object.__setattr__(self, "lock", i64(self.lock, "lock"))
        if not isinstance(self.form, Form):
            raise TypeError("form must be a Form")
        if not isinstance(self.reference, Reference):
            raise TypeError("reference must be a Reference")
        object.__setattr__(self, "scale", f64(self.scale, "scale"))

    def validate(self) -> None:
        """Raise the first `TaskError` case the task falls under."""
        if self.v not in (VERSION, VERSION_2):
            raise TaskError.Version(self.v)
        if not self.cell or not self.band or not self.reader:
            raise TaskError.Empty()
        if self.window[1] < self.window[0]:
            raise TaskError.Window()
        if self.lock > self.window[0]:
            raise TaskError.LockAfterWindow()
        if self.resolution.kind == "nearest":
            t = self.resolution.target
            if t < self.window[0] or t > self.window[1]:  # type: ignore[operator]
                raise TaskError.Target()
        if self.form.kind == "quantiles":
            levels = self.form.levels
            ok = (
                len(levels) > 0
                and len(levels) <= MAX_LEVELS
                and all(math.isfinite(x) and 0.0 < x < 1.0 for x in levels)
                and all(a < b for a, b in zip(levels, levels[1:]))
            )
            if not ok:
                raise TaskError.Levels()
        elif self.form.kind == "ensemble":
            if not MIN_MEMBERS <= self.form.members <= MAX_MEMBERS:  # type: ignore[operator]
                raise TaskError.Members()
        elif not math.isfinite(self.form.threshold):  # type: ignore[arg-type]
            raise TaskError.Number()
        if not math.isfinite(self.scale) or self.scale <= 0.0:
            raise TaskError.Number()
        r = self.reward
        if r is None:
            if self.v != VERSION or self.form.kind == "ensemble":
                raise TaskError.Reward()
        elif not (
            self.v == VERSION_2
            and r.recipe in (REWARD_2, REWARD_3)
            and r.limits is None
            and math.isfinite(r.floor)
            and r.floor < 0.0
        ):
            raise TaskError.Reward()
        if self.reference.kind == "climatology" and self.reference.years == 0:
            raise TaskError.Years()
        if self.reference.kind == "climatology" and (
            self.reference.years > MAX_CLIMATOLOGY_YEARS  # type: ignore[operator]
            or self.reference.half_width_days >= MAX_HALF_WIDTH_DAYS  # type: ignore[operator]
        ):
            raise TaskError.ClimatologyWindow()
        if self.reference.kind == "available_persistence" and self.reference.latency_s > MAX_LATENCY_S:  # type: ignore[operator]
            raise TaskError.Latency()

    def to_value(self) -> Any:
        """The task as serde writes it (a dict in field order)."""
        return {
            "v": self.v,
            "deck": self.deck,
            "cell": self.cell,
            "band": self.band,
            "reader": self.reader,
            "window": [self.window[0], self.window[1]],
            "resolution": self.resolution.to_value(),
            "lock": self.lock,
            "form": self.form.to_value(),
            "reference": self.reference.to_value(),
            "scale": self.scale,
            **({"reward": self.reward.to_value()} if self.reward is not None else {}),
        }

    def to_json(self) -> bytes:
        """Compact JSON, as `serde_json::to_vec` writes it."""
        return _json.dumps(self.to_value()).encode("utf-8")

    @classmethod
    def from_value(cls, v: Any) -> "Task":
        names = ["v", "deck", "cell", "band", "reader", "window", "resolution", "lock", "form", "reference", "scale"]
        f = dict(zip(names, _serde.struct(v, names, "Task")))
        window = f["window"]
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError("invalid length, expected an array of length 2")
        return cls(
            v=_json_u32(f["v"], "v"),
            deck=_json_text(f["deck"], "deck"),
            cell=_json_text(f["cell"], "cell"),
            band=_json_text(f["band"], "band"),
            reader=_json_text(f["reader"], "reader"),
            window=(_json_i64(window[0], "window"), _json_i64(window[1], "window")),
            resolution=Resolution.from_value(f["resolution"]),
            lock=_json_i64(f["lock"], "lock"),
            form=Form.from_value(f["form"]),
            reference=Reference.from_value(f["reference"]),
            scale=_json_f64(f["scale"], "scale"),
            reward=_optional_reward(v),
        )

    @classmethod
    def from_json(cls, data: Any) -> "Task":
        """Read a task from serde_json's JSON (bytes or text)."""
        return cls.from_value(_json.loads(data))

    def canonical_cbor(self) -> bytes:
        """Canonical CBOR: fields in declaration order, floats with negative
        zero folded to zero. Call `validate` first: a NaN has no canonical
        form here."""
        value = self.to_value()
        value["scale"] = _fold_zero(self.scale)
        if self.form.kind == "quantiles":
            value["form"]["quantiles"]["levels"] = [_fold_zero(x) for x in self.form.levels]
        elif self.form.kind == "probability":
            value["form"]["probability"]["threshold"] = _fold_zero(self.form.threshold)  # type: ignore[arg-type]
        if self.reward is not None and self.reward.limits is not None:
            value["reward"]["limits"] = [_fold_zero(x) for x in self.reward.limits]
        return _cbor.encode(value)

    def cid(self) -> str:
        """The task's content id: base32 of the BLAKE3 of its canonical CBOR."""
        return b32(blake3(self.canonical_cbor()))

    def in_time(self, anchored_at: int) -> bool:
        """Whether a commit anchored at `anchored_at` (an authority's genTime)
        was fixed in time: strictly before the lock."""
        return anchored_at < self.lock

    def resolve(self, readings: Sequence[Reading]) -> Optional[float]:
        """The outcome from the readings, or None when no reading falls in
        the window (the task is void: neither reward nor miss)."""
        inside = [
            r
            for r in readings
            if self.window[0] <= r.valid <= self.window[1] and math.isfinite(r.value)
        ]
        if not inside:
            return None
        inside.sort(key=lambda r: (r.valid, total_key(r.value)))
        kind = self.resolution.kind
        if kind == "nearest":
            t = self.resolution.target
            best = min(inside, key=lambda r: (abs(r.valid - t), r.valid, total_key(r.value)))  # type: ignore[operator]
            return best.value
        if kind == "first":
            return inside[0].value
        if kind == "mean":
            acc = -0.0
            for r in inside:
                acc += r.value
            return fdiv(acc, float(len(inside)))
        if kind == "max":
            acc = -math.inf
            for r in inside:
                acc = fmax(acc, r.value)
            return acc
        acc = math.inf
        for r in inside:
            acc = fmin(acc, r.value)
        return acc

    def centre(self) -> int:
        """The instant a climatology centres on: the nearest target, else the
        middle of the window (rounded toward zero, as Rust divides)."""
        if self.resolution.kind == "nearest":
            return self.resolution.target  # type: ignore[return-value]
        return self.window[0] + tdiv(self.window[1] - self.window[0], 2)


def _optional_reward(v: Any) -> Optional[RewardRule]:
    """The `reward` field serde reads as `#[serde(default)]`: absent or
    null in a map is None; a sequence of twelve has it last."""
    if isinstance(v, dict):
        r = v.get("reward")
    elif isinstance(v, list) and len(v) == 12:
        r = v[11]
    else:
        r = None
    return None if r is None else RewardRule.from_value(r)


def _json_u32(v: Any, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"invalid type for {what}, expected u32")
    return u32(v, what)


def _json_i64(v: Any, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"invalid type for {what}, expected i64")
    try:
        return i64(v, what)
    except ValueError:
        raise ValueError(f"invalid value for {what}, expected i64") from None


def _json_f64(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"invalid type for {what}, expected f64")
    try:
        f = float(v)
    except OverflowError:
        raise ValueError("number out of range") from None
    if math.isinf(f):
        raise ValueError("number out of range")
    return f


def _json_f64_list(v: Any, what: str) -> Tuple[float, ...]:
    if not isinstance(v, (list, tuple)):
        raise ValueError(f"invalid type for {what}, expected a list or a tuple of numbers, got {type(v).__name__}")
    return tuple(_json_f64(x, what) for x in v)


def _json_text(v: Any, what: str) -> str:
    if not isinstance(v, str):
        raise ValueError(f"invalid type for {what}, expected a string")
    return v
