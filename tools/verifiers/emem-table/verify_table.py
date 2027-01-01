#!/usr/bin/env python3
"""Recompute emem's table readings from a Parquet footer, without emem.

POST /v1/table_read signs what a pinned Parquet file's footer states
(parquet_footer_stats@1). Each fact names the footer's offset, length and
BLAKE3. This script reads the same footer bytes with its own Thrift decoder,
checks their BLAKE3, computes every reading again, and compares them with the
values emem returned. It shares no code with the responder.

    # the footer is the last `footer.length` bytes of the file
    curl -sf -r "$OFFSET-" -o footer.bin "$URL"
    python3 verify_table.py answer.json footer.bin

`answer.json` is the body /v1/table_read returned. Prints one line per
reading, then ALL MATCH (exit 0) or the mismatches (exit 1). A reading the
footer does not support is expected to be absent from the answer, and is
checked to be absent.

    python3 verify_table.py --self-test     # check the bundled BLAKE3

Nothing here touches the network.
"""
import base64
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from emem_crypto import blake3, self_test
except ImportError:
    sys.stderr.write("emem_crypto.py not found: keep it beside this script\n")
    sys.exit(2)


class Thrift:
    """The Thrift compact protocol, as much as FileMetaData uses."""

    def __init__(self, b):
        self.b, self.i = b, 0

    def byte(self):
        v = self.b[self.i]
        self.i += 1
        return v

    def varint(self):
        out = shift = 0
        while True:
            c = self.byte()
            out |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80:
                return out

    def zigzag(self):
        n = self.varint()
        return (n >> 1) ^ -(n & 1)

    def binary(self):
        n = self.varint()
        v = self.b[self.i:self.i + n]
        self.i += n
        return v

    def value(self, t):
        if t in (1, 2):
            return t == 1
        if t == 3:
            return struct.unpack("b", bytes([self.byte()]))[0]
        if t in (4, 5, 6):
            return self.zigzag()
        if t == 7:
            v = struct.unpack("<d", self.b[self.i:self.i + 8])[0]
            self.i += 8
            return v
        if t == 8:
            return self.binary()
        if t in (9, 10):
            h = self.byte()
            n, et = h >> 4, h & 0x0F
            if n == 15:
                n = self.varint()
            if et in (1, 2):
                return [self.byte() == 1 for _ in range(n)]
            return [self.value(et) for _ in range(n)]
        if t == 11:
            n = self.varint()
            if n == 0:
                return {}
            kv = self.byte()
            return {self.value(kv >> 4): self.value(kv & 0x0F) for _ in range(n)}
        if t == 12:
            return self.struct()
        raise ValueError(f"thrift type {t}")

    def struct(self):
        out, last = {}, 0
        while True:
            h = self.byte()
            if h == 0:
                return out
            t, d = h & 0x0F, h >> 4
            fid = last + d if d else self.zigzag()
            out[fid] = self.value(t)
            last = fid


INT32, INT64, BOOLEAN, FLOAT, DOUBLE, BYTE_ARRAY = 1, 2, 0, 4, 5, 6
UINT = {11, 12, 13, 14}
STRINGY = {0, 4, 19}  # UTF8, ENUM, JSON


def kind(el):
    """`int`, `uint`, `float`, `bool`, `text` or None, as the reader decodes min/max."""
    ptype, conv, logical = el.get(1), el.get(6), el.get(10) or {}
    if 5 in logical or 15 in logical or conv == 5:  # DECIMAL, FLOAT16
        return None
    if ptype == BOOLEAN:
        return "bool"
    if ptype in (INT32, INT64):
        if 10 in logical:
            return "int" if logical[10].get(2, True) else "uint"
        return "uint" if conv in UINT else "int"
    if ptype in (FLOAT, DOUBLE):
        return "float"
    if ptype == BYTE_ARRAY and (1 in logical or 4 in logical or 12 in logical or conv in STRINGY):
        return "text"
    return None


def decode(raw, ptype, k):
    if k == "bool":
        return raw[0] != 0
    if k in ("int", "uint"):
        fmt = {(INT32, "int"): "<i", (INT32, "uint"): "<I", (INT64, "int"): "<q", (INT64, "uint"): "<Q"}
        return struct.unpack(fmt[(ptype, k)], raw)[0]
    if k == "float":
        v = struct.unpack("<f" if ptype == FLOAT else "<d", raw)[0]
        return v if v == v and abs(v) != float("inf") else None
    return raw.decode("utf-8")


def leaves(schema):
    """(path, element, repeated) for each leaf, depth first."""
    out, i = [], 1

    def walk(prefix, repeated):
        nonlocal i
        el = schema[i]
        i += 1
        path = prefix + [el[4].decode()]
        rep = repeated or el.get(3) == 2
        n = el.get(5, 0)
        if n:
            for _ in range(n):
                walk(path, rep)
        else:
            out.append((".".join(path), el, rep))

    for _ in range(schema[0].get(5, 0)):
        walk([], False)
    return out


def readings(meta, size):
    rows = sum(rg[3] for rg in meta[4])
    out = {("table", "table.rows"): rows, ("table", "table.row_groups"): len(meta[4]),
           ("table", "table.bytes"): size}
    for idx, (path, el, rep) in enumerate(leaves(meta[2])):
        k, nulls, lo, hi, bounds = kind(el), 0, None, None, kind(el) is not None
        for rg in meta[4]:
            cmd = rg[1][idx][3]
            st = cmd.get(12)
            n = st.get(3) if st else None
            nulls = None if (nulls is None or n is None) else nulls + n
            if not bounds:
                continue
            if st is None:
                bounds = False
                continue
            new, old = 5 in st or 6 in st, 1 in st or 2 in st
            if not new:
                # legacy min/max only, or no bounds: fine only for a row group of nulls
                bounds = not old and n == cmd[5]
                continue
            if k == "text" and not (st.get(7) is True and st.get(8) is True):
                bounds = False
                continue
            if 5 not in st or 6 not in st:
                bounds = False
                continue
            a, b = decode(st[6], el[1], k), decode(st[5], el[1], k)
            if a is None or b is None:
                bounds = False
                continue
            lo = a if lo is None or a < lo else lo
            hi = b if hi is None or b > hi else hi
        if nulls is not None:
            out[(path, "table.column.nulls")] = nulls
            if not rep and rows:
                out[(path, "table.column.null_rate")] = nulls / rows
        if bounds and lo is not None:
            out[(path, "table.column.min")] = lo
            out[(path, "table.column.max")] = hi
    return out


def main():
    args = sys.argv[1:]
    if args == ["--self-test"]:
        return 0 if self_test() else 1
    if len(args) != 2:
        sys.stderr.write(__doc__)
        return 2
    answer = json.loads(Path(args[0]).read_text())
    footer = Path(args[1]).read_bytes()
    want_b3 = answer["footer"]["blake3_b32"]
    got_b3 = base64.b32encode(blake3(footer).digest()).decode().lower().rstrip("=")
    bad = []
    print(f"footer blake3 {got_b3} {'matches' if got_b3 == want_b3 else 'DIFFERS from ' + want_b3}")
    if got_b3 != want_b3:
        bad.append("footer")
    if footer[-4:] != b"PAR1":
        print("the footer does not end in PAR1")
        return 1
    n = struct.unpack("<I", footer[-8:-4])[0]
    meta = Thrift(footer[-8 - n:-8]).struct()
    mine = readings(meta, answer["table"]["bytes"])
    theirs = {("table", f["band"]): f["value"] for f in answer["table"]["facts"]}
    for c in answer["columns"]:
        for f in c["facts"]:
            theirs[(c["path"], f["band"])] = f["value"]
    for key in sorted(set(mine) | set(theirs)):
        a, b = mine.get(key), theirs.get(key)
        same = a == b or (isinstance(a, float) and isinstance(b, (int, float)) and abs(a - b) <= 1e-12 * max(1.0, abs(a)))
        print(f"{'ok ' if same else 'BAD'} {key[0]} {key[1]}: recomputed {a!r}, emem {b!r}")
        if not same:
            bad.append(key)
    print("ALL MATCH" if not bad else f"{len(bad)} MISMATCH")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
