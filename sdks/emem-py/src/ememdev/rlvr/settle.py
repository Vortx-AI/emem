"""Whether a desk run gave an answer, kept apart from what it is paid.

    from ememdev.rlvr.settle import settle
    s = settle(episode)
    s.valid, s.reason      # did the run end with an answer that can be read
    s.pay, s.recipe        # by the second version of the family's pay

Never ask a pay whether a run was valid: count `valid`. A valid answer may be
wrong. `valid` speaks of the form alone, and `right` says the rest where a
family has one right answer.

A blank answer, "none" or NaN on the look desk is no answer, nor is a watch in
which every reply was refused. An empty object on the watch desk is one: it
says that nothing is to be reported.

The second versions are for new runs, named by whoever uses them. The first
ones stay the default of `ep.pay()`, and every stored pay and pass mark is by
the first. Pays by two versions are not to be compared.

- `scout_pay@2`, `audit_pay@2`, `watch_desk_pay@2`: a valid run is paid as by
  the first version. A run without an answer is paid `MARGIN` less than the
  least any valid run of that task can be paid.
- `look_desk_pay@2`: a right answer keeps at least 0.01, however much was
  read, so it is always paid more than a wrong one, which pays 0. A run without
  an answer pays -1.

Prices, weights and the stake are looked at first. One that is no whole number,
or is below 0, is refused with `ValueError`; so is a weight of 0. No model has
been trained with these versions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from .desk import Episode

__all__ = ["MARGIN", "PAY_2", "Settled", "check_terms", "least", "settle"]

MARGIN = 1.0
"""How far a run without an answer lies under the least valid pay."""
PAY_2 = {"watch": "watch_desk_pay@2", "scout": "scout_pay@2", "audit": "audit_pay@2", "look": "look_desk_pay@2"}


@dataclass(frozen=True)
class Settled:
    valid: bool
    """The run ended with an answer that can be read."""
    reason: str
    """Why it is not valid, or ""."""
    right: Optional[bool]
    """`look` alone: the answer is the sealed one, read and cited. Else None."""
    pay: float
    recipe: str


def _whole(v: Any, least_: int, what: str) -> None:
    if type(v) is not int or v < least_:
        raise ValueError(f"{what} is a whole number of {least_} or more, not {v!r}")


def check_terms(family: str, task: Mapping[str, Any]) -> None:
    """Raise `ValueError` for a price, weight, stake or limit of reads that no
    pay can be made with."""
    if family == "scout":
        _whole(task["reads_at_most"], 0, "reads_at_most")
        for p in task["places"]:
            _whole(p["price_hundredths"], 0, "a price")
    elif family == "audit":
        _whole(task["stake"], 0, "the stake")
        for x in task["lines"]:
            _whole(x["price_tenths"], 0, "a price")
            _whole(x["weight"], 1, "a weight")


def least(family: str, task: Mapping[str, Any]) -> float:
    """A pay that no valid run of the task goes below."""
    check_terms(family, task)
    if family == "scout":
        dearest = sorted((p["price_hundredths"] for p in task["places"]), reverse=True)[: task["reads_at_most"]]
        return -sum(dearest) / 100
    if family == "audit":
        lines = task["lines"]
        return -sum(10 * task["stake"] * x["weight"] + x["price_tenths"] for x in lines) / (10 * sum(x["weight"] for x in lines))
    return -1.0 if family == "watch" else 0.0


def settle(ep: Episode) -> Settled:
    """The flag and the pay of a run, by the second version of its family."""
    floor, why, recipe = least(ep.family, ep.task), ep.no_answer(), PAY_2[ep.family]
    if why:
        return Settled(False, why, None, floor - MARGIN, recipe)
    if ep.family != "look":
        return Settled(True, "", None, ep.pay(), recipe)
    right = ep.right()  # type: ignore[attr-defined]
    return Settled(True, "", right, max(1, 100 - ep.cost()) / 100 if right else 0.0, recipe)  # type: ignore[attr-defined]
