"""The verifiers of emem's RFC 6962 transparency log.

A port of `leaf_hash`, `verify_inclusion` and `verify_consistency` in
`crates/emem-attest/src/translog.rs`: BLAKE3 throughout, a leaf is
blake3(0x00 || entry), a node is blake3(0x01 || left || right), and a lone
node is promoted unchanged to its parent (never paired with itself).
"""

from __future__ import annotations

from typing import Sequence

from ._common import blake3

LEAF_PREFIX = b"\x00"
NODE_PREFIX = b"\x01"


def leaf_hash(entry: bytes) -> bytes:
    """Leaf hash of one log entry: blake3(0x00 || entry)."""
    return blake3(LEAF_PREFIX, entry)


def node_hash(left: bytes, right: bytes) -> bytes:
    """Internal node hash: blake3(0x01 || left || right)."""
    return blake3(NODE_PREFIX, left, right)


def verify_inclusion(leaf: bytes, m: int, tree_size: int, path: Sequence[bytes], root: bytes) -> bool:
    """RFC 6962 inclusion check of `leaf` (a `leaf_hash`, not the raw entry)
    at index `m` in a tree of `tree_size`."""
    if m >= tree_size:
        return False
    fn = m
    sn = tree_size - 1
    acc = bytes(leaf)
    it = iter(path)
    while sn > 0:
        sibling = next(it, None)
        if sibling is None:
            return False
        if fn % 2 != 0 or fn == sn:
            acc = node_hash(sibling, acc)
            while fn % 2 == 0 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            acc = node_hash(acc, sibling)
        fn >>= 1
        sn >>= 1
    return next(it, None) is None and acc == bytes(root)


def verify_consistency(
    first_size: int,
    first_root: bytes,
    second_size: int,
    second_root: bytes,
    proof: Sequence[bytes],
) -> bool:
    """RFC 6962 consistency check: a log with `first_root` at `first_size`
    grew append-only into `second_root` at `second_size`."""
    if first_size == 0 or first_size > second_size:
        return False
    if first_size == second_size:
        return len(proof) == 0 and bytes(first_root) == bytes(second_root)
    nodes = [bytes(p) for p in proof]
    fn = first_size - 1
    sn = second_size - 1
    if first_size & (first_size - 1) == 0:
        nodes.insert(0, bytes(first_root))
    if not nodes:
        return False
    while fn % 2 != 0:
        fn >>= 1
        sn >>= 1
    fr = sr = nodes[0]
    for c in nodes[1:]:
        if sn == 0:
            return False
        if fn % 2 != 0 or fn == sn:
            fr = node_hash(c, fr)
            sr = node_hash(c, sr)
            while fn % 2 == 0 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            sr = node_hash(sr, c)
        fn >>= 1
        sn >>= 1
    return sn == 0 and fr == bytes(first_root) and sr == bytes(second_root)
