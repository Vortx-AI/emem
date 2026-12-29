"""proofs/tables/buy_rule.json: what the proved definitions of proofs/Emem/BuyRule.lean do, against a plain second writing of the rule.

It checks the table and this file's own rule. No shipped program runs such rules yet: one that does must be held to the same table here.
"""

import json
from math import isqrt
from pathlib import Path

import pytest

TABLE = Path(__file__).resolve().parents[3] / "proofs" / "tables" / "buy_rule.json"


def left(link):
    return max(1, isqrt(10000 - link * link))


def run(c):
    """Returns the readings bought in order, the answer and the pay in 1/1000 point."""
    pooled, leftover, explained = c["switches"]
    wl, wp, wk, wm = c["numbers"][:4]
    at = {1: 0, 2: 1, 4: 2}[c["loss"]]
    base, need = c["numbers"][4 + at], c["numbers"][7 + at]
    worth = (lambda x: 100 - left(x)) if explained else (lambda x: x)
    bought, spent = [], 0
    while True:
        known = [(c["link_old"], c["old"])] + [(c["link"][j], c["value"][j]) for j in sorted(bought)]
        best = max(x for x, _ in known)
        if pooled:
            weight = sum(x * x for x, _ in known)
            estimate = sum(x**3 * v for x, v in known) // weight if weight else 0
        else:
            estimate = next(x * v for x, v in known if x == best)
        gap = estimate - 10 * c["line"]
        margin = min(100 * abs(gap) // (c["spread"] * (left(best) if leftover else 100)), 1000)
        points = {
            j: base + wl * worth(c["link"][j]) - wp * p - wk * worth(best) - wm * margin
            for j, p in enumerate(c["price"])
            if j not in bought and len(bought) < c["most_buys"] and spent + p <= c["budget"]
        }
        pick = min(points, key=lambda j: (-points[j], j), default=None)
        if pick is None or points[pick] <= 0:
            break
        bought.append(pick)
        spent += c["price"][pick]
    answer = "PASS" if margin < need else "YES" if gap > 0 else "NO"
    gain = 0 if answer == "PASS" else 1000 if (answer == "YES") == c["outcome"] else -1000 * c["loss"]
    return bought, answer, gain - spent


@pytest.mark.skipif(not TABLE.exists(), reason="the proofs folder is not part of the package")
def test_table():
    cases = json.loads(TABLE.read_text())
    assert len(cases) == 240
    for c in cases:
        assert run(c) == (c["bought"], c["answer"], c["pay"])
        n = c["numbers"]
        assert c["careful"] == (n[7] <= n[8] <= n[9])
        assert sum(c["price"][j] for j in c["bought"]) <= c["budget"]
