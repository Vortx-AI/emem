"""Read a satellite pass out of a signed fact.

A satellite fact is filed under a day or a 16-day slot, but its time
is the source's acquisition time, `sources[0].captured_at` (for a MODIS
composite, its start date).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

DAY = 86_400
# Scene classes `s2_scl_clear` drops: no data, saturated or defective, cloud
# shadow.
SCL_DROP = (0, 1, 3)
ARGS_SCL = 9


@dataclass(frozen=True)
class Spec:
    band: str
    reader: str
    also: Tuple[str, ...] = ()
    surface_filter: Optional[str] = None
    lookback_s: int = 60 * DAY


SPECS = (
    Spec("sentinel1_raw", "sentinel1_rtc_vv_db@1"),
    Spec("indices.ndsi", "sentinel2_l2a_indices_ndsi@1", surface_filter="s2_scl_clear"),
    Spec("indices.nbr", "sentinel2_l2a_indices_nbr@1", surface_filter="s2_scl_clear"),
    Spec("modis.ndvi_mean", "modis_pc_mod13q1_ndvi@1", also=("modis_ornl_subset@1",), lookback_s=64 * DAY),
)
BANDS = frozenset(s.band for s in SPECS)


def spec_for(band: str, reader: str) -> Optional[Spec]:
    return next((s for s in SPECS if (s.band, s.reader) == (band, reader)), None)


def unix(s: Any) -> Optional[int]:
    """An ISO 8601 instant in UTC as whole Unix seconds, the fraction cut."""
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?(?:Z|\+00:00)?)?", s.strip()) if isinstance(s, str) else None
    if m is None:
        return None
    y, mo, d, h, mi, se = (int(x or 0) for x in m.groups())
    return calendar.timegm((y, mo, d, h, mi, se))


def captured(fact: Mapping[str, Any]) -> Optional[int]:
    """When the pass was acquired, from the fact's first source."""
    sources = fact.get("sources")
    first = sources[0] if isinstance(sources, list) and sources else None
    return unix(first.get("captured_at")) if isinstance(first, Mapping) else None


def why_unusable(spec: Spec, fact: Mapping[str, Any]) -> Optional[str]:
    """Why the deck's surface filter drops the pass; None when it keeps it."""
    if spec.surface_filter is None:
        return None
    args = (fact.get("derivation") or {}).get("args")
    scl = args[ARGS_SCL] if isinstance(args, list) and len(args) > ARGS_SCL else None
    if isinstance(scl, bool) or not isinstance(scl, int):
        return "the fact carries no SCL class"
    return f"SCL {scl}" if scl in SCL_DROP else None


def ranges(spec: Spec, slots: Sequence[int]) -> List[Tuple[int, int]]:
    """The ranges a reference reads, from `record.reference_slots`: runs of
    slots no more than a day apart are one range with a day either side, and
    a lone slot looks back `lookback_s`."""
    runs: List[List[int]] = []
    for t in sorted(set(slots)):
        if runs and t - runs[-1][1] <= DAY:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    return [(a - spec.lookback_s, b) if a == b else (a - DAY + 1, b + DAY - 1) for a, b in runs]
