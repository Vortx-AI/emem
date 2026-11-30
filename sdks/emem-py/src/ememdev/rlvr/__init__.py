"""Check emem's RLVR rewards and time proofs offline.

A Python port of the pure core of the Rust crate `emem-rlvr`
(Reinforcement Learning with Verifiable Rewards). An agent forecasts a
physical quantity at a place for a time to come; the forecast is committed
to emem's transparency log; the log's tree head is time-stamped by outside
authorities (RFC 3161) before the outcome exists; a proper score turns
forecast and outcome into a reward.

This package recomputes the same bytes and numbers as the Rust crate, so a
third party does not need to trust emem.dev for them:

- `task`: the task, its canonical CBOR and its cid;
- `score`: proper scores and the reward;
- `baseline`: the reference forecasts;
- `commit`: the note an agent writes to fix its forecast;
- `deck`: the rule that assigns tasks;
- `anchor`: the anchored message, the RFC 3161 request, a strict reader of
  the authority's response;
- `proof`: that a logged entry existed by the authority's time;
- `tsa`: the authority's signature on the token, checked against a CA file.

The golden vectors in `tests/vectors/rlvr/golden.json` are written by the
Rust crate, and the tests compare every value exactly.

Content ids, deck picks and the log's hashes need BLAKE3, and the signature
check needs `cryptography`: install the `signing` extra.

    from ememdev import rlvr
    proof = rlvr.TimeProof.from_json(open("proof.json").read(),
                                     rlvr.parse_response(open("token.tsr", "rb").read()))
    when = rlvr.fixed_in_time(task, proof)                  # the stamped second
    v = rlvr.verify_token(proof.token, "/etc/ssl/certs/ca-certificates.crt")
    assert v.ok, v.why                                      # the authority signed it
"""

from __future__ import annotations

from ._common import b32
from .anchor import AnchorError, Token, parse_response
from .baseline import reference
from .commit import Commit, CommitError, Track
from .deck import Deck
from .proof import ProofError, TimeProof, existed_by, fixed_in_time
from .score import MALFORMED, Forecast, Scored, reward, skill
from .task import Form, Op, Reading, Reference, Resolution, Task, TaskError
from .tsa import SignatureVerdict, verify_token, verify_with_openssl

__all__ = [
    "b32",
    "Task",
    "Resolution",
    "Form",
    "Op",
    "Reference",
    "Reading",
    "TaskError",
    "Forecast",
    "Scored",
    "MALFORMED",
    "reward",
    "skill",
    "reference",
    "Commit",
    "Track",
    "CommitError",
    "Deck",
    "Token",
    "AnchorError",
    "parse_response",
    "TimeProof",
    "ProofError",
    "existed_by",
    "fixed_in_time",
    "SignatureVerdict",
    "verify_token",
    "verify_with_openssl",
]
