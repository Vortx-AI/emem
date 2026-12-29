"""The offline check, case by case: true answers pass, altered ones do not.

The cases are data (`vectors/verify/cases.json`), and the TypeScript client
runs the same file, so the two clients cannot drift apart without a red test.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import pathlib

import httpx
import pytest

from ememdev import Client
from ememdev.verify import (
    CRYPTO_AVAILABLE,
    EMEM_DEV_KEY,
    fact_ids,
    verify_facts,
    verify_receipt_offline,
)

if not CRYPTO_AVAILABLE and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("the signing extra is missing in CI, so nothing here would run")

pytestmark = pytest.mark.skipif(not CRYPTO_AVAILABLE, reason="requires the `signing` extra")

VECTORS = json.loads((pathlib.Path(__file__).parent / "vectors/verify/cases.json").read_text())
BYTES = {k: base64.b64decode(v) for k, v in VECTORS["signed_bytes"].items()}


def _response(case):
    r = copy.deepcopy(VECTORS["responses"][case["response"]])
    for path in case.get("delete", []):
        node = r
        for step in path[:-1]:
            node = node[step]
        del node[path[-1]]
    for path, value in case.get("set", []):
        node = r
        for step in path[:-1]:
            node = node[step]
        if isinstance(node, list) and path[-1] == len(node):
            node.append(value)
        else:
            node[path[-1]] = value
    return r


def _bytes(case):
    how = case.get("bytes")
    if how == "none":
        return None
    b = dict(BYTES)
    if how:
        for cid in how.get("drop", []):
            del b[cid]
        for cid in how.get("flip", []):
            b[cid] = b[cid][:-1] + bytes([b[cid][-1] ^ 1])
        if "swap" in how:
            b[how["swap"][0]] = BYTES[how["swap"][1]]
    return b


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_case(case):
    r, key = _response(case), case.get("expected_key")
    v = verify_facts(r, _bytes(case), expected_key=key)
    assert v.state == case["facts_state"], v.why
    assert v.ok is (case["facts_state"] == "facts_verified") is bool(v)
    assert v.values_checked is (v.ok and "node_absence" != case["response"])
    if "receipt_state" in case:
        w = verify_receipt_offline(r.get("receipt"), key)
        assert w.state == case["receipt_state"], w.why
        assert w.ok is (w.state == "verified")
        assert w.values_checked is False


def test_a_changed_value_names_both_numbers():
    r = copy.deepcopy(VECTORS["responses"]["recall"])
    i = next(i for i, f in enumerate(r["facts"]) if f.get("current") and f["band"] == "indices.ndvi")
    true = r["facts"][i]["value"]
    r["facts"][i]["value"] = 9999
    v = verify_facts(r, BYTES)
    bad = [f for f in v.facts if not f.ok]
    assert [f.where for f in bad] == [f"facts[{i}]"]
    assert bad[0].differs == {"value": (9999, true)}
    assert bad[0].signed["value"] == true
    assert "9999" in v.why and str(true) in v.why


def test_a_receipt_check_does_not_read_as_a_value_check():
    r = copy.deepcopy(VECTORS["responses"]["recall"])
    r["facts"][0]["value"] = 9999
    v = verify_receipt_offline(r["receipt"])
    assert v.ok and "NOT checked" in v.why
    assert any("values" in x for x in v.not_checked) and not any("value" in x for x in v.checked)
    d = Client(api_key="").verify_receipt(r["receipt"])
    assert d["valid"] is True and d["values_checked"] is False and d["not_checked"]


def test_a_foreign_key_is_refused_with_the_way_on():
    r = VECTORS["responses"]["node_recall"]
    key = r["receipt"]["responder_pubkey_b32"]
    for why in (verify_receipt_offline(r["receipt"]).why, verify_facts(r, BYTES).why):
        assert f'expected_key="{key}"' in why and "responder.pubkey_b32" in why and "/.well-known/emem.json" in why


def test_the_client_uses_the_key_it_is_given():
    r = VECTORS["responses"]["node_recall"]["receipt"]
    with Client(api_key="") as em:
        assert em.verify_receipt(r)["state"] == "foreign_key"
        assert em.verify_receipt(r, pubkey_b32=r["responder_pubkey_b32"])["valid"] is True


@pytest.mark.parametrize("bad", [None, 5, "x", [], {}, {"receipt": {}}, {"receipt": None, "facts": [1]}, [[[]]]])
def test_nonsense_is_refused_and_does_not_raise(bad):
    v = verify_facts(bad, BYTES)
    assert not v.ok and v.state
    assert fact_ids(bad) == []


def test_deep_nesting_is_refused_and_does_not_raise():
    deep: object = {"value": 1, "fact_cid": "x"}
    for _ in range(50_000):
        deep = {"a": deep}
    assert verify_facts({"receipt": VECTORS["responses"]["recall"]["receipt"], "b": deep}, BYTES).ok is False


def _node(seen, served):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("accept"), req.headers.get("authorization")))
        body = served.get(req.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, content=body, headers={"content-type": "application/cbor"}) if body else httpx.Response(404, json={"code": "not_found"})
    return httpx.MockTransport(handler)


def test_client_verify_facts_gets_the_bytes_itself():
    r, seen = copy.deepcopy(VECTORS["responses"]["recall"]), []
    with Client(base_url="https://emem.dev", api_key="emk" + "_t", transport=_node(seen, BYTES)) as em:
        assert em.verify_facts(r).ok
        assert len(seen) == len({f["fact_cid"] for f in r["facts"]})
        assert all(a == "application/cbor" and auth is None for _, a, auth in seen)
        r["facts"][0]["value"] = 9999
        assert em.verify_facts(r).state == "mismatch"
    with Client(base_url="https://emem.dev", api_key="", transport=_node(seen, {})) as em:
        assert em.verify_facts(VECTORS["responses"]["recall"]).state == "missing_bytes"


def test_the_pinned_key_is_the_one_the_verifiers_pin():
    tool = pathlib.Path(__file__).parents[3] / "tools/verifiers/emem-verify-receipt/verify.py"
    assert f'EMEM_DEV_PUBKEY = "{EMEM_DEV_KEY}"' in tool.read_text()
