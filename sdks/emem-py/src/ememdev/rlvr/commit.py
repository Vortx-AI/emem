"""A commit: the bytes an agent writes to fix its forecast.

A port of `crates/emem-rlvr/src/commit.rs`. A commit is the content of a
memory note the agent signs with its own key. The log finds a note by the
BLAKE3 of its content, so a verifier goes from these bytes to their leaf.
The bytes are compact JSON exactly as `serde_json::to_vec` writes them
(see `_json` for the float layout).

`Commit.parse` takes only those exact bytes, so `content_hash` of a parsed
commit is the hash of the note that was logged.

One path per key and task: the first logged commit on a path is the one
scored; later writes stay in the log and are shown, never scored.

The note the log holds is `Sealed`, never the commit itself: the task and a
BLAKE3 seal over the commit's canonical bytes and a 32-byte salt. Only the
seal is public before the task's lock. The node publishes the commit and the
salt at the lock, and anyone checks with `Sealed.opens` that they are what
was sealed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any

from . import _json, _serde
from ._common import RustError, b32, blake3, rust_debug_str, text, u32, variant
from .score import Forecast

__all__ = [
    "KIND",
    "VERSION",
    "SEALED_V",
    "SEAL_DOMAIN",
    "CANONICAL_FORM",
    "Track",
    "Commit",
    "CommitError",
    "Sealed",
    "seal",
    "path",
    "canonical_bytes",
    "seal_only",
    "SealOnly",
]

KIND = "emem.rlvr.commit"
"""The `kind` every commit carries."""
VERSION = 1
SEALED_V = "emem.rlvr.sealed.v1"
"""The `v` every sealed note carries."""
SEAL_DOMAIN = b"emem.rlvr.seal.v1\n"
"""The first bytes the seal hashes."""
CANONICAL_FORM = (
    "compact JSON with no spaces, the fields in the order v, kind, task, forecast, track, episode, "
    "and every number as serde_json writes an f64: the shortest decimal digits that read back to "
    "the same f64, in plain notation when the decimal exponent is from -5 to 15, with .0 on a whole "
    "number (272.0, not 272; 0.00001), and otherwise as d.ddde+E or d.ddde-E with no padding "
    "(1e-6, 1.5e+16); -0.0 for negative zero"
)
"""The canonical form of a commit's bytes, in words (Rust: `CANONICAL_FORM`)."""

_B32 = frozenset(b"abcdefghijklmnopqrstuvwxyz234567")


class Track(str, Enum):
    """CLOSED_BOOK: the agent used only the episode's bounded tools. TOOLS:
    the agent declared other tools (search, other models' forecasts)."""

    CLOSED_BOOK = "closed_book"
    TOOLS = "tools"

    @classmethod
    def from_value(cls, v: Any) -> "Track":
        name, p = _serde.variant(v, "Track")
        try:
            t = cls(name)
        except ValueError:
            raise ValueError(f"unknown variant `{name}`, expected `closed_book` or `tools`") from None
        _serde.unit(name, p, "Track")
        return t


class CommitError(RustError, ValueError):
    """Note content that is not a commit. Each case is a subclass named as
    the Rust `CommitError` variant."""

    Shape: type
    Version: type
    TaskCid: type
    NotCanonical: type
    Seal: type


@variant(CommitError)
class _Shape(CommitError):
    def __init__(self, why: str) -> None:
        super().__init__(f"not a commit: {why}")
        self.why = why


@variant(CommitError)
class _Version(CommitError):
    def __init__(self, v: int) -> None:
        super().__init__(f"commit version {v}, this reader knows {VERSION}")
        self.v = v


@variant(CommitError)
class _TaskCid(CommitError):
    def __init__(self) -> None:
        super().__init__("a task cid must be 52 base32 characters")


@variant(CommitError)
class _NotCanonical(CommitError):
    def __init__(self) -> None:
        super().__init__(
            "the bytes are not the commit's canonical form, so their hash would not be the logged note's: "
            "compact JSON in field order, each number as serde_json writes an f64 (272.0, not 272)"
        )


@variant(CommitError)
class _Seal(CommitError):
    def __init__(self) -> None:
        super().__init__("a seal must be 52 base32 characters")


@dataclass(frozen=True)
class Commit:
    v: int
    kind: str
    task: str
    """The task's cid."""
    forecast: Forecast
    track: Track
    episode: str
    """The episode the forecast was made in; empty outside one."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "v", u32(self.v, "v"))
        text(self.kind, "kind")
        text(self.task, "task")
        text(self.episode, "episode")
        if not isinstance(self.forecast, Forecast):
            raise TypeError("forecast must be a Forecast")
        object.__setattr__(self, "track", Track(self.track))

    @classmethod
    def new(cls, task: str, forecast: Forecast, track: Any, episode: str = "") -> "Commit":
        return cls(VERSION, KIND, task, forecast, Track(track), episode)

    def to_value(self) -> Any:
        return {
            "v": self.v,
            "kind": self.kind,
            "task": self.task,
            "forecast": self.forecast.to_value(),
            "track": self.track.value,
            "episode": self.episode,
        }

    def to_bytes(self) -> bytes:
        """The note content: compact JSON, fields in declaration order."""
        return _json.dumps(self.to_value()).encode("utf-8")

    @classmethod
    def _read(cls, raw: bytes) -> "Commit":
        """The commit the JSON reads as, in any spelling, checked but for the
        spelling."""
        try:
            value = _json.loads(raw)
            names = ["v", "kind", "task", "forecast", "track", "episode"]
            v, kind, task, forecast, track, episode = _serde.struct(value, names, "Commit")
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xFFFFFFFF:
                raise ValueError("invalid type or value for v, expected u32")
            for name, s in (("kind", kind), ("task", task), ("episode", episode)):
                if not isinstance(s, str):
                    raise ValueError(f"invalid type for {name}, expected a string")
            c = cls(v, kind, task, Forecast.from_value(forecast), Track.from_value(track), episode)
        except CommitError:
            raise
        except (ValueError, TypeError) as e:
            raise CommitError.Shape(str(e)) from e
        if c.kind != KIND:
            raise CommitError.Shape(f"kind {rust_debug_str(c.kind)}")
        if c.v != VERSION:
            raise CommitError.Version(c.v)
        t = c.task.encode("utf-8")
        if not (len(t) == 52 and all(b in _B32 for b in t)):
            raise CommitError.TaskCid()
        return c

    @classmethod
    def parse(cls, data: bytes) -> "Commit":
        """Read and check note content as a commit. Raises a CommitError.

        The bytes must be exactly the commit's canonical form (`to_bytes`):
        JSON with extra fields, other spacing or another spelling of a number
        (1e2 for 100.0) is refused, so `content_hash` is always the hash of
        the bytes that were logged."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        c = cls._read(raw)
        if c.to_bytes() != raw:
            raise CommitError.NotCanonical()
        return c

    def content_hash(self) -> bytes:
        """The content hash the log finds the note by."""
        return blake3(self.to_bytes())

    @classmethod
    def canonical_of(cls, data: Any) -> bytes:
        """The canonical bytes of a commit sent in any JSON spelling (272 for
        272.0, spaces, fields in another order), checked as `parse` checks it
        but for the spelling. Raises a CommitError. A seal is over the exact
        bytes, so this does not open a seal made over other bytes; it shows
        what should have been sealed (Rust: `Commit::canonical_of`)."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        return cls._read(raw).to_bytes()


def canonical_bytes(c: Any) -> bytes:
    """The bytes to seal for a commit: `Commit.to_bytes()` of a Commit, or
    the canonical form of a commit written as JSON text or bytes by another
    client (see `CANONICAL_FORM`). A client in another language checks its
    own encoder against these bytes, or the `numbers` section of the golden
    vectors, before it seals: a seal over any other spelling never opens."""
    if isinstance(c, Commit):
        return c.to_bytes()
    if isinstance(c, dict):
        c = json.dumps(c)
    return Commit.canonical_of(c)


@dataclass(frozen=True)
class SealOnly:
    """What an agent that seals its own commit sends: `commit_body` (with
    deck and day) to POST /v1/rlvr/commit before the lock, and
    `reveal_body` (with key) to POST /v1/rlvr/reveal from the lock until
    the task's window opens. Keep `salt` secret until the reveal."""

    commit_bytes: bytes
    salt: bytes
    seal: bytes
    note: bytes
    """The sealed note the node writes, which the agent's key signs."""

    @property
    def commit_body(self) -> dict:
        return {"seal": self.seal.hex()}

    @property
    def reveal_body(self) -> dict:
        return {"commit_hex": self.commit_bytes.hex(), "salt_hex": self.salt.hex()}


def seal_only(c: "Commit", salt: Any = None) -> SealOnly:
    """Seal a commit on the agent's side: the canonical bytes, a 32-byte salt
    from `os.urandom` unless one is given, the seal and the note."""
    import os

    salt = _salt(os.urandom(32) if salt is None else salt)
    sl = seal(c, salt)
    return SealOnly(c.to_bytes(), salt, sl, Sealed.from_seal(c.task, sl).to_bytes())


def path(pk8: str, deck: str, task: str) -> str:
    """The note path of a key's commit to a task: one path per key and task."""
    return f"/memories/by_attester/{pk8}/rlvr/{deck or 'single'}/{task}.json"


def _is_cid(v: str) -> bool:
    t = v.encode("utf-8")
    return len(t) == 52 and all(b in _B32 for b in t)


def _salt(salt: bytes) -> bytes:
    salt = bytes(salt)
    if len(salt) != 32:
        raise ValueError("a salt is 32 bytes")
    return salt


def seal(c: Commit, salt: bytes) -> bytes:
    """The 32-byte seal: BLAKE3 of the domain, the commit's canonical bytes
    and the salt, in that order."""
    return blake3(SEAL_DOMAIN, c.to_bytes(), _salt(salt))


@dataclass(frozen=True)
class Sealed:
    """The note the log holds for a commit: the task and the seal, and no
    forecast."""

    v: str
    task: str
    """The task's cid."""
    seal: str
    """Base32 of `seal`."""

    @classmethod
    def new(cls, c: Commit, salt: bytes) -> "Sealed":
        return cls.from_seal(c.task, seal(c, salt))

    @classmethod
    def from_seal(cls, task: str, sl: bytes) -> "Sealed":
        """The note for a seal its agent made: byte for byte the note `new`
        makes from the commit and the salt. An agent that seals itself sends
        `sl.hex()` as `seal` to POST /v1/rlvr/commit, and the node writes
        this note without seeing the commit."""
        sl = bytes(sl)
        if len(sl) != 32:
            raise ValueError("a seal is 32 bytes")
        return cls(SEALED_V, task, b32(sl))

    def to_value(self) -> Any:
        return {"v": self.v, "task": self.task, "seal": self.seal}

    def to_bytes(self) -> bytes:
        """The note content: compact JSON, fields in declaration order."""
        return _json.dumps(self.to_value()).encode("utf-8")

    @classmethod
    def parse(cls, data: bytes) -> "Sealed":
        """Read and check note content as a sealed commit, in its canonical
        form only. A plaintext `Commit` is not a sealed one and is refused."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        try:
            v, task, sl = _serde.struct(_json.loads(raw), ["v", "task", "seal"], "Sealed")
            for name, x in (("v", v), ("task", task), ("seal", sl)):
                if not isinstance(x, str):
                    raise ValueError(f"invalid type for {name}, expected a string")
        except (ValueError, TypeError) as e:
            raise CommitError.Shape(str(e)) from e
        s = cls(v, task, sl)
        if s.v != SEALED_V:
            raise CommitError.Shape(f"v {rust_debug_str(s.v)}")
        if not _is_cid(s.task):
            raise CommitError.TaskCid()
        if not _is_cid(s.seal):
            raise CommitError.Seal()
        if s.to_bytes() != raw:
            raise CommitError.NotCanonical()
        return s

    def content_hash(self) -> bytes:
        """The content hash the log finds the note by."""
        return blake3(self.to_bytes())

    def opens(self, c: Commit, salt: bytes) -> bool:
        """Whether `c` and `salt` are what was sealed: the same task, and every
        byte of the seal equal."""
        want = b32(seal(c, salt)).encode("ascii")
        got = self.seal.encode("utf-8")
        diff = 0
        for x, y in zip(got, want):
            diff |= x ^ y
        return c.task == self.task and len(got) == len(want) and diff == 0

