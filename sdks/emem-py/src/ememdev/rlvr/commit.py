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
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from . import _json, _serde
from ._common import RustError, blake3, rust_debug_str, text, u32, variant
from .score import Forecast

__all__ = ["KIND", "VERSION", "Track", "Commit", "CommitError", "path"]

KIND = "emem.rlvr.commit"
"""The `kind` every commit carries."""
VERSION = 1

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
            "the bytes are not the commit's canonical form, so their hash would not be the logged note's"
        )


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
    def parse(cls, data: bytes) -> "Commit":
        """Read and check note content as a commit. Raises a CommitError.

        The bytes must be exactly the commit's canonical form (`to_bytes`):
        JSON with extra fields, other spacing or another spelling of a number
        (1e2 for 100.0) is refused, so `content_hash` is always the hash of
        the bytes that were logged."""
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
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
        if c.to_bytes() != raw:
            raise CommitError.NotCanonical()
        return c

    def content_hash(self) -> bytes:
        """The content hash the log finds the note by."""
        return blake3(self.to_bytes())


def path(pk8: str, deck: str, task: str) -> str:
    """The note path of a key's commit to a task: one path per key and task."""
    return f"/memories/by_attester/{pk8}/rlvr/{deck or 'single'}/{task}.json"
