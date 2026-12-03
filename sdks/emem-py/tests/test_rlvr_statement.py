"""Does the Python port check the statements a node signs as the Rust crate
does? `vectors/rlvr/statement.json` is written by
`crates/emem-rlvr/tests/statement.rs`: one statement per status, with its
canonical bytes, its digest and a signature under a known key.
"""

from __future__ import annotations

import json
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

try:
    import cryptography  # noqa: F401

    HAVE_CRYPTO = True
except ImportError:  # pragma: no cover
    HAVE_CRYPTO = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the statement vectors would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires blake3")
needs_crypto = pytest.mark.skipif(not HAVE_CRYPTO, reason="requires the `signing` extra")

from ememdev.rlvr.statement import STATUSES, V, canonical, digest, verify_statement  # noqa: E402

GOLDEN = json.loads(
    (pathlib.Path(__file__).parent / "vectors" / "rlvr" / "statement.json").read_text("utf-8")
)
CASES = GOLDEN["cases"]
IDS = [c["statement"]["status"] for c in CASES]


def test_the_vectors_cover_every_status():
    assert GOLDEN["v"] == V
    assert tuple(IDS) == STATUSES


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_bytes_and_the_digest_are_the_crates(case):
    assert canonical(case["statement"]) == case["canonical"].encode("utf-8")
    assert digest(case["statement"]).hex() == case["digest_hex"]


@needs_crypto
@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_statement_holds_under_the_node_that_signed_it(case):
    v = verify_statement(case, GOLDEN["node"])
    assert v.ok and v.status == "holds", v.why


@needs_crypto
@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_changed_field_or_signature_does_not_hold(case):
    for field, value in (("at", case["statement"]["at"] + 1), ("why", "another reason"), ("key", "a" * 52)):
        changed = {**case, "statement": {**case["statement"], field: value}}
        v = verify_statement(changed, GOLDEN["node"])
        assert not v.ok and v.status == "signature_rejected", (field, v)
    other = next(c for c in CASES if c is not case)
    v = verify_statement({**case, "sig_b32": other["sig_b32"]}, GOLDEN["node"])
    assert not v.ok and v.status == "signature_rejected"


def test_another_node_and_a_thing_that_is_no_statement_are_refused():
    case = CASES[0]
    v = verify_statement(case, "a" * 52)
    assert not v.ok and v.status in ("other_node", "not_a_statement")
    s = case["statement"]
    bad = [
        None,
        {},
        {"statement": s},
        {"statement": {k: v for k, v in s.items() if k != "why"}, "sig_b32": case["sig_b32"]},
        {"statement": {**s, "status": "scored"}, "sig_b32": case["sig_b32"]},
        {"statement": {**s, "leaf_index": True}, "sig_b32": case["sig_b32"]},
        {"statement": {**s, "v": "emem.rlvr.statement.v2"}, "sig_b32": case["sig_b32"]},
        {"statement": s, "sig_b32": case["sig_b32"][:-1]},
    ]
    for x in bad:
        v = verify_statement(x, GOLDEN["node"])
        assert not v.ok and v.status == "not_a_statement", x
