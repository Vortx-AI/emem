"""`ememdev rlvr verify-proof`: prints the stamped time, or the broken link."""

from __future__ import annotations

import json
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401
    import cryptography  # noqa: F401

    HAVE_EXTRA = True
except ImportError:  # pragma: no cover
    HAVE_EXTRA = False

if not HAVE_EXTRA and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("the signing extra is missing in CI, so the rlvr CLI tests would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_EXTRA, reason="requires the `signing` extra")

from ememdev.__main__ import main  # noqa: E402

V = pathlib.Path(__file__).parent / "vectors" / "rlvr"
PROOF = str(V / "proof-12345.json")
TOKEN = str(V / "anchor-3487000.digicert.tsr")
ROOTS = str(V / "tsa-roots.pem")


def run(capsys, *argv):
    code = main(["rlvr", "verify-proof", *argv])
    return code, capsys.readouterr().out


def test_prints_the_stamped_time_and_the_verified_signer(capsys):
    code, out = run(capsys, PROOF, TOKEN, "--ca-file", ROOTS)
    assert code == 0, out
    assert out.splitlines()[0] == "existed by 2026-11-29T12:54:26Z (unix 1795956866), by the authority's clock"
    assert "signature: verified by CN=DigiCert SHA256 RSA4096 Timestamp Responder 2026 1" in out


def test_without_a_ca_file_the_signature_is_named_unchecked(capsys):
    code, out = run(capsys, PROOF, TOKEN)
    assert code == 3
    assert "existed by 2026-11-29T12:54:26Z" in out
    assert "signature: not checked" in out


def test_a_token_for_other_bytes_is_the_broken_link(capsys):
    code, out = run(capsys, PROOF, str(V / "digicert.tsr"), "--ca-file", ROOTS)
    assert code == 1
    assert out.strip() == "broken link: the token: the token stamps a different hash"


def test_a_flipped_path_byte_is_the_broken_link(capsys, tmp_path):
    v = json.loads(pathlib.Path(PROOF).read_text())
    s = v["inclusion_b32"][3]
    v["inclusion_b32"][3] = ("b" if s[0] == "a" else "a") + s[1:]
    p = tmp_path / "proof.json"
    p.write_text(json.dumps(v))
    code, out = run(capsys, str(p), TOKEN, "--ca-file", ROOTS)
    assert code == 1
    assert out.strip() == "broken link: the inclusion proof does not reach the head's root"


def test_an_untrusted_signature_is_the_broken_link(capsys):
    code, out = run(capsys, PROOF, TOKEN, "--ca-file", str(V / "freetsa-cacert.pem"))
    assert code == 1
    assert out.startswith("broken link: the authority's signature:")


def test_a_lock_at_the_stamped_second_is_the_broken_link(capsys, tmp_path):
    lock = 1_795_956_866
    task = {
        "v": 1,
        "deck": "",
        "cell": "defi.zb64a.cAzU.zfa27",
        "band": "era5.t2m",
        "reader": "era5@1",
        "window": [lock, lock + 7_200],
        "resolution": {"nearest": {"target": lock + 3_600}},
        "lock": lock,
        "form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}},
        "reference": "persistence",
        "scale": 1.0,
    }
    p = tmp_path / "task.json"
    p.write_text(json.dumps(task))
    code, out = run(capsys, PROOF, TOKEN, "--ca-file", ROOTS, "--task", str(p))
    assert code == 1
    assert out.strip() == f"broken link: anchored at {lock}, not before the task's lock {lock}"
    task["lock"] = task["window"][0] = lock + 1
    p.write_text(json.dumps(task))
    code, out = run(capsys, PROOF, TOKEN, "--ca-file", ROOTS, "--task", str(p))
    assert code == 0, out
    assert "fixed in time" in out


def test_json_output(capsys):
    code, out = run(capsys, PROOF, TOKEN, "--ca-file", ROOTS, "--json")
    assert code == 0
    v = json.loads(out)
    assert v["existed_by"] == 1_795_956_866
    assert v["existed_by_utc"] == "2026-11-29T12:54:26Z"
    assert v["signature"]["state"] == "verified"
