"""Read the Parquet files of an emem replay pack with the standard library.

A node writes its packs in one narrow form: flat columns, PLAIN encoding,
no compression, version 1 data pages, no dictionary. This reader reads that
form and refuses any other with the reason, so a pack checks and scores on a
machine without pyarrow. Any Parquet reader (pyarrow, DuckDB, Polars) reads
the same files.

Every size, count and offset is checked against the bytes there are before it
is used: a file of `n` bytes is refused if it claims more than `n` values.
"""

from __future__ import annotations

import struct
from typing import Any, Dict, Iterator, List, Optional, Tuple

MAGIC = b"PAR1"
# Physical types.
BOOLEAN, INT32, INT64, INT96, FLOAT, DOUBLE, BYTE_ARRAY, FIXED = range(8)
# Page types.
DATA_PAGE, INDEX_PAGE, DICTIONARY_PAGE, DATA_PAGE_V2 = range(4)
PLAIN, RLE = 0, 3
UTF8_CONVERTED = 0
# A pack's footer nests six deep.
MAX_DEPTH = 24


class ParquetError(ValueError):
    """The bytes are not the narrow Parquet form a pack is written in."""


# -- Thrift compact protocol -------------------------------------------------


class _Thrift:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.d, self.p = data, pos
        self.depth = 0

    def byte(self) -> int:
        if self.p >= len(self.d):
            raise ParquetError("thrift: ran past the end")
        b = self.d[self.p]
        self.p += 1
        return b

    def varint(self) -> int:
        shift = out = 0
        while True:
            b = self.byte()
            out |= (b & 0x7F) << shift
            if not b & 0x80:
                return out
            shift += 7
            if shift > 70:
                raise ParquetError("thrift: varint too long")

    def zigzag(self) -> int:
        n = self.varint()
        return (n >> 1) ^ -(n & 1)

    def count(self, n: int) -> int:
        """A number of elements, each of which takes at least one byte."""
        if not 0 <= n <= len(self.d) - self.p:
            raise ParquetError("thrift: more elements than bytes")
        return n

    def raw(self, n: int) -> bytes:
        if not 0 <= n <= len(self.d) - self.p:
            raise ParquetError("thrift: ran past the end")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def value(self, t: int) -> Any:
        if self.depth >= MAX_DEPTH:
            raise ParquetError("thrift: nested too deep")
        self.depth += 1
        out = self._value(t)
        self.depth -= 1
        return out

    def _value(self, t: int) -> Any:
        if t == 1:
            return True
        if t == 2:
            return False
        if t == 3:
            b = self.byte()
            return b - 256 if b > 127 else b
        if t in (4, 5, 6):
            return self.zigzag()
        if t == 7:
            return struct.unpack("<d", self.raw(8))[0]
        if t == 8:
            return self.raw(self.varint())
        if t in (9, 10):
            h = self.byte()
            n, et = h >> 4, h & 0x0F
            if n == 15:
                n = self.varint()
            n = self.count(n)
            if et in (1, 2):
                return [self.byte() == 1 for _ in range(n)]
            return [self.value(et) for _ in range(n)]
        if t == 11:
            n = self.varint()
            if n == 0:
                return {}
            h = self.byte()
            n = self.count(n)
            kt, vt = h >> 4, h & 0x0F
            if kt not in range(1, 9):
                raise ParquetError("thrift: a map key that is not a plain value")
            return {self.value(kt): self.value(vt) for _ in range(n)}
        if t == 12:
            return self.struct()
        raise ParquetError(f"thrift: unknown type {t}")

    def struct(self) -> Dict[int, Any]:
        out: Dict[int, Any] = {}
        last = 0
        while True:
            h = self.byte()
            if h == 0:
                return out
            delta, t = h >> 4, h & 0x0F
            fid = last + delta if delta else self.zigzag()
            out[fid] = self.value(t)
            last = fid


# -- levels and values -------------------------------------------------------


def _hybrid(data: bytes, bit_width: int, n: int) -> List[int]:
    """The RLE / bit-packed hybrid encoding, as definition levels use it."""
    out: List[int] = []
    r = _Thrift(data)
    width = (bit_width + 7) // 8
    mask = (1 << bit_width) - 1
    while len(out) < n:
        h = r.varint()
        if h & 1:
            groups = h >> 1
            if groups * 8 >= n - len(out) + 8:
                raise ParquetError("more levels than values")
            for _ in range(groups):
                bits = int.from_bytes(r.raw(bit_width), "little")
                out.extend((bits >> (i * bit_width)) & mask for i in range(8))
        else:
            run = h >> 1
            if run > n - len(out):
                raise ParquetError("more levels than values")
            v = int.from_bytes(r.raw(width), "little") if width else 0
            out.extend([v] * run)
    if any(v > 1 for v in out[:n]):
        raise ParquetError("a definition level above 1 in a flat column")
    return out[:n]


def _plain(data: bytes, ptype: int, n: int, utf8: bool) -> List[Any]:
    if ptype == BOOLEAN:
        if len(data) < (n + 7) // 8:
            raise ParquetError("a page holds fewer values than it says")
        return [bool((data[i >> 3] >> (i & 7)) & 1) for i in range(n)]
    if ptype == INT32:
        return list(struct.unpack_from(f"<{n}i", data))
    if ptype == INT64:
        return list(struct.unpack_from(f"<{n}q", data))
    if ptype == FLOAT:
        return list(struct.unpack_from(f"<{n}f", data))
    if ptype == DOUBLE:
        return list(struct.unpack_from(f"<{n}d", data))
    if ptype == BYTE_ARRAY:
        out: List[Any] = []
        p = 0
        for _ in range(n):
            (ln,) = struct.unpack_from("<I", data, p)
            b = data[p + 4:p + 4 + ln]
            if len(b) != ln:
                raise ParquetError("a byte array runs past its page")
            out.append(b.decode("utf-8") if utf8 else bytes(b))
            p += 4 + ln
        return out
    raise ParquetError(f"physical type {ptype} is not one a pack uses")


# -- the file ----------------------------------------------------------------


class Column:
    def __init__(self, name: str, ptype: int, optional: bool, utf8: bool) -> None:
        self.name, self.ptype, self.optional, self.utf8 = name, ptype, optional, utf8


def _schema(meta: Dict[int, Any]) -> List[Column]:
    elems = meta.get(2) or []
    if not elems:
        raise ParquetError("no schema")
    root, leaves = elems[0], elems[1:]
    if root.get(5) != len(leaves):
        raise ParquetError("a nested schema: a pack's columns are flat")
    cols = []
    for e in leaves:
        if e.get(5):
            raise ParquetError("a nested column: a pack's columns are flat")
        rep = e.get(3, 0)
        if rep == 2:
            raise ParquetError("a repeated column: a pack's columns are flat")
        logical = e.get(10) or {}
        utf8 = e.get(6) == UTF8_CONVERTED or 1 in logical
        cols.append(Column(e[4].decode("utf-8"), e[1], rep == 1, utf8))
    return cols


def _chunk(data: bytes, col: Column, cmeta: Dict[int, Any]) -> List[Any]:
    if cmeta.get(4, 0) != 0:
        raise ParquetError(f"column {col.name} is compressed (codec {cmeta.get(4)}); read it with pyarrow")
    if cmeta.get(11) is not None:
        raise ParquetError(f"column {col.name} has a dictionary page; read it with pyarrow")
    want = cmeta[5]
    pos = cmeta[9]
    if not 0 <= want <= len(data) or not len(MAGIC) <= pos < len(data):
        raise ParquetError(f"column {col.name} is placed outside the file")
    out: List[Any] = []
    while len(out) < want:
        r = _Thrift(data, pos)
        header = r.struct()
        start = r.p
        size = header[3]
        if not 0 <= size <= len(data) - start:
            raise ParquetError(f"column {col.name} has a page of {size} bytes, past the end of the file")
        body = data[start:start + size]
        pos = start + size
        ptype = header[1]
        if ptype == INDEX_PAGE:
            continue
        if ptype != DATA_PAGE:
            raise ParquetError(f"column {col.name} has a page of type {ptype}; a pack writes version 1 data pages")
        dph = header[5]
        n = dph[1]
        if not 0 <= n <= want - len(out):
            raise ParquetError(f"column {col.name} has a page of {n} values where {want - len(out)} are left")
        if dph[2] != PLAIN:
            raise ParquetError(f"column {col.name} uses encoding {dph[2]}; a pack writes PLAIN")
        if col.optional:
            (ln,) = struct.unpack_from("<I", body, 0)
            if ln > len(body) - 4:
                raise ParquetError(f"column {col.name} has levels past the end of their page")
            levels = _hybrid(body[4:4 + ln], 1, n)
            values = _plain(body[4 + ln:], col.ptype, sum(levels), col.utf8)
            it = iter(values)
            out.extend(next(it) if lv else None for lv in levels)
        else:
            out.extend(_plain(body, col.ptype, n, col.utf8))
    return out


def read_table(data: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    """The column names and the rows of a Parquet file a pack holds. Raises
    ParquetError for any other bytes."""
    try:
        return _read_table(data)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, struct.error, UnicodeDecodeError) as e:
        raise ParquetError(f"not the Parquet a pack is written in: {type(e).__name__}: {e}") from e


def _footer(data: bytes) -> Dict[int, Any]:
    if len(data) < 12 or data[:4] != MAGIC or data[-4:] != MAGIC:
        raise ParquetError("not a Parquet file")
    (mlen,) = struct.unpack("<I", data[-8:-4])
    if mlen > len(data) - 12:
        raise ParquetError("the footer is longer than the file")
    return _Thrift(data[-8 - mlen:-8]).struct()


def _read_table(data: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    meta = _footer(data)
    cols = _schema(meta)
    columns: Dict[str, List[Any]] = {c.name: [] for c in cols}
    if len(columns) != len(cols):
        raise ParquetError("two columns of one name")
    left = len(data)
    for rg in meta.get(4) or []:
        chunks = rg[1]
        if len(chunks) != len(cols):
            raise ParquetError("a row group whose columns do not match the schema")
        for col, cc in zip(cols, chunks):
            left -= cc[3][5]
            if cc[3][5] < 0 or left < 0:
                raise ParquetError("more values than bytes")
            columns[col.name].extend(_chunk(data, col, cc[3]))
    n = meta.get(3, 0)
    names = [c.name for c in cols]
    if any(len(columns[k]) != n for k in names):
        raise ParquetError("columns of different lengths")
    rows = [{k: columns[k][i] for k in names} for i in range(n)]
    return names, rows


def iter_rows(path: str) -> Iterator[Dict[str, Any]]:
    with open(path, "rb") as f:
        data = f.read()
    yield from read_table(data)[1]


def created_by(data: bytes) -> Optional[str]:
    v = _footer(data).get(6)
    return v.decode("utf-8") if isinstance(v, bytes) else None
