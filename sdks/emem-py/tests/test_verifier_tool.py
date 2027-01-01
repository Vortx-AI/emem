"""The script `tools/verifiers/emem-verify-receipt/verify.py` on the shared cases.

It uses no package, so it is a third writing of the check. It must refuse
every altered answer that the clients refuse, and pass the true ones.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

from .test_verify_facts import VECTORS, _bytes, _response

TOOL = pathlib.Path(__file__).parents[3] / "tools/verifiers/emem-verify-receipt/verify.py"
pytestmark = pytest.mark.skipif(not TOOL.exists(), reason="not a checkout of the repository")

#: What only the clients read: fields the script does not compare (its words
#: name the ones it does), and pointers to a fact.
NOT_COMPARED = (
    "value_verbatim", "observed_at", "one second off", "place in the token", "confidence", "signer",
    "source", "how it was made", "altered kind", "cid_v1", "current_by_band", "answer_by_band",
    "names cell and band",
)


def _run(tmp_path, monkeypatch, capsys, case):
    folder = tmp_path / "facts"
    folder.mkdir()
    for cid, body in (_bytes(case) or {}).items():
        (folder / f"{cid}.cbor").write_bytes(body)
    answer = tmp_path / "answer.json"
    answer.write_text(json.dumps(_response(case)))
    key = case.get("expected_key") or VECTORS["responses"]["recall"]["receipt"]["responder_pubkey_b32"]
    spec = importlib.util.spec_from_file_location("emem_tool_verify", TOOL)
    tool = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(tool)
    monkeypatch.setattr(sys, "argv", ["verify.py", str(answer), "--pubkey", key, "--facts", str(folder)])
    return tool.main(), capsys.readouterr().out


CASES = [
    c for c in VECTORS["cases"]
    if c["response"] in ("recall", "node_recall") and c.get("receipt_state") == "verified"
    and not any(w in c["name"] for w in NOT_COMPARED) and "bytes" not in c and "id removed" not in c["name"]
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_the_script_agrees_with_the_clients(case, tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, case)
    assert (code == 0) is (case["facts_state"] in ("facts_verified", "no_facts")), out


def test_a_true_answer_of_another_node(tmp_path, monkeypatch, capsys):
    for i, name in enumerate(("node_recall", "node_absence", "node_token", "node_ask")):
        key = VECTORS["responses"][name]["receipt"]["responder_pubkey_b32"]
        at = tmp_path / str(i)
        at.mkdir()
        code, out = _run(at, monkeypatch, capsys, {"response": name, "expected_key": key})
        assert code == 0, f"{name}: {out}"
