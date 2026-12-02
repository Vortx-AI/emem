"""Does the Python port re-derive a node-signed rlvr_reward@2 record?

`vectors/rlvr/reward_v2_record.json` holds a `GET /v1/rlvr/result` answer
from a test node (crates/emem-api-rest/src/rlvr.rs,
a_version_2_task_reads_the_cds_and_is_scored_by_reward_2) and the canonical
CBOR of every fact its record cites. `record.recheck_result` must re-derive
the record from those bytes, and must refuse it when any of them changes.
"""

from __future__ import annotations

import copy
import json
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the RLVR record check would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires the `signing` extra")

from ememdev.rlvr import record  # noqa: E402

V = json.loads((pathlib.Path(__file__).parent / "vectors" / "rlvr" / "reward_v2_record.json").read_text())
FACTS = {c: bytes.fromhex(h) for c, h in V["facts_cbor_hex"].items()}


def test_the_record_re_derives():
    r = record.recheck_result(V["result"], FACTS)
    assert r.holds, r.detail
    assert "rlvr_reward@2" in r.detail
    body = V["result"]["reward"]["body"]
    assert body["fn_key"] == "rlvr_reward@2"
    assert body["value"]["reward_rule"] == {"recipe": "rlvr_reward@2", "floor": -10.0}
    # The node's own check said the same.
    assert V["result"]["reward"]["check"]["holds"] is True


def test_a_changed_reward_fails():
    res = copy.deepcopy(V["result"])
    res["reward"]["body"]["value"]["reward"] += 0.01
    r = record.recheck_result(res, FACTS)
    assert not r.holds and "reward" in r.detail


def test_an_rlvr_reward_1_name_on_a_version_2_task_fails():
    res = copy.deepcopy(V["result"])
    res["reward"]["body"]["fn_key"] = "rlvr_reward@1"
    r = record.recheck_result(res, FACTS)
    assert not r.holds and "scored by rlvr_reward@2" in r.detail


def test_a_changed_fact_or_reveal_fails():
    body = V["result"]["reward"]["body"]
    outcome = body["inputs"][2].rsplit(":", 1)[-1]
    facts = dict(FACTS)
    facts[outcome] = facts[outcome][:-1] + bytes([facts[outcome][-1] ^ 1])
    assert not record.recheck_result(V["result"], facts).holds
    res = copy.deepcopy(V["result"])
    salt = res["proof_bundle"]["commit"]["reveal"]["salt_hex"]
    res["proof_bundle"]["commit"]["reveal"]["salt_hex"] = ("00" if salt[:2] != "00" else "01") + salt[2:]
    r = record.recheck_result(res, FACTS)
    assert not r.holds and "do not open" in r.detail


def test_reference_slots_are_the_rule():
    from ememdev.rlvr import _cbor
    from ememdev.rlvr.task import Task

    task = Task.from_value(_cbor.decode(bytes.fromhex(V["result"]["proof_bundle"]["task_cbor_hex"])))
    slots = record.reference_slots(task)
    assert len(slots) == 150 and all(s < task.lock and s % 86_400 == 12 * 3_600 for s in slots)
