"""`ememdev rlvr verify-proof <proof.json> <token.tsr>`.

Prints the second by which a logged entry existed, by the authority's
clock, or the first broken link of the proof. Exit status: 0 when every
link holds and the authority's signature verified; 1 when a link is broken
(including an invalid signature); 3 when every link holds but the
signature was not checked (no --ca-file, or a check this verifier cannot
run).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
from typing import Any, Dict, Optional

EXIT_OK = 0
EXIT_BROKEN = 1
EXIT_UNCHECKED = 3


def add_parser(sub: Any) -> None:
    p = sub.add_parser("rlvr", help="check RLVR time proofs offline")
    rsub = p.add_subparsers(dest="rlvr_command", required=True)
    v = rsub.add_parser(
        "verify-proof",
        help="print when a logged entry existed, by an RFC 3161 authority's clock",
        description=(
            "Check that the entry in PROOF (inclusion into a head, and consistency from "
            "the anchored head) is covered by the RFC 3161 response TOKEN, and print the "
            "authority's time. Exit 0: every link holds and the signature verified. "
            "Exit 1: a broken link. Exit 3: the links hold but the signature was not checked."
        ),
    )
    v.add_argument("proof", help="the proof JSON (log_pubkey_b32, entry_hash_b32, inclusion_b32, ...)")
    v.add_argument("token", help="the authority's TimeStampResp (.tsr) over the anchored head")
    v.add_argument(
        "--ca-file",
        help="PEM certificates to trust for the authority's signature, for example "
        "/etc/ssl/certs/ca-certificates.crt; without it the signature is not checked",
    )
    v.add_argument(
        "--openssl",
        action="store_true",
        help="check the signature with `openssl ts -verify` instead of in this process",
    )
    v.add_argument("--task", help="a task JSON: also require the time to be before its lock")
    v.add_argument("--json", action="store_true", help="print one JSON object")


def _utc(t: int) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(args: argparse.Namespace) -> int:
    from .anchor import AnchorError, parse_response
    from .proof import ProofError, TimeProof, existed_by, fixed_in_time
    from .task import Task
    from .tsa import verify_token, verify_with_openssl

    out: Dict[str, Any] = {"proof": args.proof, "token": args.token}

    def finish(code: int, lines: list) -> int:
        if args.json:
            out["exit"] = code
            print(json.dumps(out, indent=2))
        else:
            for line in lines:
                print(line)
        return code

    try:
        with open(args.proof, "rb") as fh:
            proof_json = json.loads(fh.read().decode("utf-8"))
        with open(args.token, "rb") as fh:
            resp = fh.read()
        task: Optional[Task] = None
        if args.task:
            with open(args.task, "rb") as fh:
                task = Task.from_json(fh.read())
    except (OSError, ValueError) as e:
        out["broken_link"] = f"cannot read the inputs: {e}"
        return finish(EXIT_BROKEN, [f"broken link: {out['broken_link']}"])

    try:
        token = parse_response(resp)
    except AnchorError as e:
        out["broken_link"] = f"the token: {e}"
        return finish(EXIT_BROKEN, [f"broken link: {out['broken_link']}"])
    try:
        proof = TimeProof.from_json(proof_json, token)
    except (KeyError, TypeError, ValueError) as e:
        out["broken_link"] = f"the proof JSON: {e}"
        return finish(EXIT_BROKEN, [f"broken link: {out['broken_link']}"])

    try:
        when = fixed_in_time(task, proof) if task is not None else existed_by(proof)
    except ProofError as e:
        out["broken_link"] = str(e)
        return finish(EXIT_BROKEN, [f"broken link: {e}"])

    out["existed_by"] = when
    out["existed_by_utc"] = _utc(when)
    lines = [
        f"existed by {_utc(when)} (unix {when}), by the authority's clock",
        f"  leaf {proof.leaf_index} is in the head of size {proof.head_size}, "
        f"and the anchored head of size {proof.anchor_size} is a prefix of it",
    ]
    if task is not None:
        lines.append(f"  fixed in time: before the task's lock {task.lock} ({_utc(task.lock)})")

    if not args.ca_file:
        out["signature"] = {"state": "not_checked", "why": "no --ca-file was given"}
        lines.append("signature: not checked (pass --ca-file to check the authority's signature)")
        return finish(EXIT_UNCHECKED, lines)
    if args.openssl:
        v = verify_with_openssl(token, proof.anchored_message(), args.ca_file)
    else:
        v = verify_token(token, args.ca_file)
    out["signature"] = {
        "state": v.state,
        "why": v.why,
        "signer": v.signer,
        "chain": list(v.chain),
        "digest": v.digest,
        "algorithm": v.signature,
    }
    if v.ok:
        detail = f"by {v.signer}" if v.signer else f"({v.why})"
        lines.append(f"signature: verified {detail}")
        if v.chain:
            lines.append("  chain: " + " -> ".join(v.chain))
        return finish(EXIT_OK, lines)
    if v.state == "invalid":
        out["broken_link"] = f"the authority's signature: {v.why}"
        return finish(EXIT_BROKEN, [f"broken link: the authority's signature: {v.why}"])
    lines.append(f"signature: not checked ({v.why})")
    return finish(EXIT_UNCHECKED, lines)
