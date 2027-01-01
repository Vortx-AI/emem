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
compare sets two models' rewards on the same pack side by side and ends in
better, worse or cannot tell. evolve learns settings from checked outcomes and
says whether they helped (`ememdev.rlvr.evolve`).
desk plays, replays and scores the desk tasks, beside a floor, simple rules, a
planner and the ceiling.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
from typing import Any, Dict, List, Optional, Tuple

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
            "PROOF is a result saved from the RLVR page or GET /v1/rlvr/result/<task>/<key>, which holds "
            "its task and its token, or a bare time proof with TOKEN beside it. "
            "Check that the entry in PROOF (inclusion into a head, and consistency from "
            "the anchored head) is covered by the RFC 3161 response TOKEN, and print the "
            "authority's time. Exit 0: every link holds and the signature verified. "
            "Exit 1: a broken link. Exit 3: the links hold but the signature was not checked."
        ),
    )
    v.add_argument("proof", help="a saved result (JSON), or a time proof (log_pubkey_b32, entry_hash_b32, ...)")
    v.add_argument(
        "token", nargs="?", help="the authority's TimeStampResp (.tsr) over the anchored head; a saved result holds its own"
    )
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
    e.add_argument("key", nargs="?", help="the committing key: its pk8 or its whole base32 key")
    e.add_argument("--private", metavar="DECK", help="in place of KEY: every settled forecast of your private deck (an account key with the rlvr.private scope)")
    e.add_argument("--org", help="with --private: an organisation's id, or me")
    e.add_argument("--with-proof", action="store_true", help="with --private: also write the proof of time, with the salts that tie the public log entry to your forecast for good")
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
        help="the deck to replay (default era5-t2m-72h; era5-t2m-72h-v2 and the satellite decks have no packs)",
    )
    k.add_argument("--from", dest="start", help="the first task day, YYYY-MM-DD")
    k.add_argument("--to", dest="end", help="the last task day, YYYY-MM-DD")
    k.add_argument("--fill", type=int, default=0, help="upstream runs each call may read (0 to 24)")
    k.add_argument("--pace", type=float, default=10.0, help="seconds between calls (default 10)")
    k.add_argument("--pubkey", help="verify: the responder key to pin (base32)")
    k.add_argument("--root", help="verify: the pack's root you asked for (base32)")
    k.add_argument("--base-url", help="the server, in place of $EMEM_BASE_URL")


    m = rsub.add_parser(
        "compare",
        help="compare two models on the same past tasks: better, worse or cannot tell",
        description=(
            "BEFORE and AFTER are JSON files, {task cid: reward}, of two models on the same tasks. They are "
            "compared task by task, in blocks of 10 days or more, and the second beside rules that need no training. "
            "The last line says better, worse or cannot tell; two equal models are called different "
            "5 to 7 times in 100. Exit 0 whatever the answer; 1: the files cannot be compared."
        ),
    )
    m.add_argument("before", help='the first model\'s rewards: {task cid: reward}, or {"answer_rule": NAME, "rewards": {...}}')
    m.add_argument("after", help="the second model's rewards")
    m.add_argument("--pack", action="append", metavar="FOLDER", help="the pack the tasks are from; repeat it for more (default: every pack folder here)")
    m.add_argument("--json", action="store_true", help="print one JSON object")

    v = rsub.add_parser(
        "evolve",
        help="learn settings from checked outcomes, and find out whether they helped",
        description=(
            "FOLDER holds one loop. run --pack: live through past tasks offline, no account needed. "
            "run --deck: send your agent's raw forecasts for the open tasks of your private deck, and watch a copy moved by the "
            "settings learned so far. Keep using your own forecast until the report says better. fit: once a week, read the settled outcomes and learn. report: better, worse, only more careful "
            "or cannot tell yet. Exit 0 whatever the answer; 1: the step failed."
        ),
    )
    v.add_argument("action", choices=["run", "fit", "report"])
    v.add_argument("folder", help="where the loop is kept")
    v.add_argument("--pack", action="append", metavar="FOLDER", help="run: a pack of past tasks; repeat it for more")
    v.add_argument("--agent", choices=["newest", "moved_usual", "usual"], default="newest",
                   help="run --pack: the simple rule that plays the agent (default newest: tomorrow is as unusual as today)")
    v.add_argument("--forecasts", metavar="JSON", help='run: your agent\'s raw forecasts, {task cid: {"quantiles": [...], "usual": number}}; usual may be left out. {"answer_rule": NAME, "forecasts": {...}} also names the rule that read your model\'s text')
    v.add_argument("--deck", help="run: your private deck, by name or cid")
    v.add_argument("--org", help="an organisation's id, or me")
    v.add_argument("--day", help="run --deck: the day to answer, YYYY-MM-DD (default: the next open one)")
    v.add_argument("--commit", action="store_true", help="run --deck: send the raw forecasts to the deck in private; without it nothing is kept")
    v.add_argument("--log-entry-stays", action="store_true", help="you have read what the public log keeps of your private forecasts for good")
    v.add_argument("--use-learned", action="store_true",
                   help="run --deck: put the learned forecast under `use`; refused unless the report says better. Without it `use` is your own forecast")
    v.add_argument("--rows", metavar="JSONL", help="fit: rows of `ememdev rlvr export --private`, in place of asking the server")
    v.add_argument("--pubkey", help="fit: the node's key to pin (base32)")
    v.add_argument("--save", action="store_true", help="report: keep it as a private note of your account, for the page Your agent")
    v.add_argument("--json", action="store_true", help="report: print one JSON object")
    v.add_argument("--base-url", help="the server, in place of $EMEM_BASE_URL")
    d = rsub.add_parser(
        "desk",
        help="tasks of many turns with few reads: floor, simple rules, planner and ceiling",
        description=(
            "rules: what each named player earns, with 95 % intervals. show: the first message of a task. play: a "
            "named player's replies as a runs file. score: a runs file beside the named players on the same tasks. "
            "replay: one run of it again, turn by turn. verify: the files and the fact of every reading. Everything is "
            "offline. With no FOLDER, the small sample in this package. A runs file has one line per task: "
            '{"task": cid, "replies": [text, ...]}.'
        ),
    )
    d.add_argument("action", choices=["rules", "show", "play", "score", "replay", "verify"])
    d.add_argument("runs", nargs="?", help="score, replay: the runs file to read; play: the one to write")
    d.add_argument("--desk", metavar="FOLDER", help="the desk folder (default: the sample in this package)")
    d.add_argument("--family", default="watch", choices=["watch", "scout", "audit", "look"], help="default watch, the one with measured room; scout is an exercise, with no room shown over the simple rule; audit is for evaluation only; look needs --desk with a folder that holds it")
    d.add_argument("--split", help="train or valid; audit has eval only; default: valid, or eval for audit")
    d.add_argument("--player", default="in turn", help='play: a player that rules lists (default "in turn")')
    d.add_argument("--task", help="show, replay: the task's cid (default: the first)")
    d.add_argument("--again", action="store_true", help="rules: play every task again, not the pays stored in the files")


    a = rsub.add_parser(
        "audit",
        help="look for rewards that can be earned without the answer, offline",
        description=(
            "Run this package's reward rules on invented tasks and on the small desk sample in it, and say what was "
            "found. Nothing is called. No finding means only that these checks found nothing. Exit 1: a case failed."
        ),
    )
    a.add_argument("--json", action="store_true", help="print one JSON object")


def _utc(t: int) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(args: argparse.Namespace) -> int:
    if args.rlvr_command == "export":
        return _export(args)
    if args.rlvr_command == "check-rows":
        return _check_rows(args)
    if args.rlvr_command == "pack":
        return _pack(args)
    if args.rlvr_command == "compare":
        return _compare(args)
    if args.rlvr_command == "evolve":
        return _evolve(args)
    if args.rlvr_command == "desk":
        return _desk(args)
    if args.rlvr_command == "audit":
        return _audit(args)
    return _verify_proof(args)


def _audit(args: argparse.Namespace) -> int:
    from .audit import audit

    got = audit()
    print(json.dumps({"checks": got.checks, "findings": [f._asdict() for f in got.findings]}) if args.json else got.words())
    return EXIT_BROKEN if got.findings else EXIT_OK


def _export(args: argparse.Namespace) -> int:
    from . import export
    from ._http import Http, RlvrHTTPError

    http = Http(base_url=args.base_url) if args.base_url else Http()
    if (args.key is None) == (args.private is None):
        print("name a key, or a private deck with --private DECK")
        return EXIT_BROKEN
    if args.private is not None:
        try:
            rows = export.export_private(args.private, org=args.org, http=http, path=args.out, with_proof=args.with_proof)
        except (RlvrHTTPError, ValueError) as err:
            print(f"export failed: {err}")
            return EXIT_BROKEN
        print(f"wrote {len(rows)} private rows to {args.out}. They hold your forecasts and outcomes in clear")
        return EXIT_OK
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


def _compare(args: argparse.Namespace) -> int:
    from dataclasses import asdict
    from pathlib import Path

    from . import compare as cmp
    from .answers import named
    from .pack import Pack

    folders = args.pack or sorted(str(p.parent) for p in Path(".").glob("*/tasks.parquet"))
    try:
        files: List[Dict[str, Any]] = []
        by: List[Any] = []
        for name in (args.before, args.after):
            try:
                rule, got = named(json.loads(Path(name).read_text(encoding="utf-8")), "rewards")
            except ValueError as err:
                raise ValueError(f"{name}: {err}") from err
            files.append(got)
            by.append(rule)
        if None not in by and by[0] != by[1]:
            raise ValueError(f"the answers were read by {by[0]} and by {by[1]}. The rule alone can move a mean: score both by one")
        if not folders:
            raise ValueError("name the pack the tasks are from: --pack FOLDER")
        c = cmp.compare(files[0], files[1], [Pack(f) for f in folders])
    except (OSError, ValueError, TypeError) as err:
        print(f"cannot compare: {err}")
        return EXIT_BROKEN
    if args.json:
        rules = {n: {"mean_reward": m, **asdict(p), "verdict": p.verdict} for n, (m, p) in c.rules.items()}
        print(json.dumps({"before": c.before, "after": c.after, "change": asdict(c.change), "rules": rules,
                          "left_out": c.left_out, "answer_rule": {"before": by[0], "after": by[1]}, "verdict": c.change.verdict}))
    else:
        if None in by:
            print("which rule read the answers is not named in " + " and ".join(n for n, r in zip((args.before, args.after), by) if r is None)
                  + ". Rewards read by different rules are not to be compared")
        else:
            print(f"answers read by {by[0]}")
        print(cmp.report(c))
    return EXIT_OK


def _evolve(args: argparse.Namespace) -> int:
    from . import evolve
    from ._http import Http, McpToolError, RlvrHTTPError

    http = Http(base_url=args.base_url) if args.base_url else Http()
    try:
        folder = evolve.Folder(args.folder)
        if args.action == "run":
            return _evolve_run(args, evolve, folder, http)
        if not folder.info:
            raise ValueError(f"{args.folder} holds no loop yet: start with `ememdev rlvr evolve run`")
        if args.action == "fit":
            return _evolve_fit(args, evolve, folder, http)
        got = evolve.summary(folder)
        print(json.dumps(got) if args.json else evolve.words(got))
        if args.save:
            print(f"kept as the private note {evolve.save_note(got, http)}")
        return EXIT_OK
    except (RlvrHTTPError, McpToolError, OSError, ValueError, TypeError, KeyError) as err:
        print(f"evolve stopped: {err}")
        return EXIT_BROKEN


def _evolve_run(args: argparse.Namespace, evolve: Any, folder: Any, http: Any) -> int:
    from pathlib import Path

    from .answers import named

    rule, raw = named(json.loads(Path(args.forecasts).read_text(encoding="utf-8")), "forecasts") if args.forecasts else (None, None)
    if args.pack:
        if args.use_learned:
            raise ValueError("--use-learned is for your live questions; practice only shows what would have happened")
        from .pack import Pack

        left = evolve.run_packs(folder, [Pack(p) for p in args.pack], args.agent, raw, rule)
        if left:
            print(f"{left} tasks left out: no forecast, or not a range")
        print(evolve.words(evolve.summary(folder)))
        return EXIT_OK
    deck = args.deck or folder.info.get("deck")
    if not deck:
        raise ValueError("name past tasks with --pack FOLDER, or your private deck with --deck NAME")
    if folder.info and deck != folder.info.get("deck"):
        raise ValueError(f"{args.folder} is the loop of {folder.info.get('deck') or 'a practice pack'}; use another folder")
    org = args.org or folder.info.get("org")
    items = evolve.questions(deck, org=org, day=args.day, http=http)
    if raw is None:
        for it in items:
            print(json.dumps({"task": it["id"], "input": it["input"]}))
        return EXIT_OK
    evolve.same_rule(folder, rule)
    state = evolve.summary(folder)["state"] if folder.info else evolve.CANNOT_TELL
    if args.use_learned and state != evolve.BETTER:
        raise ValueError(f"--use-learned works only while the report says better, and it says {state}. {evolve.ADVICE[state]}")
    got = evolve.ask(folder, items, raw)
    now = folder.state().learned if folder.info else evolve.Settings()
    for a in got:
        print(json.dumps({"task": a.case.id, "raw": a.case.raw, "use": a.copies["learned"] if args.use_learned else a.case.raw,
                          "watched": a.copies["learned"]}))
    print(f"{len(got)} answered. `use` holds " + ("the learned forecast, as you asked" if args.use_learned else "your own forecast")
          + f". `watched` is the copy moved by settings learned from {now.cases} outcomes")
    print(evolve.ADVICE[state])
    if not args.commit:
        print("nothing was kept: add --commit to send the raw forecasts to your private deck, so that they can be checked later")
        return EXIT_OK
    if not args.log_entry_stays and not (folder.path / "commits.jsonl").exists():
        print(evolve.LOG_WORDS)
        print("Nothing was sent. If that is fine, add --log-entry-stays")
        return EXIT_BROKEN
    if not folder.info:
        folder.start(source="private", deck=deck, org=org, answer_rule=rule)
        folder.save()
    sent = evolve.send(folder, items, got, http)
    print(f"{len(sent)} raw forecasts committed in private")
    return EXIT_OK


def _evolve_fit(args: argparse.Namespace, evolve: Any, folder: Any, http: Any) -> int:
    from . import export

    if folder.info.get("source") == "pack":
        raise ValueError("a practice loop learns while it runs; read it with `ememdev rlvr evolve report`")
    have = [r["task"] for r in evolve._lines(folder.path / "outcomes.jsonl")]
    rows = export.read_jsonl(args.rows) if args.rows else export.export_private(folder.info["deck"], org=folder.info.get("org"), http=http, have=have)
    got = evolve.take(folder, rows, pubkey_b32=args.pubkey)
    print(f"{got['new']} new outcomes, each checked")
    if got["next"]:
        print(f"the settings change once a week: next on {_utc(got['next'])[:10]}")
    elif got["learned"]:
        s = folder.state().learned
        print(f"settings now: trust {s.trust:.2f}, range times {s.width:.2f}, learned from {s.cases} outcomes")
    else:
        print(f"nothing learned yet: that takes {evolve.LEAST} outcomes, some of them new")
    state = evolve.summary(folder)["state"]
    print(f"evolve: {state}. {evolve.ADVICE[state]}")
    return EXIT_OK


def _desk(args: argparse.Namespace) -> int:
    from pathlib import Path

    from . import desk as dk
    from . import desk_rules

    try:
        d = dk.Desk(args.desk)
        split = args.split or ("eval" if args.family in dk.EVALUATION_ONLY else "valid")
        if args.action == "verify":
            checks = d.verify()
            for name, holds, detail in checks:
                print(f"{_MARK[holds]:4} {name}: {detail}")
            return EXIT_OK if all(c[1] for c in checks) else EXIT_BROKEN
        if args.action in ("score", "replay"):
            if not args.runs:
                raise ValueError("name the runs file")
            runs, rule = _runs(Path(args.runs).read_text(encoding="utf-8"), dk.ACTION_RULE)
            if args.action == "replay":
                cid = args.task or next(iter(runs))
                if cid not in runs:
                    raise ValueError(f"no run of task {cid} in {args.runs}")
                for k, message in enumerate(_turns(dk, d, cid, runs[cid], rule)):
                    print(f"--- {k}\n{message}")
                return EXIT_OK
            print(_desk_score(dk, desk_rules, d, runs, rule))
            return EXIT_OK
        items = d.items(args.family, split)
        if args.action == "show":
            cid = args.task or next(iter(items))
            if cid not in items:
                raise ValueError(f"no task {cid} in {args.family} {split}")
            print(f"task {cid}\n\n{dk.SYSTEM[args.family]}\n\n{dk.open_episode(args.family, items[cid], d.meta).opening()}")
            return EXIT_OK
        if args.action == "play":
            if not args.runs:
                raise ValueError("name the runs file to write")
            with open(args.runs, "w", encoding="utf-8") as fh:
                for cid in items:
                    ep = desk_rules.play(d, args.player, cid)
                    fh.write(json.dumps({"task": cid, "action_rule": ep.rule, "replies": [json.dumps(r) for r in ep.actions]}) + "\n")
            print(f"wrote {len(items)} runs of {args.player!r} to {args.runs}")
            return EXIT_OK
        print(_desk_rules(dk, desk_rules, d, args.family, split, args.again))
    except (OSError, ValueError, KeyError, RuntimeError) as err:
        print(f"desk: {err.args[0] if isinstance(err, KeyError) else err}")
        return EXIT_BROKEN
    return EXIT_OK


def _runs(text: str, default: str) -> Tuple[Dict[str, list], str]:
    """The replies by task, and the one action rule that reads them: the one
    the lines name, else `default`."""
    out: Dict[str, list] = {}
    named = set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line)
        if not isinstance(r, dict) or not isinstance(r.get("task"), str) or not isinstance(r.get("replies"), list):
            raise ValueError(f"line {n} is not {{\"task\": cid, \"replies\": [...]}}")
        if r["task"] in out:
            raise ValueError(f"line {n}: task {r['task']} is there twice")
        out[r["task"]] = r["replies"]
        named.add(r.get("action_rule", default))
    if not out:
        raise ValueError("the runs file is empty")
    if len(named) > 1:
        raise ValueError(f"the runs name two action rules, {' and '.join(sorted(map(str, named)))}: score them apart")
    return out, named.pop()


def _turns(dk: Any, d: Any, cid: str, replies: list, rule: str) -> Any:
    family, _, item = d.item(cid)
    ep = dk.open_episode(family, item, d.meta, rule)
    yield ep.opening()
    for r in replies:
        yield f"> {r}\n{ep.act(r)}"
    if not ep.done:
        yield f"The run stops before the end. Pay so far {ep.pay():.3f}."


def _pays(rules: Any, d: Any, family: str, item: Dict[str, Any], again: bool) -> Dict[str, float]:
    stored = item.get("pays")
    if stored and not again:
        return stored
    return {n: rules.play_item(family, n, item, d.meta).pay() for n in rules.PLAYERS[family]}


_UNIT = {"look": "places"}


def _why(family: str) -> str:
    return _WHY if family != "look" else (
        "The place is the independent unit, not the task: tasks of one place share its passes.\n"
        "Code written for the known wordings solves them. Look at the split with new wordings, and do not read a gain here as knowledge of fields."
    )


_WHY = (
    "The month is the independent unit, not the task: tasks of one month share their weather.\n"
    "These tasks do not show that RL is needed. A planner can also teach by example."
)


def _desk_rules(dk: Any, rules: Any, d: Any, family: str, split: str, again: bool) -> str:
    items = list(d.items(family, split).values())
    months = [dk.month_of(i) for i in items]
    pays = [_pays(rules, d, family, i, again) for i in items]
    use = "; for evaluation only" if family in dk.EVALUATION_ONLY else "" if family == "watch" else f"; {dk.USE[family]}"
    out = [f"{family}, {split}: {len(items)} tasks in {len(set(months))} {_UNIT.get(family, 'months')}, by {dk.PAY[family]}{use}"]
    if "sample" in d.meta:
        out.append("This is the small sample. It shows how a task works, not how large the room is.")
    out += [f"  {rules.ROLE[n]:12} {n:30} {dk.by_month(months, [p[n] for p in pays])}" for n in rules.PLAYERS[family]]
    best = rules.stronger_rule(family)
    out.append(f"  room: planner minus {best}: {dk.by_month(months, [p['planner'] - p[best] for p in pays])}")
    return "\n".join([*out, _why(family)])


def _desk_score(dk: Any, rules: Any, d: Any, runs: Dict[str, list], rule: str) -> str:
    from .settle import PAY_2, settle

    groups: Dict[Any, list] = {}
    for cid, replies in runs.items():
        family, split, item = d.item(cid)
        groups.setdefault((family, split), []).append((replies, item))
    out = []
    for (family, split), got in groups.items():
        months, mine, cut, refused, second = [], [], 0, 0, []
        for replies, item in got:
            ep = dk.open_episode(family, item, d.meta, rule)
            for r in replies:
                ep.act(r)
            cut, refused = cut + (not ep.done), refused + len(ep.refused)
            months.append(dk.month_of(item))
            mine.append(ep.pay())
            second.append(settle(ep))
        pays = [_pays(rules, d, family, item, False) for _, item in got]
        out.append(f"{family}, {split}: {len(got)} of {len(d.items(family, split))} tasks in {len(set(months))} {_UNIT.get(family, 'months')}, by {dk.PAY[family]}, replies read by {rule}")
        if family != "watch":
            out.append(f"  {dk.USE[family]}")
        out.append(f"  your runs {dk.by_month(months, mine)}; {refused} replies not used, {cut} runs stop before the end")
        out.append(f"  {sum(s.valid for s in second)} of {len(second)} runs gave an answer that can be read; by {PAY_2[family]}, not to be compared with the lines here, "
                   f"{dk.by_month(months, [s.pay for s in second])}")
        out += [
            f"  minus {rules.ROLE[n]}, {n}: {dk.by_month(months, [m - p[n] for m, p in zip(mine, pays)])}" for n in rules.PLAYERS[family]
        ]
        if family == "look":
            out += _kinds(dk, d, split, {id(item): pay for (_, item), pay in zip(got, mine)})
    return "\n".join([*out, _why(family)])


def _kinds(dk: Any, d: Any, split: str, paid: Dict[int, float]) -> List[str]:
    """The mean of each kind of question over ALL its questions, beside the pack's pass mark for it. A kind is passed
    only when the low end of its range is above the mark."""
    marks = ((d.meta.get("pass_marks") or {}).get(split) or {}).get("kinds") or {}
    kinds: Dict[str, List[Tuple[str, float]]] = {}
    for item in d.items("look", split).values():
        kinds.setdefault(item["sealed"]["ask"]["kind"], []).append((dk.month_of(item), paid.get(id(item), 0.0)))
    out, passed = ["  by kind of question, a question left out counts as 0:"], 0
    for k, rows in sorted(kinds.items()):
        m = dk.by_month([a for a, _ in rows], [b for _, b in rows])
        mark = marks.get(k)
        good = mark is not None and m.low is not None and m.low > mark["mean"]
        passed += good
        said = "no pass mark in this folder" if mark is None else f"mark {mark['mean']:.3f} ({mark['by']}): {'passed' if good else 'not passed'}"
        out.append(f"    {k:6} {len(rows):4} tasks {m}, {said}")
    return out + ([f"  {passed} of {len(kinds)} kinds passed"] if marks else [])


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
    empty = 0
    for v in verdicts:
        # A private forecast that was void, late or not revealed has no signed record.
        nothing = v.source == "private" and all(c.holds is None for c in v.checks)
        empty += nothing
        bad += 0 if v.ok or nothing else 1
        if args.json:
            print(json.dumps({"row": v.index, "task": v.task, "ok": v.ok,
                              "checks": [{"name": c.name, "holds": c.holds, "detail": c.detail} for c in v.checks]}))
        else:
            marks = " ".join(f"{c.name}:{_MARK[c.holds]}" for c in v.checks)
            print(f"row {v.index} {v.source} {v.task}: {'ok' if v.ok else 'no record to check' if nothing else 'FAILED'}  {marks}")
            for c in v.failed():
                print(f"    {c.name}: {c.detail}")
    if not args.json:
        print(f"{len(verdicts) - bad - empty} of {len(verdicts)} rows hold" + (f", {empty} have no record" if empty else ""))
    return EXIT_BROKEN if bad else EXIT_OK


def _verify_proof(args: argparse.Namespace) -> int:
    from .anchor import AnchorError, parse_response
    from .proof import ProofError, TimeProof, existed_by, fixed_in_time
    from .result_file import ResultFileError, holds_proof, open_result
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
        saved = open_result(proof_json) if holds_proof(proof_json) else None
        if args.token:
            with open(args.token, "rb") as fh:
                resp = fh.read()
        elif saved is not None:
            resp = saved.response
        else:
            raise ValueError("a bare time proof needs the authority's token as the second file")
        task: Optional[Task] = None if saved is None else saved.task
        if saved is not None:
            proof_json = saved.time_proof
        if args.task:
            with open(args.task, "rb") as fh:
                task = Task.from_json(fh.read())
    except ResultFileError as e:
        out["broken_link"] = str(e)
        return finish(EXIT_BROKEN, [f"broken link: {e}"])
    except (OSError, ValueError, RecursionError) as e:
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

    if saved is not None:
        out["task"], out["forecast"] = saved.task.cid(), saved.forecast
        lines += [f"  {x}" for x in saved.says]
        if saved.forecast is not None:
            lines.append(f"  forecast: {json.dumps(saved.forecast)}")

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
