#!/usr/bin/env python3
"""recipes.sh, and verify_log.py beside it, against local fixtures: no node
and no network.

`curl` and `b3sum` are stand-ins on PATH. The stand-in curl answers from a
folder of recorded responses, so a test can serve what a hostile node or a
machine in the middle would serve: an index or a size that is shell code,
another key's head, a size nobody signed, an empty body, a status that is not
200, or a genuine time stamp over another log's head. Each of those must end
with a FAIL line, exit 1 and no PASS line for what it did not check.

Needs bash, jq and openssl (3.0 or later). Run: python3 test_recipes.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECIPES = Path(os.environ.get("RECIPES", HERE / "recipes.sh"))
CRYPTO = HERE.parent / "emem-transparency-log"
VERIFY_LOG = Path(os.environ.get("VERIFY_LOG", CRYPTO / "verify_log.py"))
sys.path.insert(0, str(CRYPTO))
from emem_crypto import blake3  # noqa: E402

URL = "http://node.test"
ORIGIN = "node.test/v1/log/sha256"

CURL = f"""#!{sys.executable}
import json, os, pathlib, sys
a = sys.argv[1:]
out = a[a.index("-o") + 1] if "-o" in a else None
routes = json.loads((pathlib.Path(os.environ["FAKE_NODE"]) / "routes.json").read_text())
status, name = routes.get(next(x for x in a if "://node.test" in x).split("://node.test", 1)[1], (404, None))
body = (pathlib.Path(os.environ["FAKE_NODE"]) / name).read_bytes() if name else b""
fail_on_error = any(x.startswith("-") and not x.startswith("--") and "f" in x for x in a)
if fail_on_error and status >= 400:
    sys.exit(22)
(open(out, "wb") if out else sys.stdout.buffer).write(body)
if "-w" in a:
    sys.stdout.write(str(status))
"""
B3SUM = f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(CRYPTO)!r})
from emem_crypto import blake3
d = blake3(open(sys.argv[-1], "rb").read()).digest()
if "--raw" in sys.argv:
    sys.stdout.buffer.write(d)
else:
    print(d.hex())
"""


def b3(b: bytes) -> bytes:
    return blake3(b).digest()


def sha(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


def b32(b: bytes) -> str:
    return base64.b32encode(b).decode().rstrip("=").lower()


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def split(n: int) -> int:
    k = 1
    while k * 2 < n:
        k *= 2
    return k


def mth(h, leaves):
    if len(leaves) == 1:
        return leaves[0]
    k = split(len(leaves))
    return h(b"\x01" + mth(h, leaves[:k]) + mth(h, leaves[k:]))


def path(h, m, leaves):
    if len(leaves) == 1:
        return []
    k = split(len(leaves))
    if m < k:
        return path(h, m, leaves[:k]) + [mth(h, leaves[k:])]
    return path(h, m - k, leaves[k:]) + [mth(h, leaves[:k])]


def cons(h, m, leaves, whole=True):
    n = len(leaves)
    if m == n:
        return [] if whole else [mth(h, leaves)]
    k = split(n)
    if m <= k:
        return cons(h, m, leaves[:k], whole) + [mth(h, leaves[k:])]
    return cons(h, m - k, leaves[k:], False) + [mth(h, leaves[:k])]


def preimage(domain: bytes, *segments) -> bytes:
    out = b"emem.preimage.v1\0" + struct.pack("<I", len(domain)) + domain
    for tag, data in segments:
        if isinstance(data, list):
            out += bytes([tag]) + struct.pack("<I", len(data))
            out += b"".join(struct.pack("<I", len(x)) + x for x in data)
        else:
            out += bytes([tag]) + struct.pack("<I", len(data)) + data
    return out


def openssl(*args: str, cwd=None) -> bytes:
    return subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=cwd).stdout


class Key:
    """An Ed25519 key in a file, used through the openssl command."""

    def __init__(self, folder: Path, name: str) -> None:
        self.pem = folder / f"{name}.pem"
        openssl("genpkey", "-algorithm", "ed25519", "-out", str(self.pem))
        self.pub = openssl("pkey", "-in", str(self.pem), "-pubout", "-outform", "DER")[-32:]

    def sign(self, msg: bytes) -> bytes:
        f = self.pem.with_suffix(".msg")
        f.write_bytes(msg)
        return openssl("pkeyutl", "-sign", "-inkey", str(self.pem), "-rawin", "-in", str(f))


class Node:
    """A node's answers, in a folder the stand-in curl reads."""

    def __init__(self, folder: Path, n: int = 7) -> None:
        self.dir = folder
        self.dir.mkdir()
        self.routes: dict = {}
        self.key = Key(folder, "log")
        self.other = Key(folder, "other")
        self.twin_key = Key(folder, "twin")
        self.entries = [f"record {i} ".encode() * (i + 1) for i in range(n)]
        self.b3 = [b3(b"\0" + b3(e)) for e in self.entries]
        self.sha = [sha(b"\0" + sha(e)) for e in self.entries]
        self.key_id = sha(ORIGIN.encode() + b"\n\x01" + self.twin_key.pub)[:4]
        self.serve("/.well-known/emem.json", {"responder": {"pubkey_b32": b32(self.key.pub)}})
        self.serve("/v1/log/sth", {"sth": self.sth()})
        vkey = f"{ORIGIN}+{self.key_id.hex()}+" + b64(b"\x01" + self.twin_key.pub)
        self.serve("/v1/log/sha256", {"keys": [{"algorithm": "ml-dsa-44", "vkey": "x"}, {"algorithm": "ed25519", "vkey": vkey}]})
        self.serve("/v1/log/sha256/checkpoint", self.checkpoint())
        for i in range(n):
            self.entry(i, self.entries[i])
            self.inclusion(i)
            self.proof(i)

    def serve(self, route: str, body, status: int = 200) -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        name = f"r{len(self.routes)}.body" if route not in self.routes else self.routes[route][1]
        (self.dir / name).write_bytes(raw)
        self.routes[route] = (status, name)
        (self.dir / "routes.json").write_text(json.dumps(self.routes))

    def sth(self, n=None, key=None, root=None, said_key=None) -> dict:
        key = key or self.key
        n = len(self.b3) if n is None else n
        root = root or mth(b3, self.b3[:n])
        at = "2026-12-02T08:00:00Z"
        msg = preimage(
            b"emem.translog.sth.v1", (1, struct.pack(">Q", n)), (2, root), (3, at.encode()), (4, key.pub)
        )
        return {
            "tree_size": n,
            "root_b32": b32(root),
            "signed_at": at,
            "responder_pubkey_b32": b32((said_key or key).pub),
            "signature_b32": b32(key.sign(b3(msg))),
        }

    def entry(self, i: int, raw: bytes) -> None:
        self.serve(f"/v1/log/entries?start={i}&end={i + 1}", {"entries": [{"entry_cbor_b32": b32(raw)}]})

    def inclusion(self, i: int, size=None, route_size=False, **change) -> None:
        n = len(self.b3) if size is None else size
        body = {
            "leaf_index": i,
            "tree_size": n,
            "entry_hash_b32": b32(b3(self.entries[i])),
            "audit_path_b32": [b32(x) for x in path(b3, i, self.b3[:n])],
            "sth": self.sth(),
        }
        body.update(change)
        self.serve(f"/v1/log/inclusion?leaf_index={i}" + (f"&tree_size={n}" if route_size else ""), body)

    def checkpoint(self, size=None, root=None, key=None, origin=ORIGIN) -> bytes:
        size = len(self.sha) if size is None else size
        root = b64(mth(sha, self.sha)) if root is None else root
        text = f"{origin}\n{size}\n{root}\n".encode()
        sig = (key or self.twin_key).sign(text)
        other = b64(b"\x00" * 4 + b"\x07" * 100)
        line = "— {} {}\n"
        return text + b"\n" + (line.format(origin, other) + line.format(origin, b64(self.key_id + sig))).encode()

    def proof(self, i: int, checkpoint=None) -> None:
        lines = ["c2sp.org/tlog-proof@v1", f"index {i}"] + [b64(x) for x in path(sha, i, self.sha)]
        body = "\n".join(lines).encode() + b"\n\n" + (checkpoint or self.checkpoint())
        self.serve(f"/v1/log/sha256/proof?leaf_index={i}", body)

    def anchor(self, leaf: int, size: int, tsa: "Tsa", key=None, root=None, version=2, message=None) -> None:
        root = root or mth(b3, self.b3[:size])
        msg = f"emem.anchor.v{version}\nlog {b32((key or self.key).pub)}\nsize {size}\nroot {b32(root)}\n"
        if version == 2:
            msg += f"sha256 {b64(mth(sha, self.sha[:size]))}\norigin {ORIGIN}\n"
        msg = message or msg
        row = {"tsa": "digicert", "tree_size": size, "message": msg, "response_b64": b64(tsa.stamp(msg.encode()))}
        self.serve(f"/v1/log/anchors?covering={leaf}", {"anchors": [row]})
        if 0 < size <= len(self.b3) and leaf < size:
            self.inclusion(leaf, size=size, route_size=True)
            proof = [b32(x) for x in cons(b3, size, self.b3)]
            self.serve(f"/v1/log/consistency?first={size}&second={len(self.b3)}", {"consistency_proof_b32": proof})


class Tsa:
    """A time-stamping authority of openssl's, under a root of its own."""

    CNF = """
[req]
distinguished_name = dn
prompt = no
[dn]
CN = test time stamping
[ca_ext]
basicConstraints = critical,CA:true
keyUsage = critical,keyCertSign
[tsa_ext]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,timeStamping
[tsa]
default_tsa = t
[t]
serial = serial
signer_digest = sha256
default_policy = 1.2.3.4.1
digests = sha256
ess_cert_id_chain = no
"""

    def __init__(self, folder: Path) -> None:
        self.dir = folder
        folder.mkdir()
        (folder / "c.cnf").write_text(self.CNF)
        (folder / "serial").write_text("01\n")
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
                "-subj", "/CN=test root", "-config", "c.cnf", "-extensions", "ca_ext", cwd=folder)
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "tsa.key", "-out", "tsa.csr", "-config", "c.cnf", cwd=folder)
        openssl("x509", "-req", "-in", "tsa.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
                "-extfile", "c.cnf", "-extensions", "tsa_ext", "-out", "tsa.pem", cwd=folder)
        (folder / "roots").mkdir()
        openssl("x509", "-in", "ca.pem", "-outform", "DER", "-out", "roots/digicert-trusted-root-g4.der", cwd=folder)

    def stamp(self, data: bytes) -> bytes:
        (self.dir / "data").write_bytes(data)
        openssl("ts", "-query", "-data", "data", "-sha256", "-cert", "-out", "q.tsq", cwd=self.dir)
        openssl("ts", "-reply", "-queryfile", "q.tsq", "-signer", "tsa.pem", "-inkey", "tsa.key", "-chain", "ca.pem",
                "-config", "c.cnf", "-section", "t", "-out", "r.tsr", cwd=self.dir)
        return (self.dir / "r.tsr").read_bytes()


class Recipes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp())
        cls.bin = cls.tmp / "bin"
        cls.bin.mkdir()
        for name, text in (("curl", CURL), ("b3sum", B3SUM)):
            f = cls.bin / name
            f.write_text(text)
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
        cls.tsa = Tsa(cls.tmp / "tsa")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(dir=self.tmp))
        self.mark = self.work / "EXECUTED"
        self.node = Node(self.work / "node")

    def run_recipe(self, *args: str, script: Path = RECIPES, **more: str) -> "subprocess.CompletedProcess[str]":
        env = dict(
            os.environ,
            PATH=f"{self.bin}:{os.environ['PATH']}",
            FAKE_NODE=str(self.node.dir),
            TSA_ROOTS=str(self.tsa.dir / "roots"),
            MARK=str(self.mark),
        )
        env.pop("B3SUM", None)
        env.update(more)
        return subprocess.run(
            ["bash", str(script), *args], capture_output=True, text=True, env=env, timeout=300, cwd=self.work
        )

    def good(self, *args: str) -> str:
        r = self.run_recipe(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("FAIL", r.stdout)
        lines = r.stdout.splitlines()
        passes = [i for i, x in enumerate(lines) if x.startswith("PASS ") and not x.startswith("PASS CONTROL")]
        self.assertTrue(passes, r.stdout)
        for i in passes:
            self.assertTrue(lines[i + 1].startswith("PASS CONTROL "), f"no CONTROL after: {lines[i]}")
        return r.stdout

    def bad(self, *args: str, no: str = "") -> str:
        """The recipe fails, runs nothing it was sent, and does not print the
        PASS line for `no`."""
        r = self.run_recipe(*args)
        self.assertFalse(self.mark.exists(), "a value from the node was run:\n" + r.stdout + r.stderr)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual([x for x in r.stdout.splitlines() if x.startswith("FAIL")], r.stdout.splitlines()[-1:], r.stdout)
        if no:
            self.assertNotIn(f"PASS {no}\n", r.stdout)
        return r.stdout

    @property
    def shell(self) -> str:
        # A subscript of a variable that is set: bash expands it in arithmetic.
        # (A name that is not set stops at `set -u` first.)
        return "W[$(touch $MARK)]"

    # -- what holds --------------------------------------------------------

    def test_every_recipe_passes_on_an_honest_node(self) -> None:
        self.assertIn("PASS sth: the head's signature", self.good("sth", URL))
        self.assertIn("PASS checkpoint: the checkpoint's ed25519 line", self.good("checkpoint", URL))
        for leaf in (0, 3, 6):
            self.assertIn("PASS blake3 inclusion", self.good("inclusion", URL, str(leaf)))
            self.assertIn("PASS sha256 inclusion", self.good("twin-inclusion", URL, str(leaf)))
        for size, version in ((7, 2), (6, 2), (5, 1), (4, 2), (3, 1), (1, 2)):
            self.node.anchor(0, size, self.tsa, version=version)
            self.assertIn("PASS anchor digicert", self.good("anchor", URL, "0"))
        raw = b"fact bytes"
        self.node.serve(f"/v1/facts/{b32(b3(raw))}", raw)
        self.assertIn("PASS fact content id", self.good("fact", URL, b32(b3(raw))))
        self.assertIn("PASS receipt signature", self.good("receipt", URL, str(self.receipt())))

    def receipt(self, **change) -> Path:
        r = {
            "preimage_version": 2,
            "request_id": "01ABC",
            "served_at": "2026-12-02T08:00:00Z",
            "primitive": "emem.recall",
            "cells": ["defi.zb592.nUkO.zEzE"],
            "fact_cids": ["a" * 52],
            "source_versions": {"a.b": "1", "a": "v 2"},
            "merkle_proof": {"root": list(range(32)), "leaf_index": 3, "path": [[7] * 32], "version": 1},
            "responder_pubkey_b32": b32(self.node.key.pub),
        }
        manifest = b"\xa2" + b"\x61a" + b"\x63v 2" + b"\x63a.b" + b"\x611"
        merkle = preimage(
            b"merkle", (1, bytes(range(32))), (2, struct.pack("<I", 3)), (3, b"\x07" * 32), (4, b"\x01")
        )
        pre = preimage(
            b"receipt",
            (1, b"01ABC"), (2, b"2026-12-02T08:00:00Z"), (6, b3(manifest).hex().encode()), (7, b"emem.recall"),
            (8, [b"defi.zb592.nUkO.zEzE"]), (9, [b"a" * 52]), (11, b3(merkle).hex().encode()),
        )
        r["signature_b32"] = b32(self.node.key.sign(b3(pre)))
        for k, v in change.items():
            if k == "proof":
                r["merkle_proof"].update(v)
            else:
                r[k] = v
        f = self.work / "receipt.json"
        f.write_text(json.dumps({"receipt": r}))
        return f

    # -- 1: no value is run ------------------------------------------------

    def test_a_checkpoint_size_that_is_shell_code_is_not_run(self) -> None:
        """Signed or not: the reviewer's case, line 2 of the checkpoint."""
        for key in (self.node.twin_key, self.node.other):
            self.node.proof(1, checkpoint=self.node.checkpoint(size=self.shell, key=key))
            self.bad("twin-inclusion", URL, "1", no="sha256 inclusion")
            self.node.serve("/v1/log/sha256/checkpoint", self.node.checkpoint(size=self.shell, key=key))
            self.bad("checkpoint", URL)

    def test_values_that_are_shell_code_are_not_run(self) -> None:
        sh = self.shell
        self.node.inclusion(1, tree_size=sh)
        self.bad("inclusion", URL, "1", no="blake3 inclusion")
        for field in ("tree_size", "signed_at", "root_b32", "responder_pubkey_b32", "signature_b32"):
            self.node.inclusion(1, sth=dict(self.node.sth(), **{field: sh}))
            self.bad("inclusion", URL, "1", no="blake3 inclusion")
            self.node.serve("/v1/log/sth", {"sth": dict(self.node.sth(), **{field: sh})})
            self.bad("sth", URL)
        self.node.serve("/v1/log/sth", {"sth": self.node.sth()})
        self.node.inclusion(1, audit_path_b32=[sh, sh])
        self.bad("inclusion", URL, "1", no="blake3 inclusion")
        for field in ("leaf_index", "version", "root"):
            f = self.receipt(proof={field: sh})
            self.bad("receipt", URL, str(f), no="receipt signature")
        for message in (
            f"emem.anchor.v1\nlog {b32(self.node.key.pub)}\nsize {sh}\nroot {'a' * 52}\n",
            f"{sh}\nlog x\nsize 5\nroot x\n",
            f"emem.anchor.v1\nlog {sh}\nsize 5\nroot {'a' * 52}\n",
        ):
            self.node.anchor(1, 5, self.tsa, message=message)
            self.bad("anchor", URL, "1", no="anchor digicert")

    def test_arguments_that_are_shell_code_are_not_run(self) -> None:
        for leaf in (self.shell, "-1", "01", "1e3", "", "0x1", "9" * 19):
            for recipe in ("inclusion", "twin-inclusion", "anchor"):
                self.bad(recipe, URL, leaf)
        self.bad("fact", URL, "../../etc/passwd")
        self.bad("sth", "file:///etc/passwd")
        self.assertEqual(self.run_recipe("inclusion", URL).returncode, 2)

    # -- 5: the anchor is bound to the log, the head and the leaf -----------

    def test_a_genuine_time_stamp_over_another_text_is_no_anchor(self) -> None:
        n = self.node
        for kw in (
            {"key": n.other},  # another log's head
            {"root": b3(b"another tree")},  # a root the leaf is not under
            {"message": "any text with a genuine token\n"},
            {"message": f"emem.anchor.v1\nlog {b32(n.key.pub)}\nsize 5\nroot {b32(mth(b3, n.b3[:5]))}\nmore\n"},
        ):
            n.anchor(1, 5, self.tsa, **kw)
            self.bad("anchor", URL, "1", no="anchor digicert")
        # A stamped head that does not hold the leaf.
        n.anchor(1, 1, self.tsa)
        self.bad("anchor", URL, "1", no="anchor digicert")

    def test_a_stamped_head_that_is_no_prefix_of_the_signed_one_fails(self) -> None:
        """A fork: the stamped tree holds the leaf, and the log does not
        extend it."""
        n = self.node
        fork = n.b3[:4] + [b3(b"\0" + b3(b"another"))]
        n.anchor(1, 5, self.tsa, root=mth(b3, fork))
        n.serve(
            "/v1/log/inclusion?leaf_index=1&tree_size=5",
            {"audit_path_b32": [b32(x) for x in path(b3, 1, fork)]},
        )
        out = self.bad("anchor", URL, "1", no="anchor digicert")
        self.assertIn("not a prefix of the signed head", out)
        # And at the signed size: another root than the signed one.
        fork = n.b3[:6] + [b3(b"\0" + b3(b"another"))]
        n.anchor(1, 7, self.tsa, root=mth(b3, fork))
        n.serve(
            "/v1/log/inclusion?leaf_index=1&tree_size=7",
            {"audit_path_b32": [b32(x) for x in path(b3, 1, fork)]},
        )
        self.assertIn("not the signed head's", self.bad("anchor", URL, "1", no="anchor digicert"))

    def test_an_anchor_with_another_entry_fails(self) -> None:
        self.node.anchor(1, 5, self.tsa)
        self.node.entry(1, b"another record")
        self.bad("anchor", URL, "1", no="anchor digicert")

    def test_a_head_by_another_key_is_no_head_for_an_anchor(self) -> None:
        self.node.anchor(1, 5, self.tsa)
        self.node.serve("/v1/log/sth", {"sth": self.node.sth(key=self.node.other)})
        self.bad("anchor", URL, "1", no="anchor digicert")

    # -- 6: the inclusion proof is under the published key's signed head ----

    def test_a_head_by_another_key_fails(self) -> None:
        for sth in (self.node.sth(key=self.node.other), self.node.sth(key=self.node.other, said_key=self.node.key)):
            self.node.inclusion(1, sth=sth)
            self.bad("inclusion", URL, "1", no="blake3 inclusion")
            self.node.serve("/v1/log/sth", {"sth": sth})
            self.bad("sth", URL, no="sth: the head's signature")

    def test_the_size_is_the_signed_one(self) -> None:
        """Leaf 6 of 7 shown as "leaf 3 of 4" of a head signed for 7, which
        has the same walk: the proof's own tree_size is not signed, so it must
        be the signed one."""
        n = self.node
        p = [b32(x) for x in path(b3, 6, n.b3)]
        n.inclusion(3, tree_size=4, audit_path_b32=p, entry_hash_b32=b32(b3(n.entries[6])))
        n.entry(3, n.entries[6])
        self.bad("inclusion", URL, "3", no="blake3 inclusion")
        self.bad("inclusion", URL, "7")

    # -- empty bodies, statuses and half answers ----------------------------

    def test_an_empty_or_refused_answer_is_a_failure(self) -> None:
        self.node.anchor(1, 5, self.tsa)
        for body, status in ((b"", 200), (b"", 503), (None, 503), (None, 301)):
            for route, args in (
                ("/v1/log/sth", ("sth", URL)),
                ("/.well-known/emem.json", ("sth", URL)),
                ("/v1/log/inclusion?leaf_index=1", ("inclusion", URL, "1")),
                ("/v1/log/entries?start=1&end=2", ("inclusion", URL, "1")),
                ("/v1/log/sha256", ("checkpoint", URL)),
                ("/v1/log/sha256/checkpoint", ("checkpoint", URL)),
                ("/v1/log/sha256/proof?leaf_index=1", ("twin-inclusion", URL, "1")),
                ("/v1/log/anchors?covering=1", ("anchor", URL, "1")),
                ("/v1/log/consistency?first=5&second=7", ("anchor", URL, "1")),
            ):
                was = (self.node.dir / self.node.routes[route][1]).read_bytes()
                self.node.serve(route, was if body is None else body, status)
                out = self.bad(*args)
                self.assertNotIn("published key\n", "".join(x for x in out.splitlines(True) if x.startswith("PASS")))
                self.node.serve(route, was)

    def test_two_documents_in_one_answer_are_refused(self) -> None:
        good = json.dumps({"sth": self.node.sth()}).encode()
        evil = json.dumps({"sth": self.node.sth(key=self.node.other)}).encode()
        self.node.serve("/v1/log/sth", evil + good)
        self.bad("sth", URL)

    def test_the_script_alone_takes_a_root_by_its_hash(self) -> None:
        """A reader downloads recipes.sh and has no repository beside it."""
        self.node.anchor(1, 5, self.tsa)
        text = RECIPES.read_text()
        pinned = dict(re.findall(r"^(DIGICERT|SECTIGO)_SHA256=([0-9a-f]{64})$", text, re.M))
        roots = HERE / "roots"
        for name, file in (("DIGICERT", "digicert-trusted-root-g4"), ("SECTIGO", "usertrust-rsa-certification-authority")):
            self.assertEqual(pinned[name], sha((roots / f"{file}.der").read_bytes()).hex())
        ca = (self.tsa.dir / "ca.pem").read_text()
        other = ssl.DER_cert_to_PEM_cert((roots / "usertrust-rsa-certification-authority.der").read_bytes())
        bundle, wrong, alone = self.work / "bundle.pem", self.work / "wrong.pem", self.work / "recipes.sh"
        bundle.write_text("# a list\n" + other + ca)
        wrong.write_text(other)
        none = str(self.work / "none")
        alone.write_text(text.replace(pinned["DIGICERT"], sha(ssl.PEM_cert_to_DER_cert(ca)).hex()))
        r = self.run_recipe("anchor", URL, "1", script=alone, TSA_ROOTS=none, CA_BUNDLE=str(bundle))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"the root is the pinned one, from {bundle}", r.stdout)
        self.assertIn("PASS CONTROL anchor digicert", r.stdout)
        # The root is not in the list; and the list holds the signer's root, which is not the pinned one.
        for script, listed, says in ((alone, wrong, "no root with SHA-256"), (RECIPES, bundle, "FAIL anchor digicert")):
            r = self.run_recipe("anchor", URL, "1", script=script, TSA_ROOTS=none, CA_BUNDLE=str(listed))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(says, r.stdout)
            self.assertNotIn("PASS anchor digicert", r.stdout)

    def test_no_anchor_is_a_failure(self) -> None:
        self.node.serve("/v1/log/anchors?covering=1", {"anchors": []})
        self.bad("anchor", URL, "1")

    # -- the checkpoint ----------------------------------------------------

    def test_a_checkpoint_not_by_the_published_key_fails(self) -> None:
        n = self.node
        for cp in (
            n.checkpoint(key=n.other),
            n.checkpoint(origin="another.test/log"),
            n.checkpoint().replace(b"\n7\n", b"\n8\n"),
            n.checkpoint() + n.checkpoint().rsplit(b"\n", 2)[1] + b"\n",
            n.checkpoint().split(b"\n\n")[0] + b"\n\n",
        ):
            n.serve("/v1/log/sha256/checkpoint", cp)
            self.bad("checkpoint", URL, no="checkpoint: the checkpoint's ed25519 line")
            n.proof(1, checkpoint=cp)
            self.bad("twin-inclusion", URL, "1", no="sha256 inclusion")

    def test_a_changed_receipt_fails(self) -> None:
        for change in (
            {"request_id": "01ABD"},
            {"request_id": "01ABC\n"},
            {"cells": ["defi.zb592.nUkO.zEzE\nx"]},
            {"source_versions": {"a": "v 2"}},
            {"responder_pubkey_b32": b32(self.node.other.pub)},
            {"scope": "x"},
        ):
            self.bad("receipt", URL, str(self.receipt(**change)), no="receipt signature")


class VerifyLog(unittest.TestCase):
    def test_an_index_is_a_whole_number_below_the_size(self) -> None:
        """Python's int() takes "-1", "+3", " 3" and "1_0", and a walk from -1
        reached the root as leaf 3 of 4 does."""
        with tempfile.TemporaryDirectory() as tmp:
            node = Node(Path(tmp) / "node", n=4)
            vkey = f"{ORIGIN}+{node.key_id.hex()}+" + b64(b"\x01" + node.twin_key.pub)
            record = Path(tmp) / "record"
            record.write_bytes(node.entries[3])
            good = (node.dir / node.routes["/v1/log/sha256/proof?leaf_index=3"][1]).read_bytes()
            inc = json.loads((node.dir / node.routes["/v1/log/inclusion?leaf_index=3"][1]).read_text())
            for index, want in (("3", 0), ("-1", 1), ("-5", 1), ("+3", 1), (" 3", 1), ("03", 1), ("4", 1), ("", 1)):
                proof = Path(tmp) / "proof"
                proof.write_bytes(good.replace(b"index 3\n", f"index {index}\n".encode()))
                r = subprocess.run(
                    [sys.executable, str(VERIFY_LOG), "tlog-proof", str(proof), str(record), "--vkey", vkey],
                    capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, want, f"index {index!r}: {r.stdout}{r.stderr}")
                self.assertIn("VALID" if want == 0 else "INVALID", r.stdout)
            for index, want in ((3, 0), (-1, 1), (3.9, 1), (True, 1)):
                f = Path(tmp) / "inc.json"
                f.write_text(json.dumps(dict(inc, leaf_index=index)))
                r = subprocess.run(
                    [sys.executable, str(VERIFY_LOG), "inclusion", str(f), "--pubkey", b32(node.key.pub)],
                    capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, want, f"leaf_index {index!r}: {r.stdout}{r.stderr}")
                self.assertIn("inclusion    " + ("VALID" if want == 0 else "INVALID"), r.stdout)


if __name__ == "__main__":
    unittest.main()
