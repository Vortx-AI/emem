#!/usr/bin/env python3
"""Offline checks for emem's RFC 6962 transparency log.

    verify_log.py sth STH.json
        Verify a signed tree head (the body of GET /v1/log/sth).

    verify_log.py inclusion INCLUSION.json [CONSISTENCY.json | PINNED_STH.json]
        Verify the STH carried in a GET /v1/log/inclusion response, then
        recompute its root from leaf_hash_b32, leaf_index and the audit path.
        A proof asked under an older tree_size walks to that size's root,
        which is not signed: add the GET /v1/log/consistency proof from that
        size to the reply's head, or the head you pinned at that size.

    verify_log.py consistency OLD_STH.json NEW_STH.json CONSISTENCY.json
        Verify both STHs, then check that the GET /v1/log/consistency proof
        (first = OLD size, second = NEW size) links OLD's root to NEW's root,
        i.e. the log only grew between them.

    verify_log.py checkpoint CHECKPOINT.txt --vkey VKEY
        Verify the SHA-256 twin's C2SP checkpoint (GET /v1/log/sha256/checkpoint)
        with its Ed25519 vkey (the `ed25519` key in GET /v1/log/sha256).

    verify_log.py tlog-proof PROOF.tlog-proof RECORD.bin --vkey VKEY
        Verify a c2sp.org/tlog-proof file (GET /v1/log/sha256/proof?leaf_index=<i>):
        its checkpoint, then the SHA-256 inclusion of the record bytes
        (entry_cbor_b32 of /v1/log/entries at the same index, decoded).
        entry = sha256(record), leaf = sha256(0x00 || entry), node = sha256(0x01 || l || r).

    verify_log.py --self-test
        Check the bundled BLAKE3 and Ed25519 code against published vectors.

    Add --pubkey KEY (base32) to any check to name the key a head must be
    signed by. Without it the key is emem.dev's published key. A head names
    its own signer, so a head signed by any other key, with any root, would
    otherwise print VALID.

Every argument is a file path. Nothing here touches the network, and the
only import outside the standard library is emem_crypto.py beside this script. Exit 0 when every check passed, 1 when one failed,
2 on bad input.

The rules are ported from crates/emem-attest/src/translog.rs and the STH
signer in crates/emem-api-rest/src/lib.rs:

  leaf  = blake3(0x00 || entry_hash)
  node  = blake3(0x01 || left || right)       lone nodes promoted, not duplicated
  sth   = ed25519 over PreimageV1("emem.translog.sth.v1"){1: u64_be tree_size,
          2: root (32 bytes), 3: signed_at (UTF-8), 4: responder pubkey (32 bytes)}

PreimageV1(domain) is blake3("emem.preimage.v1\\0" || u32le(len(domain)) ||
domain || segments), each segment tag || u32le(len) || bytes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from emem_crypto import blake3, ed25519_verify, self_test
except ImportError:
    sys.stderr.write("emem_crypto.py not found: keep it beside this script\n")
    sys.exit(2)


def b32d(s: str) -> bytes:
    s = s.strip().upper()
    return base64.b32decode(s + "=" * ((8 - len(s) % 8) % 8))


def load(arg: str):
    raw = sys.stdin.read() if arg == "-" else Path(arg).read_text()
    doc = json.loads(raw)
    if isinstance(doc, dict) and doc.get("schema") == "emem.error.v1":
        raise ValueError(f"{arg} is an error, not a log object: {doc.get('code')}: {doc.get('message')}")
    return doc


def sth_of(doc: dict) -> dict:
    return doc["sth"] if "sth" in doc else doc


def whole(v) -> int:
    """An index or a size: a whole number, 0 or more, in plain decimal."""
    s = v if isinstance(v, str) else str(v) if type(v) is int else ""
    if not s.isascii() or not s.isdigit() or (len(s) > 1 and s[0] == "0"):
        raise ValueError(f"not an index or a size: {v!r:.40}")
    return int(s)


def node(left: bytes, right: bytes) -> bytes:
    return blake3(b"\x01" + left + right).digest()


# emem.dev's responder key, as /.well-known/emem.json published it on
# 12 November 2026 (responder.pubkey_b32).
EMEM_DEV_PUBKEY = "777er3yihgifqmv5hmc2wwmyszgddzderzhsx6rex4yoakwomvka"
PINNED = [EMEM_DEV_PUBKEY]


def verify_sth(sth: dict) -> bool:
    if sth["responder_pubkey_b32"].strip().lower() != PINNED[0].strip().lower():
        print(f"sth          INVALID  tree_size={sth['tree_size']} signer={sth['responder_pubkey_b32']} is not the pinned key {PINNED[0]}"
              " (for another node or a rotated key, pass --pubkey <responder.pubkey_b32 from its /.well-known/emem.json>)")
        return False
    pk = b32d(sth["responder_pubkey_b32"])
    h = blake3()
    h.update(b"emem.preimage.v1\x00")
    dom = b"emem.translog.sth.v1"
    h.update(struct.pack("<I", len(dom)) + dom)
    for tag, data in (
        (1, struct.pack(">Q", int(sth["tree_size"]))),
        (2, b32d(sth["root_b32"])),
        (3, sth["signed_at"].encode()),
        (4, pk),
    ):
        h.update(bytes([tag]) + struct.pack("<I", len(data)) + data)
    if not ed25519_verify(pk, b32d(sth["signature_b32"]), h.digest()):
        print(f"sth          INVALID  tree_size={sth['tree_size']}")
        return False
    print(f"sth          VALID    tree_size={sth['tree_size']} signed_at={sth['signed_at']} signer={sth['responder_pubkey_b32']}")
    return True


def sha256_node(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def open_checkpoint(text: str, vkey: str):
    """A C2SP checkpoint (c2sp.org/signed-note, tlog-checkpoint) opened with
    one Ed25519 vkey, <name>+<hex key id>+<base64(0x01 || key)>. Lines from
    other keys are ignored, as signed-note requires. Returns (origin, size,
    root, name) or raises ValueError."""
    name, keyid_hex, b64 = vkey.strip().split("+", 2)
    raw = base64.b64decode(b64, validate=True)
    if raw[:1] != b"\x01" or len(raw) != 33:
        raise ValueError("not an Ed25519 vkey (type 0x01, 32-byte key)")
    if hashlib.sha256(name.encode() + b"\n" + raw).digest()[:4].hex() != keyid_hex:
        raise ValueError("the vkey's key id is not SHA-256(name || 0x0A || type || key)[:4]")
    split = text.rfind("\n\n")
    if split < 0:
        raise ValueError("no blank line between the note text and its signatures")
    body = text[: split + 1]
    lines = body.split("\n")
    origin, size, root = lines[0], whole(lines[1]), base64.b64decode(lines[2], validate=True)
    verified = False
    for line in text[split + 2 :].splitlines():
        if not line.startswith("— "):
            raise ValueError(f"not a signature line: {line[:40]!r}")
        _, n, s = line.split(" ", 2)
        sig = base64.b64decode(s, validate=True)
        if n != name or sig[:4].hex() != keyid_hex:
            continue
        if not ed25519_verify(raw[1:], sig[4:], body.encode()):
            raise ValueError("the line from the vkey's key does not verify")
        verified = True
    if not verified:
        raise ValueError("no signature line from the vkey's key")
    return origin, size, root, name


def root_from_inclusion(leaf: bytes, m: int, size: int, path: list[bytes], nodef=node):
    """RFC 6962 section 2.1.1 verification, as translog::verify_inclusion.
    `nodef` is the interior-node hash: BLAKE3 for the log of /v1/log/sth,
    sha256_node for its SHA-256 twin."""
    if not 0 <= m < size:
        return None
    fn, sn, acc = m, size - 1, leaf
    it = iter(path)
    while sn > 0:
        sib = next(it, None)
        if sib is None:
            return None
        if fn % 2 == 1 or fn == sn:
            acc = nodef(sib, acc)
            while fn % 2 == 0 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            acc = nodef(acc, sib)
        fn >>= 1
        sn >>= 1
    if next(it, None) is not None:
        return None
    return acc


def consistent(first_size, first_root, second_size, second_root, proof) -> bool:
    """RFC 6962 section 2.1.2 verification, as translog::verify_consistency."""
    if first_size == 0 or first_size > second_size:
        return False
    if first_size == second_size:
        return not proof and first_root == second_root
    proof = list(proof)
    fn, sn = first_size - 1, second_size - 1
    if first_size & (first_size - 1) == 0:
        proof.insert(0, first_root)
    if not proof:
        return False
    while fn % 2 == 1:
        fn >>= 1
        sn >>= 1
    fr = sr = proof[0]
    for c in proof[1:]:
        if sn == 0:
            return False
        if fn % 2 == 1 or fn == sn:
            fr = node(c, fr)
            sr = node(c, sr)
            while fn % 2 == 0 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            sr = node(sr, c)
        fn >>= 1
        sn >>= 1
    return sn == 0 and fr == first_root and sr == second_root


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        return 0 if self_test() else 1
    if len(sys.argv) < 3:
        sys.stderr.write(__doc__)
        return 2
    argv = sys.argv[1:]
    if "--pubkey" in argv:
        i = argv.index("--pubkey")
        if i + 1 >= len(argv):
            sys.stderr.write("--pubkey needs a key\n")
            return 2
        PINNED[0] = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    vkey = None
    if "--vkey" in argv:
        i = argv.index("--vkey")
        if i + 1 >= len(argv):
            sys.stderr.write("--vkey needs a vkey\n")
            return 2
        vkey = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) < 2:
        sys.stderr.write(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]

    if cmd in ("checkpoint", "tlog-proof"):
        if not vkey:
            sys.stderr.write("the SHA-256 twin's checks need --vkey: the ed25519 vkey from GET /v1/log/sha256\n")
            return 2
        try:
            if cmd == "checkpoint" and len(args) == 1:
                origin, size, root, name = open_checkpoint(Path(args[0]).read_text(encoding="utf-8"), vkey)
                print(f"checkpoint   VALID    origin={origin} size={size} root={base64.b64encode(root).decode()} key={name}")
                return 0
            if cmd == "tlog-proof" and len(args) == 2:
                lines = Path(args[0]).read_text(encoding="utf-8").split("\n")
                if lines[0] != "c2sp.org/tlog-proof@v1":
                    raise ValueError("not a c2sp.org/tlog-proof@v1 file")
                i = 2 if lines[1].startswith("extra ") else 1
                if not lines[i].startswith("index "):
                    raise ValueError("no index line")
                index = whole(lines[i][6:])
                i += 1
                path = []
                while lines[i] != "":
                    path.append(base64.b64decode(lines[i], validate=True))
                    i += 1
                origin, size, root, name = open_checkpoint("\n".join(lines[i + 1 :]), vkey)
                entry = hashlib.sha256(Path(args[1]).read_bytes()).digest()
                leaf = hashlib.sha256(b"\x00" + entry).digest()
                got = root_from_inclusion(leaf, index, size, path, nodef=sha256_node)
                ok = got is not None and got == root
                print(f"tlog-proof   {'VALID  ' if ok else 'INVALID'}  index={index} size={size} path={len(path)} hashes "
                      f"entry_sha256={entry.hex()} origin={origin}")
                return 0 if ok else 1
        except (OSError, ValueError, IndexError) as e:
            print(f"{cmd:<12} INVALID  {e}")
            return 1
        sys.stderr.write(__doc__)
        return 2

    try:
        docs = [load(a) for a in args]
    except (OSError, ValueError) as e:
        sys.stderr.write(f"{e}\n")
        return 2

    if cmd == "sth" and len(docs) == 1:
        return 0 if verify_sth(sth_of(docs[0])) else 1

    if cmd == "inclusion" and len(docs) in (1, 2):
        inc = docs[0]
        sth = sth_of(inc)
        ok = verify_sth(sth)
        if "leaf_hash_b32" in inc:
            leaf = b32d(inc["leaf_hash_b32"])
            # Both hashes are printed, so both must name one entry.
            if "entry_hash_b32" in inc and blake3(b"\x00" + b32d(inc["entry_hash_b32"])).digest() != leaf:
                print(f"inclusion    INVALID  entry_hash_b32 is not the entry of this leaf: leaf_index={inc['leaf_index']}")
                return 1
        else:
            leaf = blake3(b"\x00" + b32d(inc["entry_hash_b32"])).digest()
        path = [b32d(p) for p in inc["audit_path_b32"]]
        try:
            index, size = whole(inc["leaf_index"]), whole(inc["tree_size"])
        except ValueError as e:
            print(f"inclusion    INVALID  {e}")
            return 1
        got = root_from_inclusion(leaf, index, size, path)
        if size == int(sth["tree_size"]):
            same = got is not None and got == b32d(sth["root_b32"])
            print(f"inclusion    {'VALID  ' if same else 'INVALID'}  leaf_index={inc['leaf_index']} path={len(path)} hashes")
            return 0 if ok and same else 1
        # A proof under an older tree_size walks to that size's root, which is not signed. Bind it to a signed
        # head: the consistency proof from that size to the head in the reply, or the head you pinned there.
        walked = got is not None and ("root_b32" not in inc or got == b32d(inc["root_b32"]))
        if not walked:
            print(f"inclusion    INVALID  leaf_index={inc['leaf_index']} the path does not walk to the root at tree_size={size}")
            return 1
        if len(docs) == 1:
            print(f"inclusion    UNBOUND  leaf_index={inc['leaf_index']} walks to the unsigned root at tree_size={size}. Bind it: "
                  f"GET /v1/log/consistency?first={size}&second={sth['tree_size']}, or give the head you pinned at {size}")
            return 1
        extra = docs[1]
        if "consistency_proof_b32" in extra:
            if int(extra["first_size"]) != size or int(extra["second_size"]) != int(sth["tree_size"]):
                print(f"inclusion    INVALID  the consistency proof is not {size} -> {sth['tree_size']}")
                return 1
            proof = [b32d(p) for p in extra["consistency_proof_b32"]]
            bound = consistent(size, got, int(sth["tree_size"]), b32d(sth["root_b32"]), proof)
            how = f"bound to the signed head by a consistency proof, {size} -> {sth['tree_size']}"
        else:
            pinned = sth_of(extra)
            ok = verify_sth(pinned) and ok
            bound = int(pinned["tree_size"]) == size and got == b32d(pinned["root_b32"])
            how = f"the root of the head you pinned at {size}"
        print(f"inclusion    {'VALID  ' if bound else 'INVALID'}  leaf_index={inc['leaf_index']} path={len(path)} hashes, {how}")
        return 0 if ok and bound else 1

    if cmd == "consistency" and len(docs) == 3:
        old, new, cons = sth_of(docs[0]), sth_of(docs[1]), docs[2]
        ok = verify_sth(old) & verify_sth(new)
        if int(cons["first_size"]) != int(old["tree_size"]) or int(cons["second_size"]) != int(new["tree_size"]):
            print("consistency  INVALID  the proof's sizes do not match the two STHs; "
                  "request first=<old tree_size>&second=<new tree_size>")
            return 1
        proof = [b32d(p) for p in cons["consistency_proof_b32"]]
        same = consistent(int(old["tree_size"]), b32d(old["root_b32"]),
                          int(new["tree_size"]), b32d(new["root_b32"]), proof)
        print(f"consistency  {'VALID  ' if same else 'INVALID'}  {old['tree_size']} -> {new['tree_size']}, {len(proof)} hashes")
        return 0 if ok and same else 1

    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
