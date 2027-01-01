#!/usr/bin/env python3
"""Stricter receipt checks: input that verify.py and verify_log.py refuse.

    python3 tools/verifiers/test_refusals.py

Offline, standard library only. Receipts and tree heads are signed here with
a key made here, which the scripts are told to trust with --pubkey.
"""
from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "emem-verify-receipt"))
import emem_crypto as c  # noqa: E402
import verify  # noqa: E402

SEED = bytes(range(32))


def _point(p):
    z = pow(p[2], c._P - 2, c._P)
    x, y = p[0] * z % c._P, p[1] * z % c._P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def _secret():
    h = hashlib.sha512(SEED).digest()
    a = int.from_bytes(h[:32], "little") & ((1 << 254) - 8) | (1 << 254)
    return a, h[32:]


PUB = _point(c._mul(_secret()[0], c._G))


def sign(msg: bytes) -> bytes:
    a, prefix = _secret()
    r = int.from_bytes(hashlib.sha512(prefix + msg).digest(), "little") % c._L
    big_r = _point(c._mul(r, c._G))
    k = int.from_bytes(hashlib.sha512(big_r + PUB + msg).digest(), "little") % c._L
    return big_r + ((r + k * a) % c._L).to_bytes(32, "little")


def b3(b: bytes) -> bytes:
    return c.blake3(b).digest()


def b32(b: bytes) -> str:
    return base64.b32encode(b).decode().rstrip("=").lower()


def text(s: str) -> bytes:
    return bytes([0x60 | len(s)]) + s.encode()


def fact_bytes(value: float) -> bytes:
    pairs = (("cell", text("cellA")), ("band", text("indices.ndvi")), ("tslot", b"\x05"),
             ("value", b"\xfb" + struct.pack(">d", value)), ("signed_at", text("2026-01-01")))
    return bytes([0xA0 | len(pairs)]) + b"".join(text(k) + v for k, v in pairs)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_script(self, script, *args):
        r = subprocess.run([sys.executable, str(HERE / script), *map(str, args), "--pubkey", b32(PUB)],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def save(self, name, doc):
        (self.dir / name).write_text(json.dumps(doc))
        return self.dir / name


class Facts(Case):
    def setUp(self):
        super().setUp()
        body = fact_bytes(0.42)
        self.cid = b32(b3(body))
        (self.dir / f"{self.cid}.cbor").write_bytes(body)
        receipt = {"preimage_version": 2, "request_id": "R", "served_at": "2026-01-01T00:00:00Z",
                   "primitive": "emem.recall", "cells": ["cellA"], "fact_cids": [self.cid],
                   "responder": list(PUB), "source_versions": {}}
        receipt["signature"] = list(sign(b3(verify.build_preimage(receipt, 2))))
        self.good = {"receipt": receipt, "facts": [
            {"fact_cid": self.cid, "cell": "cellA", "band": "indices.ndvi", "tslot": 5, "value": 0.42}]}

    def check(self, doc):
        # verify.py reads its options from the end of the line
        return self.run_script("emem-verify-receipt/verify.py", self.save("r.json", doc), "--facts", self.dir)

    def test_the_genuine_response_passes(self):
        code, out = self.check(self.good)
        self.assertEqual(code, 0, out)

    def refuse(self, edit):
        doc = copy.deepcopy(self.good)
        edit(doc["facts"])
        code, out = self.check(doc)
        self.assertEqual(code, 1, out)

    def test_refused_1(self):
        self.refuse(lambda f: f[0].update(value=9999))

    def test_refused_2(self):
        self.refuse(lambda f: f[0].update(value=None))

    def test_refused_3(self):
        self.refuse(lambda f: f.append({"cell": "cellA", "band": "indices.ndvi", "value": 9999}))

    def test_refused_4(self):
        self.refuse(lambda f: f.append({"fact_cid": "a" * 52, "band": "indices.ndvi", "value": 9999}))

    def test_refused_5(self):
        self.refuse(lambda f: f.insert(0, {**f[0], "value": 9999}))

    def test_refused_6(self):
        self.refuse(lambda f: f.__setitem__(0, {"fact_cid": self.cid, "value": 9999, "Primary": dict(f[0])}))


class Log(Case):
    def test_refused_7(self):
        entry, other = b3(b"an entry"), b3(b"its neighbour")
        leaf, sib = b3(b"\x00" + entry), b3(b"\x00" + other)
        root, at = b3(b"\x01" + leaf + sib), "2026-01-01T00:00:00Z"
        h = b"emem.preimage.v1\x00" + struct.pack("<I", 20) + b"emem.translog.sth.v1"
        for tag, data in ((1, struct.pack(">Q", 2)), (2, root), (3, at.encode()), (4, PUB)):
            h += bytes([tag]) + struct.pack("<I", len(data)) + data
        doc = {"leaf_index": 0, "tree_size": 2, "leaf_hash_b32": b32(leaf), "entry_hash_b32": b32(entry),
               "audit_path_b32": [b32(sib)],
               "sth": {"tree_size": 2, "root_b32": b32(root), "signed_at": at,
                       "responder_pubkey_b32": b32(PUB), "signature_b32": b32(sign(b3(h)))}}
        script = "emem-transparency-log/verify_log.py"
        code, out = self.run_script(script, "inclusion", self.save("good.json", doc))
        self.assertEqual(code, 0, out)
        doc["entry_hash_b32"] = b32(b3(b"another record"))
        code, out = self.run_script(script, "inclusion", self.save("bad.json", doc))
        self.assertEqual(code, 1, out)


class OneChangedByte(unittest.TestCase):
    """`Emem.Promises.one_changed_byte_is_refused`, on the stored bytes of one real reading."""

    CID = "egllm2vbgd6q2ekhznltbv2ym6oimhrmikmaxqseuypxzsqezrea"

    def test_every_byte_of_a_reading_counts(self):
        repo = HERE.parent.parent
        body = (repo / "crates/emem-api-rest/src/testdata/fact_egllm2vb.cbor").read_bytes()
        self.assertEqual(b32(b3(body)), self.CID)
        for i in range(len(body)):
            for bit in (1, 128):
                changed = body[:i] + bytes([body[i] ^ bit]) + body[i + 1 :]
                self.assertNotEqual(b32(b3(changed)), self.CID, f"byte {i}")

    def test_the_verifier_refuses_the_file_with_one_changed_byte(self):
        repo = HERE.parent.parent
        body = (repo / "crates/emem-api-rest/src/testdata/fact_egllm2vb.cbor").read_bytes()
        receipt = {"fact_cids": [self.CID]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / f"{self.CID}.cbor"
            for changed, ok in ((body, True), (body[:-1] + bytes([body[-1] ^ 1]), False)):
                path.write_bytes(changed)
                with contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(verify.check_facts({}, receipt, Path(d)), ok)
                self.assertEqual("do not hash to this id" in said.getvalue(), not ok)

    def test_a_letter_cannot_move_from_one_part_to_the_next(self):
        """`Emem.Promises.frame_exact`: each part goes in with its length."""
        a = verify.build_preimage({"cells": ["ab", "c"]}, 2)
        self.assertNotEqual(a, verify.build_preimage({"cells": ["a", "bc"]}, 2))
        self.assertNotEqual(
            verify.build_preimage({"request_id": "ab", "served_at": "c"}, 2),
            verify.build_preimage({"request_id": "a", "served_at": "bc"}, 2),
        )


if __name__ == "__main__":
    unittest.main()
