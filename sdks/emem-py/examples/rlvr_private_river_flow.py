"""Forecast tomorrow's river flow on rows you already have, in private.

Before you start, bring the gauge's daily values into emem as a source that a
feed keeps current (Sources, on your account page): a CSV with latitude,
longitude, time, value and unit. USGS daily values are public domain and fit.
A row's time must be the deck's target time on its day, 12:00 UTC below, or
within half an hour of it.

    EMEM_API_KEY=emk_... python examples/rlvr_private_river_flow.py \\
        --source <source id> --cell <the gauge's cell64> make
    EMEM_API_KEY=emk_... python examples/rlvr_private_river_flow.py commit
    EMEM_API_KEY=emk_... python examples/rlvr_private_river_flow.py score --key <pk8>

The key needs the rlvr.private scope, and nothing here is published. The
outcome is your own row, so each reward says that emem did not observe it.
"""

from __future__ import annotations

import argparse

from ememdev.rlvr import Http, evals

DECK = "my-river"


def make(http: Http, source: str, cell: str) -> None:
    deck = {
        "v": 1, "family": "flow.daily.quantiles", "band": "flow", "reader": f"own:{source}",
        "cells": [cell], "per_day": 1, "target_hour": 12, "half_window_s": 1800, "lead_hours": 24,
        "form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}},
        # The forecast to beat: the same days of the last ten years, in your rows.
        "reference": {"climatology": {"years": 10, "half_width_days": 7}},
        "scale": 1.0, "seed": 1,
    }
    body = {"visibility": "private", "deck": DECK, "new_deck": deck, "latency_s": 2 * 86_400}
    print(http.post_json("/v1/rlvr/commit", body)["deck"]["outcomes"]["says"])


def commit(http: Http) -> None:
    for item in evals.eval_set(DECK, visibility="private", http=http):
        # Put your model here. These three numbers only show the shape.
        forecast = {"quantiles": [80.0, 100.0, 140.0]}
        done = evals.commit(item, forecast, track="tools", http=http)
        print(item["metadata"]["target"], "locked at", done["lock"], "key", done["key"][:8])


def score(http: Http, key: str, day: str) -> None:
    items = evals.eval_set(DECK, day=day, visibility="private", open_only=False, http=http)
    for r in evals.score(items, key, http=http):
        print(r["status"], "reward", r["reward"], "outcome", r["outcome"], "-", r["outcome_says"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("do", choices=["make", "commit", "score"])
    p.add_argument("--source", default="")
    p.add_argument("--cell", default="")
    p.add_argument("--key", default="", help="the committing key's first 8 characters")
    p.add_argument("--day", default="", help="the day of the task, YYYY-MM-DD")
    a = p.parse_args()
    need = {"make": ("source", "cell"), "score": ("key", "day")}.get(a.do, ())
    missing = [f"--{n}" for n in need if not getattr(a, n)]
    if missing:
        p.error(f"{a.do} needs {' and '.join(missing)}")
    http = Http()
    if a.do == "make":
        make(http, a.source, a.cell)
    elif a.do == "commit":
        commit(http)
    else:
        score(http, a.key, a.day)
