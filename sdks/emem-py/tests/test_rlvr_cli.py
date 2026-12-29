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


RESULT = str(V / "result-public.json")


def test_a_saved_result_is_checked_with_no_other_file(capsys):
    code, out = run(capsys, RESULT, "--ca-file", ROOTS)
    assert code == 0, out
    assert out.startswith("existed by 2026-12-12T09:49:34Z")
    assert "fixed in time: before the task's lock 1797075000" in out
    assert "the reveal opens the commitment" in out
    assert 'forecast: {"quantiles": [26.45, 27.95, 29.27]}' in out
    code, out = run(capsys, RESULT, "--json")
    assert code == 3 and json.loads(out)["forecast"] == {"quantiles": [26.45, 27.95, 29.27]}


def test_a_changed_saved_result_is_a_broken_link(capsys, tmp_path):
    p = tmp_path / "r.json"

    def changed(f):
        v = json.loads(pathlib.Path(RESULT).read_text())
        f(v["proof_bundle"])
        p.write_text(json.dumps(v))
        code, out = run(capsys, str(p), "--ca-file", ROOTS)
        assert code == 1, out
        return out

    def forecast(b):
        raw = bytes.fromhex(b["commit"]["reveal"]["commit_hex"]).replace(b"27.95", b"28.95")
        b["commit"]["reveal"]["commit_hex"] = raw.hex()

    assert "does not open the sealed note" in changed(forecast)
    assert "not for this note" in changed(lambda b: b["commit"].update(note=b["commit"]["note"].replace("5u2", "5u3")))
    assert "broken link" in changed(lambda b: b.update(task_cbor_hex=b["task_cbor_hex"][:-2] + "00"))
    assert "not the one the time proof is about" in changed(lambda b: b["time_proof"].update(entry_hash_b32="a" * 52))
    assert "no time proof: too late" in changed(lambda b: (b.pop("time_proof"), b.update(late_because="too late")))
    assert "lacks a part" in changed(lambda b: b.pop("commit"))


def test_a_result_before_its_lock_and_a_proof_with_no_token(capsys, tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"deck_name": "d", "status": "pending", "proof_bundle": None}))
    code, out = run(capsys, str(p))
    assert code == 1 and "save it again after the lock" in out
    code, out = run(capsys, PROOF)
    assert code == 1 and "needs the authority's token" in out


def test_a_private_result_opens_by_its_two_salts():
    from ememdev.rlvr import _cbor
    from ememdev.rlvr._common import b32, blake3 as b3
    from ememdev.rlvr.commit import Commit, Track, seal
    from ememdev.rlvr.result_file import ResultFileError, open_result
    from ememdev.rlvr.score import Forecast

    pub = json.loads(pathlib.Path(RESULT).read_text())["proof_bundle"]
    c = Commit.new(pub["task_cid"], Forecast.from_value({"quantiles": [1.0, 2.0, 3.0]}), Track.from_value("tools"))
    record = {"v": 1, "deck": "b" * 52, "task": c.task, "key": "c" * 52, "seal": b32(seal(c, b"\1" * 32))}
    made = b3(b"emem.rlvr.private.v1\n", b"\2" * 32, _cbor.encode(record))
    # The CBOR map the log holds, as crates/emem-rlvr/src/private.rs writes it.
    entry = b"\xa2\x64kind\x78\x19emem.salted_commitment.v1\x6acommitment\x58\x20" + made
    v = {
        "deck_name": "mine",
        "proof": {
            "task_cbor_hex": pub["task_cbor_hex"],
            "record": dict(reversed(list(record.items()))),
            "salt_hex": "02" * 32,
            "commitment_hex": made.hex(),
            "entry_cbor_hex": entry.hex(),
            "reveal": {"commit_hex": c.to_bytes().hex(), "salt_hex": "01" * 32},
            "time_proof": {**pub["time_proof"], "entry_hash_b32": b32(b3(entry))},
            "anchor": pub["anchor"],
        },
    }
    assert open_result(v).forecast == {"quantiles": [1.0, 2.0, 3.0]}
    for k, bad in [("salt_hex", "03" * 32), ("reveal", {"commit_hex": c.to_bytes().hex(), "salt_hex": "04" * 32})]:
        with pytest.raises(ResultFileError):
            open_result({**v, "proof": {**v["proof"], k: bad}})


def test_a_private_result_in_a_batch_opens_only_at_its_place():
    from ememdev.rlvr import _cbor
    from ememdev.rlvr._common import b32, blake3 as b3
    from ememdev.rlvr._translog import leaf_hash, node_hash
    from ememdev.rlvr.commit import Commit, Track, seal
    from ememdev.rlvr.export import _opens
    from ememdev.rlvr.result_file import ResultFileError, open_result
    from ememdev.rlvr.score import Forecast

    pub = json.loads(pathlib.Path(RESULT).read_text())["proof_bundle"]
    c = Commit.new(pub["task_cid"], Forecast.from_value({"quantiles": [1.0, 2.0, 3.0]}), Track.from_value("tools"))
    record = {"v": 1, "deck": "b" * 52, "task": c.task, "key": "c" * 52, "seal": b32(seal(c, b"\1" * 32))}
    made = b3(b"emem.rlvr.private.v1\n", b"\2" * 32, _cbor.encode(record))
    index, path = 40_961, [bytes([d + 1]) * 32 for d in range(16)]
    root = leaf_hash(made)
    for d, h in enumerate(path):
        root = node_hash(h, root) if index >> d & 1 else node_hash(root, h)
    kind = b"emem.salted_commitment_batch.v1"
    # The CBOR map the log holds, as crates/emem-rlvr/src/batch.rs writes it.
    entry = b"\xa2\x64kind\x78" + bytes([len(kind)]) + kind + b"\x64root\x58\x20" + root
    batch = {"size": 65_536, "index": index, "path_b32": [b32(h) for h in path], "root_b32": b32(root)}
    proof = {
        "schema": "emem.rlvr.private_proof.v2",
        "task_cbor_hex": pub["task_cbor_hex"],
        "record": record,
        "salt_hex": "02" * 32,
        "commitment_hex": made.hex(),
        "entry_cbor_hex": entry.hex(),
        "entry_hash_b32": b32(b3(entry)),
        "batch": batch,
        "reveal": {"commit_hex": c.to_bytes().hex(), "salt_hex": "01" * 32},
        "time_proof": {**pub["time_proof"], "entry_hash_b32": b32(b3(entry))},
        "anchor": pub["anchor"],
    }
    row = {"task": c.task, "forecast": {"quantiles": [1.0, 2.0, 3.0]}}
    assert open_result({"deck_name": "mine", "proof": proof}).forecast == row["forecast"]
    assert _opens({**row, "proof": proof}).holds is True
    for bad in (
        {"index": index ^ 1}, {"index": index + 65_536}, {"index": -1}, {"index": True}, {"size": 131_072}, {"path_b32": batch["path_b32"][1:]},
        {"path_b32": batch["path_b32"] + [b32(bytes(32))]}, {"path_b32": batch["path_b32"][::-1]}, {"root_b32": b32(bytes(32))},
    ):
        wrong = {**proof, "batch": {**batch, **bad}}
        with pytest.raises(ResultFileError):
            open_result({"deck_name": "mine", "proof": wrong})
        assert _opens({**row, "proof": wrong}).holds is False, bad
    with pytest.raises(ResultFileError):
        open_result({"deck_name": "mine", "proof": {k: v for k, v in proof.items() if k != "batch"}})
