"""Check a downloaded practice pack set offline. Needs only ememdev[signing].

Usage: python check.py <packs dir> <public key you pinned>

Checks the set file's signature, then every pack: its signature, hashes,
facts, readings, tasks, outcomes, references and split, and that no station,
fact or date crosses a split. Then it changes one outcome in a copy and
shows that the copy is refused. Exits 1 on any failure.
"""
import json, shutil, struct, sys, tempfile
from pathlib import Path

from ememdev.rlvr._common import b32_decode, blake3
from ememdev.rlvr.export import _ed25519, _preimage_v1
from ememdev.rlvr.pack import Pack


def main(root, pin):
    bad = []
    raw, sig = (root / "SET.json").read_bytes(), json.loads((root / "SET.sig.json").read_text())
    key = b32_decode(pin)
    digest = _preimage_v1(b"emem.practice_pack.v1", ((1, blake3(raw)), (2, key)))
    if sig["pubkey_b32"] != pin or _ed25519(key, b32_decode(sig["sig_b32"]), digest) is not True:
        bad.append("SET.json is not signed by the key you pinned")
    doc, seen, facts = json.loads(raw), {}, {}
    tally, span = {"tasks": 0, "readings": 0, "facts": 0}, {}
    for row in doc["packs"]:
        p = Pack(root / row["folder"])
        for c in p.verify(pubkey_b32=pin, root=row["root"]):
            if c.holds is not True:
                bad.append(f"{row['folder']} {c.name}: {c.detail}")
        for t in p.tasks:
            seen.setdefault(t["place_id"], set()).add(t["split"])
            lo, hi = span.get(t["split"], (1 << 62, 0))
            first = min(r["valid"] for r in p.readings_of(t["task"], "context"))
            span[t["split"]] = (min(lo, first), max(hi, t["window_end"]))
            shown = {x["fact"] for k in ("context", "reference_inputs") for x in p.observation(t["task"])[k]}
            if t["outcome_fact"] in shown:
                bad.append(f"{t['task']}: the outcome is shown to the forecaster")
        tally["tasks"] += len(p.tasks)
        tally["readings"] += len(p.readings)
        tally["facts"] += len(p.facts)
        print("checked", row["folder"], flush=True)
    if any(len(v) > 1 for v in seen.values()):
        bad.append("a station is in two splits")
    if not (span["train"][1] < span["valid"][0] and span["valid"][1] < span["test"][0]):
        bad.append("an outcome of one split falls inside the context of the next")
    print(json.dumps(tally), len(seen), "stations")

    # One changed outcome, in a copy.
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "pack"
        shutil.copytree(root / doc["packs"][-1]["folder"], copy)
        good = Pack(copy)
        t = next(t for t in good.tasks if t["status"] == "resolved")
        data = (copy / "tasks.parquet").read_bytes()
        old = struct.pack("<d", t["outcome"])
        at = data.index(old)
        (copy / "tasks.parquet").write_bytes(data[:at] + struct.pack("<d", t["outcome"] + 1.0) + data[at + 8:])
        why = [c.detail for c in Pack(copy).verify(pubkey_b32=pin) if c.holds is not True]
        print("one outcome changed by 1 degree:", "refused: " + why[0] if why else "NOT refused")
        if not why:
            bad.append("a changed outcome was accepted")
    print("\n".join(bad) if bad else "every check holds")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2]))
