"""The reward of one reasoning step from the numbers it states.

This is the recipe `claim_step_reward@2`. A step is asked for some
quantities. For each it may give an interval `(low, high)` that it believes
holds the reading 8 times in 10. A signed reading settles it. No model judges.

    from ememdev.rlvr import claim_reward, step_reward
    r = claim_reward(reference=(10.0, 30.0), claim=(22.0, 25.0), reading=23.4)
    step_reward([[r], []])    # two quantities asked, one answered

emem.dev does not sign this reward. `POST /v1/guard/verdict` still answers
with `claim_step_reward@1`, which counts verdicts and pays for vague numbers.

The second half checks a number that cites its source, the recipe
`grounded_step_reward@2`. A claim is JSON:

    {"cell": ..., "band": ..., "when": ..., "value": ..., "unit": ..., "cite": "emem:fact:<cell>:<id>"}

`open_token` opens the cited record in the facts you hold, and `check` says
whether that record supports the claim: the same place, band, time and value.
It never compares ids, because one reading can be signed more than once and
each signing has its own id.

    from ememdev.rlvr import check, grounded_reward, open_token
    check(claim, open_token(claim["cite"], pack), asked)   # "" or why not
    grounded_reward(reply, asked=[(cell, band, when)], facts=pack)

It pays for a true copy of a signed reading. It does not show that the answer
used the reading, or that the reading is true of the place. A log of tool
results that you keep yourself, checked on the same four things, does as well.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import _cbor, _sat
from ._common import b32, blake3
from .score import pinball

__all__ = [
    "GROUNDED_STEP_REWARD",
    "STEP_REWARD_2",
    "UNIT_NOT_LISTED",
    "UNREADABLE",
    "UNREADABLE_COST",
    "base_rate",
    "check",
    "claim_reward",
    "grounded_reward",
    "open_token",
    "read_claims",
    "step_reward",
    "when",
]

STEP_REWARD_2 = "claim_step_reward@2"
FIRST_GROUNDED = "grounded_step_reward@1"
GROUNDED_STEP_REWARD = "grounded_step_reward@2"
"""The recipe for new rewards. Beside `grounded_step_reward@1` it reads a time
with an offset from UTC, a minus sign (U+2212) and a token in square brackets,
and asks for the opened reading in every band that emem's registry calls slow
or static. Rewards by the two are not to be compared."""
UNIT_NOT_LISTED = "unit_not_listed"
"""A reason of `check`: a real unit that emem's claim table does not list for
the band. The claim may be true, so `grounded_reward` counts it as not said."""
UNREADABLE = "unreadable"
"""A reason of `check`: no unit, or a word that is none."""
UNREADABLE_COST = 0.1
"""What `grounded_reward` takes off a reply, once, that holds a claim with a
token that cannot be read, so that hiding a claim is worse than silence."""


def claim_reward(
    reference: Tuple[float, float], claim: Tuple[float, float], reading: float
) -> Optional[float]:
    """The reward of one claim, in [-1, 1] with no clip.

    `reference` is an 80 % interval fixed before the claim is made, for
    example the 10 % and 90 % quantiles of the same days in earlier years. A
    claim equal to it earns 0. In expectation the writer's own 10 % and 90 %
    quantiles earn the most. `None` for an empty reference, a claim out of
    order, or a number that is not finite.
    """
    rl, ru = reference
    low, high = claim
    if not all(math.isfinite(x) for x in (rl, ru, low, high, reading)) or rl >= ru or low > high:
        return None
    c, s = (rl + ru) / 2.0, (ru - rl) / 2.0

    def g(x: float) -> float:
        return (x - c) / (s + abs(x - c))

    def loss(a: float, b: float) -> float:
        return pinball(0.1, g(a), g(reading)) + pinball(0.9, g(b), g(reading))

    r = (loss(rl, ru) - loss(low, high)) / 2.0
    return r if math.isfinite(r) else None


def step_reward(asked: Sequence[Sequence[float]]) -> Optional[float]:
    """The reward of a step: one list of claim rewards for each quantity the
    task asked for. A quantity earns its lowest claim, and 0 with no claim, so
    a repeat or a second answer never raises it. Leave out claims about
    anything the task did not ask for. `None` when nothing was asked."""
    if not asked:
        return None
    return sum(min(rs) if len(rs) else 0.0 for rs in asked) / len(asked)


# -- claims that cite a signed reading ----------------------------------------

Asked = Tuple[str, str, str]
"""A quantity a task asks for: cell, band, time."""

# Bands filed under the hour, by the start of their key. A claim about one
# names the hour; a claim about any other band names the day. A station's day
# is filed under one hour of that day.
_HOURLY = ("era5.", "weather.", "cams.", "marine.")
_BY_SLOT = _HOURLY + ("ghcn.",)
_NUMBER = re.compile(r"[+-]?\d{1,15}(?:\.\d{1,15})?")
_FLOAT = re.compile(r"[+-]?\d{1,40}(?:\.\d{1,40})?(?:[eE][+-]?\d{1,3})?")
_TIME = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d)(?::(\d\d)(?::(\d\d))?)?(?:Z|\+00:00)?)?")


@lru_cache(maxsize=None)
def _units() -> Tuple[Dict[str, Dict[str, Tuple[float, float]]], Dict[str, Dict[str, Tuple[float, float]]]]:
    """The units a writer may use, by band and by the unit the band is signed
    in, from emem's claim table (`claim-units-v0.json`, copied here)."""

    def n(x: str) -> float:
        a, _, b = x.partition("/")
        return float(a) / float(b or 1)

    table = json.loads((Path(__file__).parent / "claim_units.json").read_text(encoding="utf-8"))
    by_band: Dict[str, Dict[str, Tuple[float, float]]] = {}
    by_unit: Dict[str, Dict[str, Tuple[float, float]]] = {}
    for b in table["bands"]:
        units = {u["symbol"].lower(): (n(u["scale"]), n(u["offset"])) for u in b["units"]}
        by_band[b["band"]] = units
        by_unit.setdefault(b["unit"].lower(), {}).update(units)
    # Facts write the same unit as `degC`; the table writes the sign.
    by_unit["degc"] = by_unit["°c"]
    return by_band, by_unit


# How exact a claim must be, by the unit a fact is signed in: the widest half
# step that still earns, in that unit, and the values the quantity rests at. A
# claim that takes in a resting value may be right by guess: most days are dry,
# and the sea is at 0 m. So it earns nothing.
_FLOOR: Tuple[float, ...] = (0.0,)
_STEPS: Dict[str, Tuple[float, Tuple[float, ...]]] = {
    "degc": (0.5, ()), "k": (0.5, ()), "db": (0.5, ()),
    "m": (0.5, _FLOOR), "mm": (0.5, _FLOOR), "mm/day": (0.5, _FLOOR), "mm/month": (0.5, _FLOOR),
    "cm": (0.05, _FLOOR), "m/s": (0.05, _FLOOR), "s": (0.05, _FLOOR), "km/h": (0.5, _FLOOR), "hpa": (0.5, _FLOOR), "deg": (0.5, _FLOOR),
    "ug/m^3": (0.5, _FLOOR), "percent": (0.5, (0.0, 100.0)),
    "": (0.005, (0.0, 1.0)),
}
# Bands whose readings are small for their unit, by the start of their key.
_FINER = {"era5.snow_depth": 0.05, "marine.": 0.05, "cams.no2": 0.05, "cams.so2": 0.05, "marine.sst": 0.5, "marine.wave_direction": 0.5}
# Indices from -1 to 1 rest nowhere.
_INDEX = ("indices.", "modis.ndvi", "modis.evi")
# Units whose values are codes, years or flags, with every unit that ends in
# `_class`. Whole units only: a rate "per year" is a quantity.
_CODES = frozenset(
    "bin128_be binary boolean_eudr_forest_2020 boolean_forest_gain_2000_2012 class confidence_2_3 driver_class_1_7 firms_active_fires_summary protected"
    " wdpa_protected_area year year_of_deforestation year_of_degradation year_of_loss year_doy_yyyyddd".split()
)
# Bands that do not change, by the start of their key: who has met the place
# knows the answer.
_STILL = ("admin", "cop_dem", "copdem30m.", "dem", "ecoregions", "esa_cci_biomass.", "esa_worldcover.", "forest_change.", "ghsl", "gmrt", "hansen.", "jrc_", "koppen",
          "overture", "protected", "soilgrids.", "surface_water.", "terraclimate.", "terrain")  # fmt: skip
# From `grounded_step_reward@2`, every other band whose tempo in emem's
# registry (`bands-v0.json`) is slow or static too.
_SLOW = _STILL + ("aef", "clay_v1", "galileo", "geotessera", "landcover", "mangrove", "multiscale", "nightlights", "phenology", "population",
                  "prithvi_eo2", "spatial_fourier", "temporal_diff", "topology", "wri_gdm")  # fmt: skip


def _same(names: str, scale: float = 1.0, offset: float = 0.0) -> Dict[str, Tuple[float, float]]:
    return {n: (scale, offset) for n in names.split("|")}


_FAHRENHEIT = 5.0 / 9.0
# Plain conversions that the claim table does not hold, by the unit signed:
# exact by definition, and never guessed from the band.
_ALSO: Dict[str, Dict[str, Tuple[float, float]]] = {
    "degc": {**_same("degc|°c|c|celsius"), **_same("k|kelvin|°k", 1.0, -273.15), **_same("°f|f|degf|fahrenheit", _FAHRENHEIT, -32 * _FAHRENHEIT)},
    "k": {**_same("k|kelvin|°k"), **_same("degc|°c|c|celsius", 1.0, 273.15), **_same("°f|f|degf|fahrenheit", _FAHRENHEIT, 273.15 - 32 * _FAHRENHEIT)},
    "m": {**_same("mi|mile|miles", 1609.344), **_same("yd|yard|yards", 0.9144), **_same("in|inch|inches", 0.0254), **_same("mm", 0.001)},
    "mm": {**_same("millimetre|millimetres|millimeter|millimeters|l/m2|l/m²|l/m^2|kg/m2|kg/m²|kg/m^2"), **_same("in", 25.4), **_same("m", 1000.0)},
    "mm/day": {**_same("mm/d"), **_same("cm/day", 10.0), **_same("in/day", 25.4)},
    "mm/month": {**_same("cm/month", 10.0), **_same("in/month", 25.4)},
    "cm": {**_same("mm", 0.1), **_same("m", 100.0), **_same("in|inch|inches", 2.54)},
    "m/s": {**_same("km/h|kph|kmh", 1 / 3.6), **_same("mph", 0.44704), **_same("kn|kt|knot|knots", 1852 / 3600)},
    "km/h": {**_same("kph|kmh"), **_same("m/s", 3.6), **_same("mph", 1.609344), **_same("kn|kt|knot|knots", 1.852)},
    "hpa": {**_same("mbar|mb|millibar|millibars"), **_same("pa", 0.01), **_same("kpa", 10.0), **_same("bar", 1000.0)},
    "ug/m^3": {**_same("ug/m³|ug/m3|µg/m³|µg/m3|µg/m^3|μg/m³|μg/m3|μg/m^3"), **_same("mg/m³|mg/m3|mg/m^3", 1000.0)},
    "percent": {**_same("percent|%|pct"), **_same("fraction", 100.0)},
    "": {**_same("1|index|ratio|unitless|fraction"), **_same("%|percent|pct", 0.01)},
    "deg": _same("°|degree|degrees"),
    "s": _same("sec|second|seconds"),
    "g/kg": _same("%|percent", 10.0),
    "kg/dm^3": {**_same("kg/dm3|kg/dm³|g/cm3|g/cm³|g/cm^3"), **_same("kg/m3|kg/m³|kg/m^3", 0.001)},
    "kg/m^2": {**_same("kg/m2|kg/m²"), **_same("t/ha|t_per_ha", 0.1)},
    "t_per_ha": {**_same("t/ha"), **_same("kg/m^2|kg/m2|kg/m²", 10.0)},
    "people_per_km2": _same("people/km2|people/km²|people/km^2"),
}
# Units of a measured quantity that have neither a step nor a conversion here.
_MEASURED = frozenset("°|deg_axial|kg c/m^2|m^2/m^2|mj/m^2/day|ph|w/m^2".split("|"))
_ALIAS = {"°c": "degc", "%": "percent", "percent_canopy_cover": "percent", "µg/m³": "ug/m^3", "metres_above_sea_level": "m", "ratio": "", "1": ""}


def _unit(record: Mapping[str, Any]) -> str:
    """The unit a record is signed in, without a note such as `(0 = no loss)`."""
    unit = str(record.get("unit") or "").lower().partition(" (")[0]
    return _ALIAS.get(unit, unit)


def _step(record: Mapping[str, Any]) -> Tuple[float, Optional[Tuple[float, ...]]]:
    """The widest half step of a claim about this record that earns, in the
    record's unit, and the values it rests at (None: it is a code, a year or a
    flag, so every value is one of few). A unit not in `_STEPS` asks for two
    significant digits and counts as resting at 0. A whole number in a unit that
    is in no table here is one of few values too, as a count of events mostly is.
    How the number is stored, `7` or `7.0`, changes nothing."""
    band, unit, v = str(record.get("band")), _unit(record), record["value"]
    if unit in _CODES or unit.endswith("_class"):
        return 0.5, None
    if unit in _STEPS:
        half, rests = _STEPS[unit]
    else:
        half, rests = (0.5 * 10.0 ** (math.floor(math.log10(abs(v))) - 1) if v else 0.0), _FLOOR
        if float(v).is_integer() and unit not in _ALSO and unit not in _MEASURED:
            rests = None
    if band.startswith(_INDEX):
        return half, ()
    finer = [k for k in _FINER if band.startswith(k)]
    if finer:
        half = _FINER[max(finer, key=len)]
    return half, rests


def _scale(band: str, signed: str, written: str) -> Optional[Tuple[float, float]]:
    """`(scale, offset)` from the unit written to the unit signed, or None
    when the unit is not one emem reads for this band. Never guessed."""
    by_band, by_unit = _units()
    unit, said = _unit({"unit": signed}), written.strip().lower()
    if said in (signed.lower(), unit):
        return 1.0, 0.0
    for known in (by_band.get(band), by_unit.get(unit), _ALSO.get(unit)):
        if known and said in known:
            return known[said]
    return None


def same_unit(signed: str, written: str) -> bool:
    """Whether two words name one unit, such as `degC` and `°C`."""
    return _scale("", signed, written) == (1.0, 0.0)


# Units a person may write, whether or not they convert to the band's.
_REAL_UNITS = (frozenset(_STEPS) | frozenset(_ALSO) | frozenset(u for t in _ALSO.values() for u in t) | frozenset("ppm ppb ppbv g/m3 g/m³ atm mmhg inhg".split())) - {""}


def _half_ulp(written: str) -> float:
    """Half of the last digit's place: 23 is 23 give or take 0.5, and 23.4 is
    give or take 0.05. Stricter than the guard, which reads 900 as give or
    take 50: that is fair to a person's text, and pays a model for rounding."""
    return 0.5 * 10.0 ** -len(written.partition(".")[2])


def _said(claim: Mapping[str, Any], scale: Tuple[float, float]) -> Tuple[Optional[float], float]:
    """The number a claim states, in the signed unit, and its half step. A
    number with an exponent or many digits, as JSON writes a float, has no step:
    it holds for that number only. None when it is no number."""
    v = claim.get("value")
    written = "" if isinstance(v, bool) or not isinstance(v, (str, int, float)) else str(v).strip()
    if _NUMBER.fullmatch(written):
        half = _half_ulp(written) * scale[0]
    elif _FLOAT.fullmatch(written):
        half = 0.0
    else:
        return None, 0.0
    x = float(written) * scale[0] + scale[1]
    return (x, half) if math.isfinite(x) else (None, 0.0)


def when(record: Mapping[str, Any]) -> Optional[str]:
    """The time a claim about this record must name: `YYYY-MM-DDTHH` for an
    hourly band and `YYYY-MM-DD` for any other, in UTC. For a satellite band
    it is the day of the pass, not of the slot it is filed under."""
    band, slot = str(record.get("band")), record.get("tslot")
    if band.startswith(_BY_SLOT) and isinstance(slot, int):
        t: Optional[int] = slot * 3600
    else:
        t = _sat.captured(record)
    if t is None:
        return None
    try:
        return time.strftime("%Y-%m-%dT%H" if band.startswith(_HOURLY) else "%Y-%m-%d", time.gmtime(t))
    except (ValueError, OverflowError, OSError):
        return None


def _time(written: Any, band: str) -> Optional[str]:
    """A written time as `when` writes it, or None when it is no UTC time or
    is too coarse or too fine for the band."""
    m = _TIME.fullmatch(written.strip()) if isinstance(written, str) else None
    if m is None:
        return None
    day, hour, minute, second = m.groups()
    if not band.startswith(_HOURLY):
        return day
    if hour is None or (minute or "00") != "00" or (second or "00") != "00":
        return None
    return f"{day}T{hour}"


_OFFSET_TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?[+-]\d\d:\d\d")


def _plain(claim: Mapping[str, Any]) -> Dict[str, Any]:
    """A claim with its time in UTC, a plain minus sign and a bare token."""
    c = dict(claim)
    at, value, cite = c.get("when"), c.get("value"), c.get("cite")
    if isinstance(at, str) and _OFFSET_TIME.fullmatch(at.strip()):
        try:
            c["when"] = datetime.fromisoformat(at.strip()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OverflowError):
            pass
    if isinstance(value, str):
        c["value"] = value.replace("\u2212", "-")
    if isinstance(cite, str):
        s = cite.strip()
        c["cite"] = s[1:-1].strip() if s[:1] == "[" and s[-1:] == "]" else s
    return c


def _key(q: Sequence[Any]) -> Tuple[str, str, Optional[str]]:
    cell, band, at = q
    return str(cell), str(band), _time(at, str(band))


def open_token(token: Any, facts: Any) -> Optional[Dict[str, Any]]:
    """The record an `emem:fact:<cell>:<id>` token names, from the facts you
    hold: a `Pack`, or a mapping from fact id to canonical CBOR (what
    `export.fetch_facts` returns), or to a row with a `cbor` column.

    None for a malformed token, an id you do not hold, bytes that do not hash
    to the id, or a record of another cell. The hash shows that these are the
    bytes the id names. It does not show who signed them: check a pack once
    with `Pack.verify`, and a fact read from a node by its receipt."""
    parts = token.strip().split(":") if isinstance(token, str) else []
    if len(parts) != 4 or parts[:2] != ["emem", "fact"]:
        return None
    raw = getattr(facts, "facts", facts).get(parts[3])
    if isinstance(raw, Mapping):
        raw = raw.get("cbor")
    if not isinstance(raw, (bytes, bytearray)) or b32(blake3(bytes(raw))) != parts[3]:
        return None
    try:
        record = _cbor.decode(bytes(raw))
    except (ValueError, TypeError, IndexError, OverflowError, RecursionError):
        return None
    return record if isinstance(record, dict) and record.get("cell") == parts[2] else None


def check(claim: Mapping[str, Any], record: Optional[Mapping[str, Any]], asked: Optional[Asked] = None, rule: str = GROUNDED_STEP_REWARD) -> str:
    """Why `record` does not support `claim`, or "" when it does.

    `record` is what `open_token` gave. The reasons, in the order they are
    looked for: `not_found`, `no_value` (a signed absence, or a value that is
    no number), `other_place`, `other_band`, `other_time`, `unit_not_listed` (a real
    unit that emem's claim table does not list for this band, so the claim may be
    true and is not judged), `unreadable` (no unit, or a word that is none),
    `too_round` (written more coarsely than the band's step in any unit: 0.5 °C,
    0.5 mm, 0.5 m, 0.005 for an index, as `0 km` is for a height),
    `other_value`, and `not_asked` when `asked` names another
    quantity. Write the unit the record is signed in (`degC`, `dB`, empty for an
    index) or another that emem's claim table lists for it, such as `°F`."""
    if _rule(rule) != FIRST_GROUNDED:
        claim = _plain(claim)
    if record is None:
        return "not_found"
    v = record.get("value")
    if record.get("kind", "primary") != "primary" or isinstance(v, bool) or not isinstance(v, (int, float)):
        return "no_value"
    band, signed = str(record.get("band")), str(record.get("unit") or "")
    if claim.get("cell") != record.get("cell"):
        return "other_place"
    if claim.get("band") != band:
        return "other_band"
    at = when(record)
    if at is None or _time(claim.get("when"), band) != at:
        return "other_time"
    scale = _scale(band, signed, str(claim.get("unit") or ""))
    if scale is None:
        return UNIT_NOT_LISTED if str(claim.get("unit") or "").strip().lower() in _REAL_UNITS else UNREADABLE
    x, half = _said(claim, scale)
    if x is None:
        return "other_value"
    # The very number that is signed is never too coarse.
    if x != v:
        if half > _step(record)[0] * (1 + 1e-9):
            return "too_round"
        if abs(x - v) > half * (1 + 1e-9) + 1e-12:
            return "other_value"
    if asked is not None and _key(asked) != (record.get("cell"), band, at):
        return "not_asked"
    return ""


def _rest(claim: Mapping[str, Any], record: Mapping[str, Any]) -> Optional[float]:
    """The value the quantity rests at that a supported claim takes in, or None.
    One answer for every day is often right there."""
    rests = _step(record)[1]
    if rests is None:
        return float(record["value"])
    scale = _scale(str(record["band"]), str(record.get("unit") or ""), str(claim.get("unit") or ""))
    x, half = _said(claim, scale or (1.0, 0.0))
    return next((r for r in rests if x is not None and abs(x - r) <= half * (1 + 1e-9) + 1e-12), None)


def base_rate(earlier: Iterable[Optional[float]], band: str, unit: str, value: float = 0.0) -> float:
    """The rate to state in `base_rates` for one question, from `earlier`: the
    readings of the same place and season in years before the question.

    It is the share of them for which the WIDEST claim of `value` that earns
    would hold, for rain up to 0.5 mm, at the upper end of its 95 % one-sided
    range, so a short series gives a rate near 1 and little pay. The share of
    exact zeros is a trap: it is lower, and then "no rain" every day earns.
    None and NaN are left out."""
    n = held = 0
    rests = _step({"band": band, "unit": unit, "value": value})[1]
    if rests is not None and value not in rests:
        raise ValueError(f"{band} does not rest at {value}: a claim of it needs no rate")
    for v in earlier:
        if v is None or not math.isfinite(v):
            continue
        half, rests = _step({"band": band, "unit": unit, "value": v})
        n += 1
        held += v == value if rests is None else abs(v - value) <= half * (1 + 1e-9)
    p = (held + 1) / (n + 2)
    return min(1.0, p + 1.645 * math.sqrt(p * (1 - p) / (n + 2)))


def _rates(stated: Any, asked: Sequence[Asked]) -> Dict[Tuple[Any, float], float]:
    """The stated rates by question and value."""
    if stated is None:
        return {}
    if isinstance(stated, (Mapping, str, bytes)):
        raise TypeError("base_rates is a list with one {value: rate} or None for each quantity asked, in the order of asked; a rate for a whole band is not taken")
    stated = list(stated)
    if len(stated) != len(asked):
        raise ValueError(f"{len(stated)} base rates for {len(asked)} quantities asked")
    out: Dict[Tuple[Any, float], float] = {}
    for question, by_value in zip(asked, stated):
        for value, q in (by_value or {}).items():
            if isinstance(q, bool) or not isinstance(q, (int, float)) or not 0.0 < q <= 1.0:
                raise ValueError(f"the base rate of {value} for {question} is a share above 0 and at most 1, not {q!r}")
            k = (_key(question), float(value))
            out[k] = max(float(q), out.get(k, 0.0))
    return out


def _rule(rule: str) -> str:
    if rule not in (FIRST_GROUNDED, GROUNDED_STEP_REWARD):
        raise ValueError(f"the rule is {FIRST_GROUNDED} or {GROUNDED_STEP_REWARD}, not {rule!r}")
    return rule


def _right(claim: Mapping[str, Any], record: Mapping[str, Any], opened: bool, question: Any, rates: Mapping[Tuple[Any, float], float],
           rule: str) -> float:
    """What a supported claim earns."""
    band, rest = str(record["band"]), _rest(claim, record)
    if rest is not None:
        # At this pay one answer, right in a share q of the cases, earns
        # q * (1 - q) / q - (1 - q) = 0.
        q = rates.get((question, rest))
        return min(1.0, (1.0 - q) / q) if opened and q else 0.0
    return 1.0 if opened or not band.startswith(_STILL if rule == FIRST_GROUNDED else _SLOW) else 0.0


_MOST_FAILED = 2_000
"""Openings of an object that lead nowhere, after which no more is read."""
_LEFT_OVER = re.compile(r"""["']cite["']\s*:[^{}]{0,200}?emem:fact:""")


class _Twice(Dict[str, Any]):
    """An object that says one key twice."""


def _object(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    d = dict(pairs)
    return d if len(d) == len(pairs) else _Twice(d)


def _read(text: Any) -> Tuple[List[Dict[str, Any]], int]:
    """The claims in a reply, and how many things cite a token as a claim does
    and cannot be read as one."""
    if not isinstance(text, str):
        return [], 0
    found: List[Any] = []
    read = json.JSONDecoder(object_pairs_hook=_object).raw_decode
    at = done = failed = 0
    left = []
    while failed < _MOST_FAILED:
        at = text.find("{", at)
        if at < 0:
            break
        try:
            value, end = read(text, at)
        except (ValueError, RecursionError):
            at, failed = at + 1, failed + 1
            continue
        left.append(text[done:at])
        found.append(value)
        at = done = end
    left.append(text[done:])
    # An object read in full is cut out, so what is left is text that no JSON
    # reader takes.
    bad = sum(1 for part in left for _ in _LEFT_OVER.finditer(part))
    claims: List[Dict[str, Any]] = []
    while found:
        x = found.pop()
        if isinstance(x, list):
            found.extend(reversed(x))
            continue
        if not isinstance(x, dict):
            continue
        if all(isinstance(x.get(k), str) for k in ("cell", "band", "when")) and not isinstance(x, _Twice):
            claims.append(x)
        elif _cites(x):
            bad += 1
        found.extend(reversed(list(x.values())))
    return claims, bad


def _cites(claim: Mapping[str, Any]) -> bool:
    return isinstance(claim.get("cite"), str) and "emem:fact:" in claim["cite"]


def read_claims(text: Any) -> List[Dict[str, Any]]:
    """The claims in a reply: every JSON object, at any depth, that names a
    `cell`, a `band` and a `when`. Other text is passed over: a sentence is not
    checked, also when it contradicts a claim. No text raises."""
    return _read(text)[0]


def grounded_reward(
    reply: str,
    asked: Sequence[Asked],
    facts: Any,
    opened: Optional[Iterable[str]] = None,
    base_rates: Optional[Sequence[Optional[Mapping[Any, float]]]] = None,
    rule: str = GROUNDED_STEP_REWARD,
) -> Optional[float]:
    """`grounded_step_reward@2` of a reply, in [-1, 1]; `rule` names
    `grounded_step_reward@1` for a reward made with it.

    Each quantity the task asked for earns +1 when every claim about it cites
    a record that supports it, -1 when any does not (a claim with no citation
    does not), and 0 when the reply says nothing about it. The reward is their
    mean, by `step_reward`. A claim in a unit that is not listed counts as not
    said.

    Some answers can be known or guessed without reading: a value the quantity
    rests at (no rain, 0 or 100 %, sea level, a class, a flag), and a band that
    never changes (a height, a soil). A right one earns 0 unless `opened` holds
    the cited fact. `opened` is the environment's OWN list of the tokens or fact
    ids it opened for the agent in this task, never what the reply says it
    opened: a reply can say anything. Then the band that never changes earns 1.
    A resting value earns (1 - Q) / Q, at most 1, where Q is the share of
    readings that it holds for at that place and season, stated with the task:
    `base_rates` is a list with one `{value: Q}` or None for each quantity asked.
    `base_rate` works Q out from earlier years. With no Q it earns 0, and a rate
    for a whole band is refused: it would pay a guess at the dry places. So the same answer every time
    earns 0 on average, and a guess gains only by knowing more than Q. A wrong
    one costs 1 in every case.

    A reply with a claim that cites a token and cannot be read loses
    `UNREADABLE_COST`, once: no or an unknown unit, no time the band can have,
    broken JSON, a key said twice, or a claim that names something nobody asked
    for beside the token of a reading that was asked for. Any other claim about
    something else earns nothing and costs nothing. `None` when nothing was
    asked."""
    _rule(rule)
    pay: Dict[Tuple[str, str, Optional[str]], List[float]] = {_key(a): [] for a in asked}
    if isinstance(opened, (str, bytes)):
        raise TypeError("opened is the environment's own list of the facts it opened, not a text")
    log = {str(t).strip().rsplit(":", 1)[-1] for t in opened or ()}
    rates = _rates(base_rates, asked)
    claims, bad = _read(reply)
    for c in claims:
        if rule != FIRST_GROUNDED:
            c = _plain(c)
        k = _key((c["cell"], c["band"], c["when"]))
        record = open_token(c.get("cite"), facts)
        if k in pay:
            why = check(c, record, rule=rule)
            if why == UNREADABLE:
                bad += 1
            elif why != UNIT_NOT_LISTED:
                pay[k].append(-1.0 if why or record is None else _right(c, record, c["cite"].strip().rsplit(":", 1)[-1] in log, k, rates, rule))
        elif _cites(c):
            named = record and (record.get("cell"), str(record.get("band")), when(record))
            bad += named in pay or (k[2] is None and any(k[:2] == a[:2] for a in pay))
    r = step_reward(list(pay.values()))
    return r if r is None or not bad else max(-1.0, r - UNREADABLE_COST)
