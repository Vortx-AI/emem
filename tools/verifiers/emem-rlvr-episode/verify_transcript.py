#!/usr/bin/env python3
"""Offline check of an emem RLVR episode transcript.

    verify_transcript.py FILE [--pubkey KEY] [--facts DIR]
        FILE is the reply of GET /v1/rlvr/episodes/<id>?facts=1, the reply
        of POST /v1/rlvr/episodes/close, or the transcript envelope alone.

    verify_transcript.py --self-test
        Check the bundled BLAKE3 and Ed25519 code against published vectors,
        then the transcript in vectors/transcript-v1.json, and that tampered
        copies of it fail.

Five checks, as the node that signs the transcript does them:

  1. blake3(body) is the envelope's cid, and its token is
     emem:episode:<handle>:<cid>. The handle is the episode's public name;
     the id, which opens the episode's tools, is in no record.
  2. The Ed25519 signature over
     PreimageV1("emem.rlvr.transcript.v1"){1: blake3(body), 2: responder key}
     holds under the PINNED key: emem.dev's published key unless you pass
     --pubkey. The envelope names its own signer, so a check against that
     name alone would pass for anyone's key.
  3. The bound: each call's bound is as_of (replay) or the moment of the call
     capped at the tasks' lock (live); every served reading's valid time and
     availability (valid time plus its source's stated latency) are at or
     before its call's bound; every latency the transcript applied is at least
     the one stated in LATENCIES below.
  4. With the readings' bytes (FILE's "facts", hex, or DIR/<cid>.cbor from
     GET /v1/facts/<cid> with Accept: application/cbor): each hashes to its
     cid and is a primary reading of the stated cell and band, by the stated
     reader, valid at the stated time.
  5. The log (FILE's "log"): the note at
     /memories/by_attester/<pinned key's first 8 characters>/rlvr/episodes/<handle>.json
     names this handle and cid, the log entry holds the note's BLAKE3 at that
     path under the pinned key, and the entry's inclusion proof reaches a tree
     head the pinned key signed. Two lists signed for one handle would both
     be in the log.

PreimageV1(domain) is blake3("emem.preimage.v1\\0" || u32le(len(domain)) ||
domain || segments), each segment tag || u32le(len) || bytes.

A transcript shows what this node served in an episode, in order, and that
each reading was inside the bound. It does not show a reading is correct, or
that the agent saw nothing outside the episode. Tamper-evident, not
tamper-proof.

Every argument is a file path. Nothing here touches the network, and the
only import outside the standard library is emem_crypto.py beside this
script. Exit 0 when all five checks passed, 1 when one failed, 2 on bad
input, 3 when checks 1 to 3 passed and the readings' bytes or the log were
not given.
"""
from __future__ import annotations

import base64
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    from emem_crypto import blake3, ed25519_verify, self_test as crypto_self_test
except ImportError:
    sys.stderr.write("emem_crypto.py not found: keep it beside this script\n")
    sys.exit(2)

SCHEMA = "emem.rlvr.transcript.v1"
DOMAIN = b"emem.rlvr.transcript.v1"
TOKEN_PREFIX = "emem:episode:"
LOG_SCHEMA = "emem.rlvr.episode_log.v1"
STH_DOMAIN = b"emem.translog.sth.v1"

# emem.dev's responder key, as /.well-known/emem.json published it on
# 12 November 2026 (responder.pubkey_b32).
EMEM_DEV_PUBKEY = "777er3yihgifqmv5hmc2wwmyszgddzderzhsx6rex4yoakwomvka"

# The stated latencies, as emem_rlvr::episode::LATENCIES states them. A
# reader absent here is refused.
LATENCIES = {
    "open_meteo_era5_archive@1": {"slot_s": 3600, "latency_s": 518400},
    "sentinel1_rtc_vv_db@1": {"slot_s": 86400, "latency_s": 1296000},
    "sentinel2_l2a_indices_ndsi@1": {"slot_s": 86400, "latency_s": 345600},
    "sentinel2_l2a_indices_nbr@1": {"slot_s": 86400, "latency_s": 345600},
    "modis_pc_mod13q1_ndvi@1": {"slot_s": 1382400, "latency_s": 3888000},
    "modis_ornl_subset@1": {"slot_s": 1382400, "latency_s": 3888000},
    "cds_era5_timeseries@1": {"slot_s": 3600, "latency_s": 518400},
}


def b32d(s: str) -> bytes:
    s = s.strip().upper()
    return base64.b32decode(s + "=" * ((8 - len(s) % 8) % 8))


def b32e(b: bytes) -> str:
    return base64.b32encode(b).decode().rstrip("=").lower()


def preimage_v1(domain: bytes, segments) -> bytes:
    h = blake3()
    h.update(b"emem.preimage.v1\x00")
    h.update(struct.pack("<I", len(domain)) + domain)
    for tag, data in segments:
        h.update(bytes([tag]) + struct.pack("<I", len(data)) + data)
    return h.digest()


def digest(body: bytes, pubkey: bytes) -> bytes:
    return preimage_v1(DOMAIN, ((1, blake3(body).digest()), (2, pubkey)))


def node(left: bytes, right: bytes) -> bytes:
    return blake3(b"\x01" + left + right).digest()


def root_from_inclusion(leaf: bytes, m: int, size: int, path: list):
    """RFC 6962 section 2.1.1, as emem_attest::translog::verify_inclusion."""
    if m >= size:
        return None
    fn, sn, acc = m, size - 1, leaf
    it = iter(path)
    while sn > 0:
        sib = next(it, None)
        if sib is None:
            return None
        if fn % 2 == 1 or fn == sn:
            acc = node(sib, acc)
            while fn % 2 == 0 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            acc = node(acc, sib)
        fn >>= 1
        sn >>= 1
    if next(it, None) is not None:
        return None
    return acc


# ------------------------------------------------------------------ CBOR --

def cbor_decode(b: bytes):
    """The subset of RFC 8949 a canonical fact uses, definite lengths only."""
    def head(i):
        ib = b[i]
        major, ai = ib >> 5, ib & 31
        i += 1
        if ai < 24:
            return major, ai, ai, i
        n = {24: 1, 25: 2, 26: 4, 27: 8}.get(ai)
        if n is None:
            raise ValueError("an indefinite length or a reserved code")
        return major, ai, int.from_bytes(b[i:i + n], "big"), i + n

    def item(i):
        major, ai, v, i = head(i)
        if major == 0:
            return v, i
        if major == 1:
            return -1 - v, i
        if major in (2, 3):
            raw = b[i:i + v]
            return (raw if major == 2 else raw.decode("utf-8")), i + v
        if major == 4:
            out = []
            for _ in range(v):
                x, i = item(i)
                out.append(x)
            return out, i
        if major == 5:
            out = {}
            for _ in range(v):
                k, i = item(i)
                x, i = item(i)
                out[k if not isinstance(k, list) else tuple(k)] = x
            return out, i
        if major == 6:
            return item(i)
        if ai == 25:
            return struct.unpack(">e", v.to_bytes(2, "big"))[0], i
        if ai == 26:
            return struct.unpack(">f", v.to_bytes(4, "big"))[0], i
        if ai == 27:
            return struct.unpack(">d", v.to_bytes(8, "big"))[0], i
        return {20: False, 21: True, 22: None, 23: None}.get(v), i

    v, end = item(0)
    if end != len(b):
        raise ValueError("bytes after the item")
    return v


# ---------------------------------------------------------------- checks --

def check_body(t: dict) -> list[str]:
    """emem_rlvr::episode::check, line for line."""
    why = []
    if t.get("schema") != SCHEMA:
        why.append(f"schema {t.get('schema')!r}, not {SCHEMA}")
    ep = t.get("episode", "")
    if len(ep) != 52 or any(c not in "abcdefghijklmnopqrstuvwxyz234567" for c in ep):
        why.append("an episode handle is 52 base32 characters")
    mode, as_of, lock = t.get("mode"), t.get("as_of"), t["lock"]
    if mode == "replay" and as_of is None:
        why.append("a replay episode names its as_of")
    elif mode == "replay" and as_of >= lock:
        why.append(f"as_of {as_of} is not before the lock {lock}")
    elif mode == "live" and as_of is not None:
        why.append("a live episode has no as_of")
    elif mode not in ("live", "replay"):
        why.append(f"mode {mode!r}")
    if t["closed_at"] < t["opened_at"] or t["expires_at"] < t["opened_at"]:
        why.append("closed or expiring before it opened")
    applied = {}
    for s in t["latencies"]:
        stated = LATENCIES.get(s["reader"])
        if stated is None:
            why.append(f"{s['reader']} has no stated latency here")
        elif s["slot_s"] != stated["slot_s"] or s["latency_s"] < stated["latency_s"]:
            why.append(f"{s['reader']} applied slot {s['slot_s']} s and latency {s['latency_s']} s; "
                       f"the stated ones are {stated['slot_s']} s and {stated['latency_s']} s")
        applied[s["reader"]] = s
    last_at = t["opened_at"]
    for i, c in enumerate(t["calls"]):
        at = f"call {i} ({c['tool']})"
        if c["seq"] != i:
            why.append(f"{at}: seq {c['seq']} out of order")
        if c["at"] < last_at or c["at"] > t["closed_at"]:
            why.append(f"{at}: made at {c['at']}, outside the episode or before the call before it")
        last_at = c["at"]
        if c["at"] >= t["expires_at"]:
            why.append(f"{at}: made at or after the expiry {t['expires_at']}")
        if mode == "live" and c["at"] >= lock:
            why.append(f"{at}: made at or after the lock {lock}")
        want = as_of if mode == "replay" else min(c["at"], lock)
        if want != c["bound"]:
            why.append(f"{at}: bound {c['bound']}, the mode gives {want}")
        for s in c["served"]:
            l = applied.get(s["reader"])
            if l is None:
                why.append(f"{at}: served {s['cid']} read with {s['reader']}, a reader the transcript states no latency for")
                continue
            if s["available"] != s["valid"] + l["latency_s"]:
                why.append(f"{at}: {s['cid']} is available at {s['available']}, not its valid time plus {l['latency_s']} s")
            if s["valid"] > c["bound"] or s["available"] > c["bound"]:
                why.append(f"{at}: {s['cid']} (valid {s['valid']}, available {s['available']}) is after the bound {c['bound']}")
        for w in c["withheld"]:
            if w["last"] < w["first"] or w["count"] == 0:
                why.append(f"{at}: an empty or reversed withheld run")
            l = applied.get(w["reader"])
            code = w["code"]
            if code == "episode_after_bound":
                holds = w["first"] > c["bound"]
            elif code == "episode_not_yet_published":
                holds = w["first"] <= c["bound"] and l is not None and w["first"] + l["latency_s"] > c["bound"]
            elif code == "episode_no_stated_latency":
                # a latency stated after the close does not undo the refusal
                holds = l is None
            else:
                holds = False
            if not holds:
                why.append(f"{at}: a withheld run {code} of {w['band']} from {w['first']} does not fit its code under the bound {c['bound']}")
    return why


def check_fact(s: dict, raw: bytes) -> str | None:
    """emem_rlvr::episode::check_fact: None when the bytes are the reading."""
    if b32e(blake3(raw).digest()) != s["cid"]:
        return f"the bytes given for {s['cid']} do not hash to it"
    try:
        f = cbor_decode(raw)
    except (ValueError, IndexError, struct.error) as e:
        return f"{s['cid']}: {e}"
    if f.get("kind") != "primary":
        return f"{s['cid']} is a {f.get('kind')!r} fact, not a reading"
    if f.get("cell") != s["cell"] or f.get("band") != s["band"]:
        return f"{s['cid']} is {f.get('band')} at {f.get('cell')}, not {s['band']} at {s['cell']}"
    reader = (f.get("derivation") or {}).get("fn_key")
    if reader != s["reader"]:
        return f"{s['cid']} was read with {reader}, not {s['reader']}"
    stated = LATENCIES.get(reader)
    if stated is None:
        return f"{reader} has no stated latency"
    if not isinstance(f.get("tslot"), int) or f["tslot"] * stated["slot_s"] != s["valid"]:
        return f"{s['cid']} is valid at {f.get('tslot', 0) * stated['slot_s']}, not {s['valid']}"
    return None


def check_log(log: dict, t: dict, cid: str, pinned: str) -> str | None:
    """The note logs this transcript under the pinned key, inside a signed head."""
    try:
        note_bytes = log["note"].encode("utf-8")
        note = json.loads(note_bytes)
        want = {"v": LOG_SCHEMA, "handle": t["episode"], "transcript_cid": cid, "deck": t["deck"],
                "mode": t["mode"], "as_of": t["as_of"], "closed_at": t["closed_at"]}
        if note != want:
            return "the logged note does not name this transcript"
        entry_cbor = bytes.fromhex(log["entry_cbor_hex"])
        entry = cbor_decode(entry_cbor)
        pk = pinned.strip().lower()
        path = f"/memories/by_attester/{pk[:8]}/rlvr/episodes/{t['episode']}.json"
        if entry.get("content_blake3") != blake3(note_bytes).digest():
            return "the log entry does not hold the note's BLAKE3"
        if entry.get("path") != path or entry.get("attester_pubkey_b32") != pk:
            return f"the log entry is not at {path} under the pinned key"
        inc = log["inclusion"]
        entry_hash = blake3(entry_cbor).digest()
        if b32e(entry_hash) != inc["entry_hash_b32"]:
            return "the inclusion proof is for another entry"
        sth = inc["sth"]
        size, m = int(sth["tree_size"]), int(inc["leaf_index"])
        if int(inc["tree_size"]) != size:
            return "the inclusion proof is not under the signed head"
        root = root_from_inclusion(blake3(b"\x00" + entry_hash).digest(), m, size,
                                   [b32d(h) for h in inc["audit_path_b32"]])
        if root is None or root != b32d(sth["root_b32"]):
            return "the inclusion proof does not reach the signed head's root"
        if sth.get("responder_pubkey_b32", "").lower() != pk:
            return "the tree head names another key"
        head = preimage_v1(STH_DOMAIN, ((1, struct.pack(">Q", size)), (2, b32d(sth["root_b32"])),
                                        (3, sth["signed_at"].encode()), (4, b32d(pk))))
        if not ed25519_verify(b32d(pk), b32d(sth["signature_b32"]), head):
            return "the tree head's signature does not hold under the pinned key"
    except (KeyError, TypeError, ValueError, IndexError, struct.error) as e:
        return f"the log record does not read: {e!r}"
    return None


def envelope_of(doc: dict) -> dict:
    for k in ("envelope", "transcript"):
        if isinstance(doc.get(k), dict):
            return doc[k]
    return doc


def verify(doc: dict, pinned: str, facts: dict | None, quiet: bool = False) -> int:
    say = (lambda *_: None) if quiet else print
    env = envelope_of(doc)
    if not isinstance(env.get("body"), str):
        if doc.get("status") == "open":
            say("transcript   NONE     the episode is open: close it to have its list signed")
        else:
            say("transcript   NONE     no envelope with a body in this file")
        return 2
    body = env["body"].encode("utf-8")
    cid = b32e(blake3(body).digest())
    try:
        t = json.loads(body)
    except ValueError as e:
        say(f"body         INVALID  not JSON: {e}")
        return 1
    token = f"{TOKEN_PREFIX}{t.get('episode')}:{cid}"
    if env.get("cid") != cid or env.get("token") != token:
        say(f"cid          INVALID  blake3(body) is {cid}; the envelope says cid {env.get('cid')} and token {env.get('token')}")
        return 1
    say(f"cid          VALID    {token}")
    if t.get("responder", "").lower() != pinned.strip().lower():
        say(f"signature    INVALID  the body names responder {t.get('responder')}, not the pinned key {pinned}"
            " (for another node, pass --pubkey <responder.pubkey_b32 from its /.well-known/emem.json>)")
        return 1
    pk = b32d(pinned)
    if not ed25519_verify(pk, b32d(env.get("sig_b32", "")), digest(body, pk)):
        say("signature    INVALID  the signature does not hold under the pinned key")
        return 1
    say(f"signature    VALID    signer={pinned}")
    why = check_body(t)
    if why:
        for w in why:
            say(f"bound        INVALID  {w}")
        return 1
    served = [s for c in t["calls"] for s in c["served"]]
    withheld = sum(w["count"] for c in t["calls"] for w in c["withheld"])
    bound = f"as_of={t['as_of']}" if t["mode"] == "replay" else f"lock={t['lock']}"
    say(f"bound        VALID    {t['mode']} {bound} calls={len(t['calls'])} served={len(served)} withheld={withheld}")
    partial = False
    log = doc.get("log")
    if isinstance(log, dict) and log:
        err = check_log(log, t, cid, pinned)
        if err:
            say(f"log          INVALID  {err}")
            return 1
        say(f"log          VALID    note {log['path']} in leaf {log['inclusion']['leaf_index']} "
            f"of a head of {log['inclusion']['sth']['tree_size']} signed {log['inclusion']['sth']['signed_at']}")
    else:
        say("log          NOT CHECKED  no logged note in this file (GET /v1/rlvr/episodes/<id> once closed)")
        partial = True
    if facts is None:
        say("facts        NOT CHECKED  no reading's bytes given (GET /v1/rlvr/episodes/<id>?facts=1, or --facts DIR)")
        return 3
    bad = []
    for s in served:
        raw = facts.get(s["cid"])
        if raw is None:
            bad.append(f"no bytes given for {s['cid']}")
            continue
        err = check_fact(s, raw)
        if err:
            bad.append(err)
    if bad:
        for b in bad:
            say(f"facts        INVALID  {b}")
        return 1
    say(f"facts        VALID    {len(served)} readings are the bytes their cids name, each valid at its stated time")
    return 3 if partial else 0


def facts_from(doc: dict, folder: str | None) -> dict | None:
    if folder:
        out = {}
        for p in Path(folder).glob("*.cbor"):
            out[p.stem] = p.read_bytes()
        return out
    if isinstance(doc.get("facts"), dict):
        return {k: bytes.fromhex(v) for k, v in doc["facts"].items()}
    return None


def self_test() -> bool:
    if not crypto_self_test():
        print("self-test    FAIL     emem_crypto.py does not reproduce its vectors")
        return False
    path = HERE / "vectors" / "transcript-v1.json"
    doc = json.loads(path.read_text())
    pinned, facts = doc["pubkey_b32"], facts_from(doc, None)
    ok = verify(doc, pinned, facts, quiet=True) == 0
    print(f"self-test    {'ok  ' if ok else 'FAIL'}     {path.name} verifies")
    body = json.loads(doc["envelope"]["body"])
    served = body["calls"][1]["served"][0]

    def moved_body() -> int:
        d = json.loads(json.dumps(doc))
        b = json.loads(d["envelope"]["body"])
        b["calls"][1]["served"][0]["valid"] += 3600
        d["envelope"]["body"] = json.dumps(b, separators=(",", ":"))
        return verify(d, pinned, facts, quiet=True)

    def swapped_bytes() -> int:
        other = body["calls"][1]["served"][1]["cid"]
        return verify(doc, pinned, dict(facts, **{served["cid"]: facts[other]}), quiet=True)

    def other_handle() -> int:
        d = json.loads(json.dumps(doc))
        n = json.loads(d["log"]["note"])
        n["handle"] = "a" * 52
        d["log"]["note"] = json.dumps(n, separators=(",", ":"))
        return verify(d, pinned, facts, quiet=True)

    cases = [
        ("a moved valid time", moved_body),
        ("a logged note for another handle", other_handle),
        ("another key pinned", lambda: verify(doc, b32e(bytes(32)), facts, quiet=True)),
        ("a reading's bytes swapped", swapped_bytes),
    ]
    for name, run in cases:
        got = run()
        print(f"self-test    {'ok  ' if got == 1 else 'FAIL'}     {name} fails")
        ok = ok and got == 1
    # A reading after the bound, in a body the check alone must refuse.
    late = json.loads(json.dumps(body))
    late["calls"][1]["served"][0]["valid"] = late["as_of"] + 3600
    late["calls"][1]["served"][0]["available"] = late["as_of"] + 3600 + 518400
    refused = any("after the bound" in w for w in check_body(late))
    print(f"self-test    {'ok  ' if refused else 'FAIL'}     a reading after the bound fails the bound check")
    return ok and refused


def main() -> int:
    argv = sys.argv[1:]
    if argv == ["--self-test"]:
        return 0 if self_test() else 1
    pinned, folder = EMEM_DEV_PUBKEY, None
    for flag in ("--pubkey", "--facts"):
        if flag in argv:
            i = argv.index(flag)
            if i + 1 >= len(argv):
                sys.stderr.write(f"{flag} needs a value\n")
                return 2
            if flag == "--pubkey":
                pinned = argv[i + 1]
            else:
                folder = argv[i + 1]
            argv = argv[:i] + argv[i + 2:]
    if len(argv) != 1:
        sys.stderr.write(__doc__)
        return 2
    try:
        doc = json.loads(sys.stdin.read() if argv[0] == "-" else Path(argv[0]).read_text())
    except (OSError, ValueError) as e:
        sys.stderr.write(f"{e}\n")
        return 2
    if isinstance(doc, dict) and doc.get("schema") == "emem.error.v1":
        sys.stderr.write(f"{argv[0]} is an error, not a transcript: {doc.get('code')}: {doc.get('message')}\n")
        return 2
    return verify(doc, pinned, facts_from(doc, folder))


if __name__ == "__main__":
    sys.exit(main())
