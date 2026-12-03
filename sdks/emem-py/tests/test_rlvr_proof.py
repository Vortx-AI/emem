"""A time proof over emem.dev's own log, built on 2026-11-29.

A port of `crates/emem-rlvr/tests/live_log_proof.rs`:

- `proof-12345.json`: GET /v1/log/inclusion?leaf_index=12345 (head size
  3,487,332) and GET /v1/log/consistency?first=3487000&second=3487332;
- `anchor-3487000.txt`: the anchored message for size 3,487,000 and the
  root the consistency call returned for it;
- `anchor-3487000.digicert.tsr`: DigiCert's RFC 3161 token for that file
  ("Time stamp: Nov 29 12:54:26 2026 GMT").

Each broken link from the Rust test must fail with the same error case.
"""

from __future__ import annotations

import dataclasses
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the time proof tests would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires the `signing` extra")

from ememdev import rlvr  # noqa: E402
from ememdev.rlvr import _translog as tl  # noqa: E402
from ememdev.rlvr.anchor import AnchorError, message, parse_response  # noqa: E402
from ememdev.rlvr.proof import ProofError, TimeProof, existed_by, fixed_in_time  # noqa: E402
from ememdev.rlvr.task import VERSION, Form, Reference, Resolution, Task  # noqa: E402

V = pathlib.Path(__file__).parent / "vectors" / "rlvr"
PROOF = (V / "proof-12345.json").read_text("utf-8")
ANCHOR_TEXT = (V / "anchor-3487000.txt").read_text("utf-8")
TOKEN = (V / "anchor-3487000.digicert.tsr").read_bytes()
STAMPED = 1_795_956_866  # 2026-11-29T12:54:26Z


def proof() -> TimeProof:
    return TimeProof.from_json(PROOF, parse_response(TOKEN))


def test_the_anchored_file_is_the_message_this_port_writes():
    p = proof()
    assert message(p.log_pubkey_b32, p.anchor_size, rlvr.b32(p.anchor_root)) == ANCHOR_TEXT
    assert p.anchored_message() == ANCHOR_TEXT.encode("utf-8")


def test_leaf_12345_of_emem_dev_existed_by_digicert_s_time():
    token = parse_response(TOKEN)
    assert token.gen_time_unix == STAMPED
    assert existed_by(proof()) == STAMPED


def test_index_past_the_anchor():
    p = proof()
    with pytest.raises(ProofError.AfterAnchor) as e:
        existed_by(dataclasses.replace(p, leaf_index=p.anchor_size))
    assert e.value == ProofError.AfterAnchor(3_487_000, 3_487_000)


def test_flipped_path_byte():
    p = proof()
    path = list(p.inclusion)
    path[3] = bytes([path[3][0] ^ 1]) + path[3][1:]
    with pytest.raises(ProofError.Inclusion):
        existed_by(dataclasses.replace(p, inclusion=path))
    with pytest.raises(ProofError.Inclusion):
        existed_by(dataclasses.replace(p, inclusion=list(p.inclusion)[:-1]))
    with pytest.raises(ProofError.Inclusion):
        existed_by(dataclasses.replace(p, inclusion=list(p.inclusion) + [bytes(32)]))


def test_wrong_anchored_root():
    p = proof()
    root = bytes([p.anchor_root[0] ^ 1]) + p.anchor_root[1:]
    with pytest.raises(ProofError.Consistency):
        existed_by(dataclasses.replace(p, anchor_root=root))
    with pytest.raises(ProofError.Consistency):
        existed_by(dataclasses.replace(p, consistency=list(p.consistency)[1:]))


def test_token_for_other_bytes():
    other = parse_response((V / "digicert.tsr").read_bytes())
    with pytest.raises(ProofError.Anchor) as e:
        existed_by(dataclasses.replace(proof(), token=other))
    assert e.value.error == AnchorError.WrongImprint()
    assert str(e.value) == "the token: the token stamps a different hash"


def task(lock: int) -> Task:
    return Task(
        v=VERSION,
        deck="",
        cell="defi.zb64a.cAzU.zfa27",
        band="era5.t2m",
        reader="era5@1",
        window=(lock, lock + 7_200),
        resolution=Resolution.nearest(lock + 3_600),
        lock=lock,
        form=Form.quantiles([0.1, 0.5, 0.9]),
        reference=Reference.persistence(),
        scale=1.0,
    )


def test_lock_at_the_stamped_second():
    assert fixed_in_time(task(STAMPED + 1), proof()) == STAMPED
    assert rlvr.fixed_in_time(task(STAMPED + 1), proof()) == STAMPED
    with pytest.raises(ProofError.Late) as e:
        fixed_in_time(task(STAMPED), proof())
    assert e.value == ProofError.Late(STAMPED, STAMPED)
    assert str(e.value) == f"anchored at {STAMPED}, not before the task's lock {STAMPED}"


def test_proof_json_must_be_canonical_base32():
    import json

    v = json.loads(PROOF)
    v["entry_hash_b32"] = v["entry_hash_b32"].upper()
    with pytest.raises(ValueError):
        TimeProof.from_json(v, parse_response(TOKEN))


# A reference RFC 6962 tree, built here from scratch, so the verifiers are
# checked against trees of every small size and not only the one live proof.


def _mth(leaves):
    if len(leaves) == 1:
        return tl.leaf_hash(leaves[0])
    k = 1
    while k << 1 < len(leaves):
        k <<= 1
    return tl.node_hash(_mth(leaves[:k]), _mth(leaves[k:]))


def _path(m, leaves):
    if len(leaves) == 1:
        return []
    k = 1
    while k << 1 < len(leaves):
        k <<= 1
    if m < k:
        return _path(m, leaves[:k]) + [_mth(leaves[k:])]
    return _path(m - k, leaves[k:]) + [_mth(leaves[:k])]


def _subproof(m, leaves, b):
    if m == len(leaves):
        return [] if b else [_mth(leaves)]
    k = 1
    while k << 1 < len(leaves):
        k <<= 1
    if m <= k:
        return _subproof(m, leaves[:k], b) + [_mth(leaves[k:])]
    return _subproof(m - k, leaves[k:], False) + [_mth(leaves[:k])]


def _entries(n):
    return [i.to_bytes(8, "big") + bytes(24) for i in range(n)]


def test_inclusion_round_trips_for_every_leaf_and_size():
    for n in range(1, 34):
        e = _entries(n)
        root = _mth(e)
        for m in range(n):
            path = _path(m, e)
            assert tl.verify_inclusion(tl.leaf_hash(e[m]), m, n, path, root), (n, m)
            assert not tl.verify_inclusion(tl.leaf_hash(b"\xff" * 32), m, n, path, root)
            assert not tl.verify_inclusion(tl.leaf_hash(e[m]), m + n, n, path, root)


def test_consistency_round_trips_for_every_pair_of_sizes():
    for n in range(1, 20):
        e = _entries(n)
        root_n = _mth(e)
        for m in range(1, n + 1):
            root_m = _mth(e[:m])
            proof_ = [] if m == n else _subproof(m, e, True)
            assert tl.verify_consistency(m, root_m, n, root_n, proof_), (m, n)
            assert not tl.verify_consistency(m, b"\x00" * 32, n, root_n, proof_), (m, n)
        assert not tl.verify_consistency(0, root_n, n, root_n, [])
        assert not tl.verify_consistency(n + 1, root_n, n, root_n, [])


# The emem.anchor.v2 vector of crates/emem-rlvr/tests/anchor_v2_proof.rs: a
# test node's 5-entry log (2026-12-01), DigiCert's token over the version 2
# text of its head, and leaf 1's inclusion in that head.
V2 = {
    "log_pubkey_b32": "dfkcxqly7po64i535at43h5kzw3b3itkiyd5pg6m5orba2dpnjyq",
    "entry_hash_b32": "xyckpnbbycx6sl2apvp7cyigaqbxf6j6nnxflgjpm6szog6pbanq",
    "leaf_index": 1,
    "head_size": 5,
    "head_root_b32": "kd3ndobjb5kcx4mimv2py4z2mweiqkvmj7zfyt3skfagi2yq254q",
    "inclusion_b32": [
        "g5vqxouipw5oeulkpnhjh436a5ackgwxe2csnzvzb7gnx6x3jmda",
        "z3zxvh3wfxiifghjfjhxnzgleamujifia3l5sknx7o4lb4brbjta",
        "6pfvq6l6yzjztgvc4qwe5pqk3ddgnr6ytppvyn4aey6zbvdsimta",
    ],
    "anchor_size": 5,
    "anchor_root_b32": "kd3ndobjb5kcx4mimv2py4z2mweiqkvmj7zfyt3skfagi2yq254q",
    "consistency_b32": [],
    "anchor_sha256_root_b64": "DJQYtJjCSXCwvGi41wcmqvYSsBOFYrdSJebh0CWvi3A=",
    "anchor_origin": "localhost:5128/v1/log/sha256",
}


def test_leaf_1_existed_by_digicert_s_time_through_a_v2_anchor():
    token = parse_response((V / "anchor-v2-5.digicert.tsr").read_bytes())
    p = TimeProof.from_json(V2, token)
    assert p.anchored_message() == (V / "anchor-v2-5.txt").read_bytes()
    assert existed_by(p) == 1_796_141_300  # 2026-12-01T16:08:20Z
    # The control: read as a version 1 anchor, the token stamps another text.
    v1 = {k: v for k, v in V2.items() if k not in ("anchor_sha256_root_b64", "anchor_origin")}
    with pytest.raises(ProofError.Anchor) as e:
        existed_by(TimeProof.from_json(v1, token))
    assert isinstance(e.value.__cause__, AnchorError.WrongImprint)


def test_an_anchor_version_this_sdk_does_not_read_says_which_sdk_does():
    token = parse_response((V / "anchor-v2-5.digicert.tsr").read_bytes())
    with pytest.raises(ValueError, match=r"anchor_sha512_root_b64.*needs ememdev 2\.5\.0.*install a newer ememdev"):
        TimeProof.from_json({**V2, "anchor_sha512_root_b64": "AAAA"}, token)
