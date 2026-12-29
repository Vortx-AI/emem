"""What the kit says, once, before a run on a deck that is not fit for
training. It is a warning only: nothing here refuses or changes a run.

The text comes from the server (`notice` of each deck in
`GET /v1/rlvr/decks`), so it can change without a new release of the kit. A
server that does not send the field, or no server at all, leaves the texts
below.
"""

from __future__ import annotations

import warnings
from dataclasses import replace
from typing import Any, Dict, Optional, Set

GUIDE = "https://emem.dev/docs/train-and-evaluate.html#which-task-set-to-train-on"

# The decks known today. The server's word goes before these.
KNOWN: Dict[str, str] = {
    "era5-t2m-72h": (
        "era5-t2m-72h clips its reward, so a forecast that is not honest can earn more: "
        f"evaluate with it, do not train on it. See {GUIDE}"
    ),
    "s2-ndsi-snow-7d": (
        "s2-ndsi-snow-7d can pay an overstated forecast more than an honest one where snow is rare: "
        f"evaluate with it, do not train on it. See {GUIDE}"
    ),
}

_said: Set[str] = set()


def _served(http: Any, deck: str) -> Optional[str]:
    """The server's notice for `deck`: None for a deck it says is fit. Raises
    when the server cannot be asked or does not say."""
    # The notice must not hold up the run it goes before.
    quick = replace(http, retries=0, timeout=min(http.timeout, 10.0))
    for d in quick.get_json("/v1/rlvr/decks").get("decks", []):
        if deck in (d.get("name"), d.get("cid")):
            return d["notice"]
    raise KeyError(deck)


def say_notice(deck: Optional[str], http: Any = None, stacklevel: int = 3) -> None:
    """Warn once in this process when `deck` is not fit for training. `http`
    is the client of a run that calls the server anyway; without it no call
    is made."""
    if not deck or deck in _said:
        return
    _said.add(deck)
    text = KNOWN.get(deck)
    if http is not None:
        try:
            text = _served(http, deck)
        except Exception:  # noqa: BLE001 - a notice never stops a run
            pass
    if isinstance(text, str) and text:
        warnings.warn(text, stacklevel=stacklevel)
