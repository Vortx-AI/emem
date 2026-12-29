"""The offline check against changes nobody chose: 400 true answers, each
with one leaf replaced, the same ones in every run.

No change to what a printed fact says may pass. The verdicts are stored, one
letter a change, and `sdks/emem-ts/test/changes.test.mjs` makes the same
changes and must reach the same letters, so the two clients cannot drift
apart on an input that no written case covers. After a deliberate change of
the rules or the cases: `python -m tests.test_verify_changes --write`.
"""

from __future__ import annotations

import copy
import json
import pathlib
import sys

from ememdev.verify import verify_facts

from .test_verify_facts import BYTES, VECTORS, pytestmark  # noqa: F401  (skips without the extra)

STORED = pathlib.Path(__file__).parent / "vectors/verify/changes.json"
SEED, COUNT = 7, 400
ANSWERS = ("recall", "node_recall", "node_polygon", "node_absence", "node_token", "node_ask")
SAYS = ("value", "unit", "band", "cell", "tslot", "signed_at", "fact_cid", "observed_at", "memory_token")
LETTERS = {"facts_verified": "v", "mismatch": "m", "not_in_receipt": "n", "malformed": "x", "signature_rejected": "s", "foreign_key": "f"}


def _leaves(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, (*path, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _leaves(v, (*path, i))
    else:
        yield path, node


def _other(old):
    if isinstance(old, bool):
        return not old
    if isinstance(old, str):
        return old[:-1]
    return None if old is None else old + 1


def _changes():
    state = SEED

    def pick(n):  # MINSTD: every product fits a double, so JavaScript draws the same
        nonlocal state
        state = state * 48271 % 2147483647
        return state % n

    key = VECTORS["responses"]["node_recall"]["receipt"]["responder_pubkey_b32"]
    while True:
        name = ANSWERS[pick(len(ANSWERS))]
        r = copy.deepcopy(VECTORS["responses"][name])
        leaves = list(_leaves(r))
        said = [x for x in leaves if x[0][-1] in SAYS]
        among = said if pick(10) < 7 else leaves
        path, old = among[pick(len(among))]
        new = [None, 9999, True, "", "x", [], {}, "2026-01-01", _other(old), _other(old)][pick(10)]
        if type(new) is type(old) and new == old:
            continue
        node = r
        for step in path[:-1]:
            node = node[step]
        node[path[-1]] = new
        yield path, old, new, verify_facts(r, BYTES, expected_key=None if name == "recall" else key)


def _run():
    letters = ""
    for path, old, new, v in _changes():
        in_a_fact = len(path) > 2 and path[-3] in ("facts", "merged_facts") and isinstance(path[-2], int)
        if in_a_fact and path[-1] in SAYS[:6] and (new is not None or path[-1] == "value"):
            assert not v.ok, f"{path}: {old!r} became {new!r} and passed"
        letters += LETTERS.get(v.state, "e")
        if len(letters) == COUNT:
            return letters


def test_no_changed_fact_passes_and_the_verdicts_are_the_stored_ones():
    assert _run() == json.loads(STORED.read_text())["states"]


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        sys.exit(__doc__)
    STORED.write_text(json.dumps({"seed": SEED, "states": _run()}, indent=1) + "\n")
