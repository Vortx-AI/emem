"""The tree of a private batch, built here without the Rust code.

`vectors/rlvr/batch.json` is written by this file (`python test_rlvr_batch.py`)
and read by `crates/emem-rlvr/tests/batch_vector.rs`, which must reach the same
roots, slots, paths and entry bytes. The random bytes are a fixed stream, for
the vector only: a node takes them from the system.
"""

from __future__ import annotations

import json
import os
import pathlib

import pytest

try:
    import blake3 as b3
except ImportError:  # pragma: no cover
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise
    pytest.skip("requires blake3", allow_module_level=True)

from ememdev.rlvr._translog import leaf_hash, node_hash, verify_inclusion

HERE = pathlib.Path(__file__).resolve().parent
FILE = HERE / "vectors" / "rlvr" / "batch.json"
TWIN = HERE.parents[2] / "crates/emem-rlvr/tests/vectors/batch.json"
LEAVES = 65_536
KIND = b"emem.salted_commitment_batch.v1"


def commitments(n: int) -> list[bytes]:
    return [b3.blake3(i.to_bytes(8, "little")).digest() for i in range(n)]


def build(seed: int, n: int) -> dict:
    """Fill every leaf from the stream, then draw a slot for each commitment
    from the next pairs of bytes, passing over a slot that is taken."""
    stream = b3.blake3(bytes([seed])).digest(length=LEAVES * 32 + 4096)
    leaves = [stream[i * 32 : i * 32 + 32] for i in range(LEAVES)]
    given = commitments(n)
    slots: list[int] = []
    at = LEAVES * 32
    while len(slots) < n:
        slot = int.from_bytes(stream[at : at + 2], "little")
        at += 2
        if slot not in slots:
            leaves[slot] = given[len(slots)]
            slots.append(slot)
    levels = [[leaf_hash(x) for x in leaves]]
    while len(levels[-1]) > 1:
        below = levels[-1]
        levels.append([node_hash(below[i], below[i + 1]) for i in range(0, len(below), 2)])
    root = levels[-1][0]
    # A CBOR map of two pairs: text "kind", text KIND; text "root", 32 bytes.
    entry = b"\xa2\x64kind\x78" + bytes([len(KIND)]) + KIND + b"\x64root\x58\x20" + root
    places = [
        {
            "arrived": i,
            "commitment": given[i].hex(),
            "index": slots[i],
            "path": [levels[d][(slots[i] >> d) ^ 1].hex() for d in range(16)],
        }
        for i in sorted({0, n - 1} if n else set())
    ]
    return {"seed": seed, "commitments": n, "root": root.hex(), "entry": entry.hex(), "places": places}


def vector() -> dict:
    return {
        "stream": "BLAKE3 XOF of the one byte `seed`: 65,536 leaves of 32 bytes, then slots as u16 little endian",
        "commitment": "BLAKE3 of the order of arrival as u64 little endian",
        "batches": [build(1, 0), build(2, 1), build(3, 500)],
    }


def test_the_file_is_what_the_rule_gives():
    assert json.loads(FILE.read_text()) == vector()


def test_both_copies_are_the_same():
    if not TWIN.exists():
        pytest.skip("not in the source tree")
    assert TWIN.read_bytes() == FILE.read_bytes()


def test_a_proof_checks_from_its_own_numbers():
    batches = json.loads(FILE.read_text())["batches"]
    assert len({len(b["entry"]) for b in batches}) == 1
    checked = 0
    for b in batches:
        root = bytes.fromhex(b["root"])
        for p in b["places"]:
            leaf = leaf_hash(bytes.fromhex(p["commitment"]))
            path = [bytes.fromhex(h) for h in p["path"]]
            assert len(path) == 16
            assert verify_inclusion(leaf, p["index"], LEAVES, path, root)
            assert not verify_inclusion(leaf, p["index"] ^ 1, LEAVES, path, root)
            assert not verify_inclusion(leaf_hash(b"\x09" * 32), p["index"], LEAVES, path, root)
            assert not verify_inclusion(leaf, p["index"], LEAVES, path[::-1], root)
            assert not verify_inclusion(leaf, p["index"], LEAVES, path, bytes(32))
            checked += 1
    assert checked == 3


def test_the_reader_of_results_takes_the_same_proofs():
    from ememdev.rlvr import _cbor
    from ememdev.rlvr._common import b32
    from ememdev.rlvr.result_file import entry_holds

    checked = 0
    for b in json.loads(FILE.read_text())["batches"]:
        entry = _cbor.decode(bytes.fromhex(b["entry"]))
        for p in b["places"]:
            path = [b32(bytes.fromhex(h)) for h in p["path"]]
            proof = {"batch": {"size": LEAVES, "index": p["index"], "path_b32": path, "root_b32": b32(entry["root"])}}
            assert entry_holds(proof, entry, bytes.fromhex(p["commitment"]))
            assert not entry_holds(proof, entry, bytes(32))
            checked += 1
    assert checked == 3


if __name__ == "__main__":
    text = json.dumps(vector(), indent=1) + "\n"
    FILE.write_text(text)
    TWIN.write_text(text)
