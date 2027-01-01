"""Sign the packs' index notes and the set file with one Ed25519 key.

Usage: python sign.py <packs dir> <key file> <label>
       python sign.py --new-key <key file>

The key file holds a 32-byte seed as base32. Only the signature changes a
pack's manifest.json: the root, the note and the data files stay the same,
so the same packs can be signed again with another key.
"""
import json, os, sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from ememdev.rlvr._common import b32, b32_decode, blake3
from ememdev.rlvr.export import _preimage_v1


def signature(key, domain, data):
    pub = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    digest = _preimage_v1(domain.encode(), ((1, blake3(data)), (2, pub)))
    return {"domain": domain, "signed_over": f'ed25519 over PreimageV1("{domain}"){{1: blake3(file bytes), 2: the 32-byte public key}}',
            "digest_hex": digest.hex(), "pubkey_b32": b32(pub), "sig_b32": b32(key.sign(digest))}


def main(root, key_file, label):
    key = Ed25519PrivateKey.from_private_bytes(b32_decode(Path(key_file).read_text().strip()))
    for folder in sorted(p.parent for p in root.glob("*/index.md")):
        m = json.loads((folder / "manifest.json").read_text())
        m["index"]["signature"] = signature(key, "emem.rlvr.pack.v1", (folder / "index.md").read_bytes())
        m["index"]["signed_by"] = label
        (folder / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    sig = signature(key, "emem.practice_pack.v1", (root / "SET.json").read_bytes())
    (root / "SET.sig.json").write_text(json.dumps({**sig, "signed_by": label}, indent=1) + "\n")
    print("signed by", sig["pubkey_b32"], "as", label)


if __name__ == "__main__":
    if sys.argv[1] == "--new-key":
        fd = os.open(sys.argv[2], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.write(fd, b32(os.urandom(32)).encode())
        os.close(fd)
    else:
        main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
