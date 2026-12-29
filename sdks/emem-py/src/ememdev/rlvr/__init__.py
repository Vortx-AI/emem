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
- `claims`: the reward of a reasoning step from the numbers it states;
- `baseline`: the reference forecasts;
- `commit`: the note an agent writes to fix its forecast;
- `deck`: the rule that assigns tasks;
- `anchor`: the anchored message, the RFC 3161 request, a strict reader of
  the authority's response;
- `proof`: that a logged entry existed by the authority's time;
- `tsa`: the authority's signature on the token, checked against a CA file;
- `statement`: what a node signs of a reveal, and of a verdict no reward
  record covers (unrevealed, late, unopened, void).

And the training kit, for multi-agent systems that train, evaluate and do
research against emem (https://emem.dev/docs/train-and-evaluate.html), on
the standard library:

- `env`: a Gymnasium-style environment over replay episodes, and a batch
  runner that keeps within the server's caps;
- `export`: a key's trace and a replay episode's records as dataset rows
  that keep their provenance (JSONL, Parquet), and `verify`, which
  re-checks the rows offline;
- `evals`: a deck's open tasks as an evaluation set, scored by the
  server's result route;
- `desk`: tasks of many turns with few reads (what to look at, when to raise
  an alert, which line to check), paid by a pinned rule, and `desk_rules`:
  a floor, simple rules, a planner and the ceiling to set a policy beside;
- `residual`: a forecast's residual and PIT (rule `emem.rlvr.pit.v1`), the
  error signal a learned simulator is corrected with.

The golden vectors in `tests/vectors/rlvr/golden.json` are written by the
Rust crate, and the tests compare every value exactly.

Content ids, deck picks and the log's hashes need BLAKE3, which installs
with the package. The signature check needs `cryptography`: install the
`signing` extra.

    from ememdev import rlvr
    proof = rlvr.TimeProof.from_json(open("proof.json").read(),
                                     rlvr.parse_response(open("token.tsr", "rb").read()))
    when = rlvr.fixed_in_time(task, proof)                  # the stamped second
    v = rlvr.verify_token(proof.token, "/etc/ssl/certs/ca-certificates.crt")
    assert v.ok, v.why                                      # the authority signed it
"""

from __future__ import annotations

from ._common import b32
from ._http import Http, McpToolError, RlvrHTTPError
from .anchor import AnchorError, Token, parse_response
from .baseline import reference
from .claims import GROUNDED_STEP_REWARD, STEP_REWARD_2, base_rate, check, claim_reward, grounded_reward, open_token, step_reward
from .commit import Commit, CommitError, Track
from .deck import Deck
from .proof import ProofError, TimeProof, existed_by, fixed_in_time
from .score import MALFORMED, Forecast, Scored, reward, skill, skill_counts
from .statement import StatementVerdict, verify_statement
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
    "skill_counts",
    "STEP_REWARD_2",
    "claim_reward",
    "step_reward",
    "GROUNDED_STEP_REWARD",
    "base_rate",
    "check",
    "grounded_reward",
    "open_token",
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
    "StatementVerdict",
    "verify_statement",
    "SignatureVerdict",
    "verify_token",
    "verify_with_openssl",
    "Http",
    "RlvrHTTPError",
    "McpToolError",
]
