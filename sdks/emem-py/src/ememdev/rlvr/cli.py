"""`ememdev rlvr verify-proof <proof.json> <token.tsr>`,
`ememdev rlvr export <key> -o rows.jsonl` and `ememdev rlvr check-rows rows.jsonl`.

verify-proof prints the second by which a logged entry existed, by the
authority's clock, or the first broken link of the proof. Exit status: 0
when every link holds and the authority's signature verified; 1 when a link
is broken (including an invalid signature); 3 when every link holds but the
signature was not checked (no --ca-file, or a check this verifier cannot
run).

export writes a key's resolved rows as a dataset (`ememdev.rlvr.export`);
check-rows re-checks such a dataset offline and exits 1 when a check fails.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
from typing import Any, Dict, Optional

EXIT_OK = 0
EXIT_BROKEN = 1
EXIT_UNCHECKED = 3
_MARK = {True: "ok", False: "FAIL", None: "-"}


def add_parser(sub: Any) -> None:
    p = sub.add_parser("rlvr", help="check RLVR time proofs offline; export and check datasets")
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

    e = rsub.add_parser(
        "export",
        help="write a key's resolved RLVR rows as a dataset that keeps their provenance",
        description=(
            "Read KEY's training lines (GET /v1/rlvr/trace/<key>?format=jsonl) and its trace at the "
            "same size, and write one dataset row per resolved commit to OUT as JSON lines "
            "(emem.rlvr.dataset_row.v1). Reads only open routes. The server is $EMEM_BASE_URL "
            "(default https://emem.dev) or --base-url."
        ),
    )
    e.add_argument("key", help="the committing key: its pk8 or its whole base32 key")
    e.add_argument("-o", "--out", required=True, help="the JSONL file to write")
    e.add_argument("--size", type=int, help="only the first SIZE rows (a token's size)")
    e.add_argument(
        "--with-results",
        action="store_true",
        help="also read each row's result route (one request a row) for the reference's inputs",
    )
    e.add_argument("--base-url", help="the server, in place of $EMEM_BASE_URL")

    c = rsub.add_parser(
        "check-rows",
        help="re-check a dataset's rows offline",
        description=(
            "Check each row of a dataset written by `ememdev rlvr export` or "
            "ememdev.rlvr.env.run_replays: the task, the row's bytes, the trace root, the seal, "
            "the signed replay record and the reward, recomputed by the recipe. With --facts-from, "
            "also the outcome and the reference from the cited facts' bytes. Exit 0: no check "
            "failed; 1: a check failed."
        ),
    )
    c.add_argument("rows", help="the JSONL file")
    c.add_argument("--pubkey", help="the responder key to pin for replay records (base32)")
    c.add_argument(
        "--facts-from",
        metavar="URL",
        help="fetch the cited facts' bytes from this server (GET /v1/facts/<cid>, open) first",
    )
    c.add_argument("--json", action="store_true", help="print one JSON object per row")

    k = rsub.add_parser(
        "pack",
        help="build, fetch and check an offline replay pack",
        description=(
            "build: ask a node to build a deck's replay pack for FROM to TO (POST /v1/rlvr/packs, "
            "an account key with the publish scope), calling again while readings are missing, one "
            "call at a time, then fetch its files into PATH. verify: check a pack folder offline "
            "(files, root, signature, facts, readings, tasks, the Croissant checksums). Exit 0: no "
            "check failed; 1: a check failed or the build stopped."
        ),
    )
    k.add_argument("action", choices=["build", "verify"])
    k.add_argument("path", help="build: the folder to write; verify: the pack folder")
    k.add_argument(
        "--deck",
        default="era5-t2m-72h",
        help="the deck to replay (default era5-t2m-72h; era5-t2m-72h-v2 has no packs)",
    )
    k.add_argument("--from", dest="start", help="the first task day, YYYY-MM-DD")
    k.add_argument("--to", dest="end", help="the last task day, YYYY-MM-DD")
    k.add_argument("--fill", type=int, default=0, help="upstream runs each call may read (0 to 24)")
    k.add_argument("--pace", type=float, default=10.0, help="seconds between calls (default 10)")
    k.add_argument("--pubkey", help="verify: the responder key to pin (base32)")
    k.add_argument("--root", help="verify: the pack's root you asked for (base32)")
    k.add_argument("--base-url", help="the server, in place of $EMEM_BASE_URL")


def _utc(t: int) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(args: argparse.Namespace) -> int:
    if args.rlvr_command == "export":
        return _export(args)
    if args.rlvr_command == "check-rows":
        return _check_rows(args)
    if args.rlvr_command == "pack":
        return _pack(args)
    return _verify_proof(args)


def _export(args: argparse.Namespace) -> int:
    from . import export
    from ._http import Http, RlvrHTTPError

    http = Http(base_url=args.base_url) if args.base_url else Http()
    try:
        rows = export.export_trace(args.key, http=http, size=args.size, with_results=args.with_results, path=args.out)
    except (RlvrHTTPError, ValueError) as err:
        print(f"export failed: {err}")
        return EXIT_BROKEN
    token = rows[0]["provenance"]["trace_token"] if rows else None
    print(f"wrote {len(rows)} rows to {args.out}" + (f" (trace {token})" if token else ""))
    return EXIT_OK


def _pack_progress(got: Dict[str, Any]) -> None:
    if got.get("complete"):
        print("complete")
        return
    missing = (got.get("missing") or {}).get("readings")
    print(f"missing {missing} readings, {got.get('upstream_reads')} upstream reads this call")


def _pack(args: argparse.Namespace) -> int:
    from . import pack
    from ._http import Http, RlvrHTTPError

    if args.action == "verify":
        try:
            p = pack.Pack(args.path)
        except (OSError, ValueError) as err:
            print(f"cannot read the pack: {err}")
            return EXIT_BROKEN
        checks = p.verify(pubkey_b32=args.pubkey, root=args.root)
        for c in checks:
            print(f"{_MARK[c.holds]:4} {c.name:10} {c.detail}")
        return EXIT_BROKEN if any(c.holds is False for c in checks) else EXIT_OK
    if not (args.start and args.end):
        print("build needs --from and --to")
        return EXIT_BROKEN
    http = Http(base_url=args.base_url) if args.base_url else Http()
    try:
        m = pack.build(args.deck, args.start, args.end, http=http, fill=args.fill, pace_s=args.pace, log=_pack_progress)
        pack.download(m["pack"], args.path, http=http)
    except (RlvrHTTPError, pack.PackError) as err:
        print(f"build stopped: {err}")
        return EXIT_BROKEN
    print(f"pack {m['pack']} ({m['token']}): {m['counts']['tasks']} tasks, {m['bytes']} bytes, in {args.path}")
    return EXIT_OK


def _check_rows(args: argparse.Namespace) -> int:
    from . import export
    from ._http import Http, RlvrHTTPError

    try:
        rows = export.read_jsonl(args.rows)
    except (OSError, ValueError) as err:
        print(f"cannot read {args.rows}: {err}")
        return EXIT_BROKEN
    facts = None
    if args.facts_from:
        cids = [
            t.rsplit(":", 1)[-1]
            for r in rows
            for t in [r.get("outcome_token")] + list(r.get("reference_inputs") or [])
            if t
        ]
        try:
            facts = export.fetch_facts(cids, http=Http(base_url=args.facts_from))
        except RlvrHTTPError as err:
            print(f"cannot fetch the facts: {err}")
            return EXIT_BROKEN
    verdicts = export.verify(rows, pubkey_b32=args.pubkey, facts=facts)
    bad = 0
    for v in verdicts:
        bad += 0 if v.ok else 1
        if args.json:
            print(json.dumps({"row": v.index, "task": v.task, "ok": v.ok,
                              "checks": [{"name": c.name, "holds": c.holds, "detail": c.detail} for c in v.checks]}))
        else:
            marks = " ".join(f"{c.name}:{_MARK[c.holds]}" for c in v.checks)
            print(f"row {v.index} {v.source} {v.task}: {'ok' if v.ok else 'FAILED'}  {marks}")
            for c in v.failed():
                print(f"    {c.name}: {c.detail}")
    if not args.json:
        print(f"{len(verdicts) - bad} of {len(verdicts)} rows hold")
    return EXIT_BROKEN if bad else EXIT_OK


def _verify_proof(args: argparse.Namespace) -> int:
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
