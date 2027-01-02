#!/usr/bin/env python3
"""Tests for emem_signer.py, driven over stdio as Claude Code drives it.

    python3 test_signer.py

Every seed here is a throwaway made with os.urandom, or the public test
seed 00 01 .. 1f that the emem SDK tests use. The tests use no network. Most
need the `cryptography` package, as the signer does; without it they are
skipped, unless EMEM_TESTS_REQUIRE_CRYPTOGRAPHY=1 makes a missing package a
failure.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from emem_crypto import blake3, ed25519_verify  # noqa: E402

try:
    import cryptography  # noqa: F401
    import emem_sealed
except ImportError:
    emem_sealed = None
if emem_sealed is None and os.environ.get("EMEM_TESTS_REQUIRE_CRYPTOGRAPHY") == "1":
    sys.exit("EMEM_TESTS_REQUIRE_CRYPTOGRAPHY=1, and the cryptography package is missing")


def b32d(s: str) -> bytes:
    s = s.upper()
    return base64.b32decode(s + "=" * ((8 - len(s) % 8) % 8))


def digest(verb: str, path: str, text: str, base: str) -> bytes:
    return blake3(b"emem.memory_write.v2|" + verb.encode() + b"|" + path.encode() + b"|"
                  + blake3(text.encode()).digest() + b"|" + base.encode()).digest()


def run(env: dict, lines: list) -> tuple[list, str]:
    """(replies, raw output) for raw lines on the server's standard input."""
    e = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_PLUGIN")}
    e.update(env)
    data = b"".join((x if isinstance(x, bytes) else json.dumps(x, ensure_ascii=False).encode("utf-8")) + b"\n"
                    for x in lines)
    r = subprocess.run([sys.executable, str(HERE / "emem_signer.py")], input=data, capture_output=True, env=e,
                       timeout=60)
    if r.returncode != 0:
        raise AssertionError(r.stderr.decode())
    return [json.loads(line) for line in r.stdout.splitlines()], (r.stdout + r.stderr).decode()


def tool(i: int, name: str, args) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}


def call(env: dict, calls: list) -> tuple[list, list, str]:
    """(tools, [(text, is_error)], raw stdout) for a list of (tool, arguments)."""
    lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}]
    replies, raw = run(env, lines + [tool(i, name, args) for i, (name, args) in enumerate(calls, 2)])
    results = [(x["result"]["content"][0]["text"], x["result"]["isError"]) for x in replies[2:]]
    return replies[1]["result"]["tools"], results, raw


def derivation(body_hash_hex: str) -> str:
    return blake3(b"emem.memory_write|derive|/v1/derive|" + bytes.fromhex(body_hash_hex)).hexdigest()


SEED, ROLE = "CLAUDE_PLUGIN_OPTION_SIGNING_SEED_HEX", "CLAUDE_PLUGIN_OPTION_SIGNING_ROLE"
TEST_SEED = bytes(range(32)).hex()
BODY_HASH = "2e50882f0abc04924abfe439ec035a560185412ff42b24f04eae5d7c970b069e"
DERIVE_DIGEST = "5227aafdca3d19f4a982a07fc816360ddc421f62e9166c648f0aaad37ab1290f"


class Server(unittest.TestCase):
    """What holds with or without the `cryptography` package."""

    def test_the_version_is_the_manifest_version(self):
        manifest = json.loads((HERE.parent / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        replies, _ = run({}, [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}])
        self.assertEqual(replies[0]["result"]["serverInfo"]["version"], manifest["version"])

    def test_each_option_arrives_under_the_name_the_directory_asks_for(self):
        root = HERE.parent
        options = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["userConfig"]
        env = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["emem-signer"]["env"]
        self.assertEqual(env, {f"CLAUDE_PLUGIN_OPTION_{k.upper()}": "${user_config.%s}" % k for k in options})
        # The server names each variable in full where it reads it, and reads no other.
        source = (HERE / "emem_signer.py").read_text(encoding="utf-8")
        reads = re.findall(r'os\.environ(?:\.get\("([A-Z_]+)")?', source)
        self.assertEqual(sorted(reads), sorted([*env, "CLAUDE_PLUGIN_DATA"]))

    def test_only_the_tools_that_sign_are_not_read_only(self):
        tools, _, _ = call({}, [])
        self.assertEqual({t["name"]: t["annotations"]["readOnlyHint"] for t in tools},
                         {"signer_whoami": True, "signer_sign_write": False, "signer_sign_digest": False,
                          "signer_open_sealed": True})
        for t in tools:
            self.assertEqual(t["annotations"]["title"], t["title"])

    def test_a_bad_request_does_not_end_the_server(self):
        bad = [b"not json", b"\xff\xfe", b"[1]", b"7", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"},
               tool(2, "signer_whoami", [1]), tool(3, "no_such_tool", {}), {"jsonrpc": "2.0", "id": 4, "method": "nope"}]
        replies, _ = run({}, bad + [{"jsonrpc": "2.0", "id": 99, "method": "ping"}])
        self.assertEqual(len(replies), len(bad) + 1)
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": 99, "result": {}})

    def test_a_missing_package_is_named_and_no_command_is_given(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "cryptography.py").write_text("raise ImportError('blocked for the test')\n", encoding="utf-8")
            data = str(Path(d) / "plugin data")
            replies, raw = run({"PYTHONPATH": d, SEED: TEST_SEED, "CLAUDE_PLUGIN_DATA": data},
                               [tool(1, "signer_whoami", {})])
            said = json.loads(replies[0]["result"]["content"][0]["text"])
            self.assertFalse(said["configured"])
            self.assertIn("step 3 of this plugin's README", said["reason"])
            self.assertIn(os.path.join(data, "python"), said["reason"])
            self.assertNotIn("pip", said["reason"])
            self.assertNotIn(TEST_SEED, raw)


class Digest(unittest.TestCase):
    def test_local_digest_reproduces_a_digest_the_server_named(self):
        # Refusal of an unsigned create of "hello", recorded 2026-09-28.
        d = digest("create", "/memories/by_attester/abcdefgh/probe.md", "hello", "absent").hex()
        self.assertTrue(d.startswith("a2f3d2bd") and d.endswith("195368"), d)


    def test_derivation_digest_is_the_one_the_server_builds(self):
        # From the emem server's own code (crates/emem-primitives/src/derive.rs), for the derivation its tests use.
        self.assertEqual(derivation(BODY_HASH), DERIVE_DIGEST)


@unittest.skipIf(emem_sealed is None, "the cryptography package is not installed")
class Signer(unittest.TestCase):
    def setUp(self):
        self.seed = os.urandom(32).hex()
        _, res, _ = call({SEED: self.seed}, [("signer_whoami", {})])
        self.pub = json.loads(res[0][0])["pubkey_b32"]
        self.path = f"/memories/by_attester/{self.pub[:8]}/scratch/note.md"
        self.text = "# note\n\nhello\n"

    def env(self, role=None):
        e = {SEED: self.seed}
        if role is not None:
            e[ROLE] = role
        return e

    def test_unconfigured(self):
        _, res, _ = call({}, [("signer_whoami", {}), ("signer_open_sealed", {"sealed_note": "x"})])
        w = json.loads(res[0][0])
        self.assertEqual((w["configured"], w["role"]), (False, None))
        self.assertTrue(res[1][1])

    def test_role_is_reported_and_a_placeholder_is_no_role(self):
        _, res, _ = call(self.env("agent"), [("signer_whoami", {})])
        self.assertEqual(json.loads(res[0][0])["role"], "agent")
        _, res, _ = call(self.env("${user_config.signing_role}"), [("signer_whoami", {})])
        self.assertIsNone(json.loads(res[0][0])["role"])

    def test_signs_without_a_refusal_first(self):
        args = {"verb": "create", "path": self.path, "text": self.text, "base": "absent"}
        _, res, _ = call(self.env("agent"), [
            ("signer_sign_write", args),
            ("signer_sign_write", dict(args, expected_digest_hex="00" * 32)),
            ("signer_sign_write", dict(args, expected_digest_hex=digest("create", self.path, self.text, "absent").hex())),
        ])
        r = json.loads(res[0][0])
        self.assertTrue(ed25519_verify(b32d(r["pubkey_b32"]), b32d(r["sig_b32"]),
                                       digest("create", self.path, self.text, "absent")))
        self.assertTrue(res[1][1])
        self.assertIn("Nothing was signed", res[1][0])
        self.assertFalse(res[2][1])

    def test_a_witness_key_signs_notes_only_when_confirmed(self):
        args = {"verb": "create", "path": self.path, "text": self.text, "base": "absent"}
        witness_path = f"/memories/by_attester/{self.pub[:8]}/witness/sth-1.md"
        for role in ("witness", "Transparency-log Witness"):
            _, res, _ = call(self.env(role), [
                ("signer_sign_write", args),
                ("signer_sign_write", dict(args, confirm_role=True)),
                ("signer_sign_write", dict(args, path=witness_path)),
                ("signer_sign_write", dict(args, confirm_role="true")),
            ])
            self.assertTrue(res[0][1] and "confirm_role: true" in res[0][0] and "sig_b32" not in res[0][0], role)
            self.assertFalse(res[1][1], role)
            self.assertFalse(res[2][1], role)
            self.assertTrue(res[3][1], role)
        _, res, _ = call(self.env("operator"), [("signer_sign_write", args)])
        self.assertFalse(res[0][1])

    def test_the_signature_is_the_one_every_emem_client_makes(self):
        # The fixed vector of sdks/emem-py/tests/test_signing.py, which the server code is pinned to.
        _, res, _ = call({SEED: TEST_SEED}, [("signer_sign_write", {
            "verb": "create", "path": "/memories/by_attester/aoqqpp7t/note.md", "text": "hello emem", "base": "absent"})])
        r = json.loads(res[0][0])
        self.assertEqual(r["pubkey_b32"], "aoqqpp7tzyil4hlq3umoos6atft6jvrqtosq2xy53sdgiesvgg4a")
        self.assertEqual(r["sig_b32"], "kcpqxzsd3nduh6fibjpn5ejpotz3r4bmetqui26rx5wb3sg7rlswmhpcm3ewbfz3"
                                       "dvscnamctjg23c3teq26iihx45zkji6augmtyaq")

    def test_the_digest_tool_signs_derivations_and_nothing_else(self):
        folder, empty = f"/memories/by_attester/{self.pub[:8]}/", blake3(b"").hexdigest()
        other = {
            "a delete of every note": digest("delete", folder, "", "absent").hex(),
            "a delete of one note": digest("delete", self.path, "", "3aytp566f6s4nvb64ex2pn5o5i").hex(),
            "a rename": digest("rename", self.path, self.path + ".old", "absent").hex(),
            "a new note": digest("create", self.path, self.text, "absent").hex(),
        }
        calls = [("signer_sign_digest", {"digest_hex": DERIVE_DIGEST, "body_hash_hex": BODY_HASH})]
        for d in other.values():
            calls += [("signer_sign_digest", {"digest_hex": d}),
                      ("signer_sign_digest", {"digest_hex": d, "body_hash_hex": empty}),
                      ("signer_sign_digest", {"digest_hex": d, "body_hash_hex": d})]
        calls += [("signer_sign_write", {"verb": v, "path": folder, "text": "", "base": "absent"})
                  for v in ("delete", "rename", "supersede")]
        _, res, _ = call(self.env("agent"), calls)
        ok = json.loads(res[0][0])
        self.assertTrue(ed25519_verify(b32d(ok["pubkey_b32"]), b32d(ok["sig_b32"]), bytes.fromhex(DERIVE_DIGEST)))
        for text, is_error in res[1:]:
            self.assertTrue(is_error and "Nothing was signed" in text and "sig_b32" not in text, text)

    def test_a_witness_key_signs_a_derivation_only_when_confirmed(self):
        args = {"digest_hex": DERIVE_DIGEST, "body_hash_hex": BODY_HASH}
        _, res, _ = call(self.env("witness"), [("signer_sign_digest", args),
                                               ("signer_sign_digest", dict(args, confirm_role=True))])
        self.assertTrue(res[0][1] and "sig_b32" not in res[0][0])
        self.assertFalse(res[1][1])

    def test_base_is_a_file_cid_or_absent(self):
        args = {"verb": "create", "path": self.path, "text": self.text}
        _, res, _ = call(self.env(), [("signer_sign_write", dict(args, base=b)) for b in
                                      ("absent", "3aytp566f6s4nvb64ex2pn5o5i", "", "x|y|absent", "ABSENT")])
        self.assertEqual([is_error for _, is_error in res], [False, False, True, True, True])

    def test_an_accent_signs_the_same_on_every_platform(self):
        text = "Caf\u00e9, \u65e5\u672c \U0001f6f0\n"
        want = digest("create", self.path, text, "absent").hex()
        for extra in ({}, {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}):
            _, res, _ = call(dict(self.env(), **extra), [("signer_sign_write", {
                "verb": "create", "path": self.path, "text": text, "base": "absent"})])
            self.assertEqual(json.loads(res[0][0])["digest_hex"], want, extra)

    def test_a_value_of_the_wrong_kind_is_refused_by_name(self):
        args = {"verb": "create", "path": self.path, "text": self.text, "base": "absent"}
        lone = json.dumps(tool(1, "signer_sign_write", dict(args, text="\ud800"))).encode("ascii")
        replies, _ = run(self.env(), [lone, tool(2, "signer_sign_write", dict(args, expected_digest_hex=5)),
                                      tool(3, "signer_sign_write", dict(args, text=None)),
                                      tool(4, "signer_open_sealed", {"sealed_note": 5})])
        for reply, name in zip(replies, ("text", "expected_digest_hex", "text", "sealed_note")):
            result = reply["result"]
            self.assertTrue(result["isError"] and name in result["content"][0]["text"], result)

    def test_open_sealed(self):
        author = self.pub
        note = emem_sealed.seal("meet at the north gate\n".encode(), self.pub, author)
        binary = emem_sealed.seal(b"\xff\xfe\x00", self.pub, author)
        lines = note.splitlines(keepends=True)
        i = next(n for n, line in enumerate(lines) if line.startswith("```text")) + 1
        lines[i] = ("B" if lines[i][0] != "B" else "C") + lines[i][1:]
        tampered = "".join(lines)
        stranger = "a" * 52
        tools, res, raw = call(self.env(), [
            ("signer_open_sealed", {"sealed_note": note}),
            ("signer_open_sealed", {"sealed_note": note, "note_signer_pubkey_b32": author}),
            ("signer_open_sealed", {"sealed_note": note, "note_signer_pubkey_b32": stranger}),
            ("signer_open_sealed", {"sealed_note": tampered}),
            ("signer_open_sealed", {"sealed_note": binary}),
        ])
        self.assertIn("signer_open_sealed", [t["name"] for t in tools])
        first = json.loads(res[0][0])
        self.assertEqual(first["plaintext"], "meet at the north gate\n")
        self.assertEqual(first["header"]["recipient"], self.pub)
        self.assertIsNone(first["author_matches_note_signer"])
        self.assertTrue(json.loads(res[1][0])["author_matches_note_signer"])
        self.assertTrue(res[2][1] and "re-signed" in res[2][0])
        self.assertTrue(res[3][1] and "does not open" in res[3][0])
        self.assertEqual(base64.b64decode(json.loads(res[4][0])["plaintext_b64"]), b"\xff\xfe\x00")
        self.assertNotIn(self.seed, raw)

    def test_a_note_for_another_key_is_not_opened(self):
        other = os.urandom(32).hex()
        _, res, _ = call({SEED: other}, [("signer_whoami", {})])
        other_pub = json.loads(res[0][0])["pubkey_b32"]
        note = emem_sealed.seal(b"for the other key", other_pub, self.pub)
        _, res, raw = call(self.env(), [("signer_open_sealed", {"sealed_note": note})])
        self.assertTrue(res[0][1] and "sealed to" in res[0][0])
        self.assertNotIn(self.seed, raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
