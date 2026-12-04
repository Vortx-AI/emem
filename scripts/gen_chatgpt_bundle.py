#!/usr/bin/env python3
"""Generate and validate the ChatGPT submission bundle against the live server.

Why
---
integrations/chatgpt/tools.md documented FOUR tools that do not exist:
`emem_ask_place`, `emem_locate_place`, `emem_recall_facts`, `emem_get_receipt`.
The submission JSON beside it declares nine real ones. A reviewer reading the
two files together would have found the app describing a surface the server
does not serve, and the example CIDs were `bafy...`, which is IPFS's format and
not ours.

Nothing in the bundle was generated, so nothing kept it honest. tools.md is
generated now, from the tool catalogue the responder actually serves, for
exactly the nine tools the submission declares. The rest of the bundle is
prose and stays hand-written, but the FACTS in it are checked here.

Checks (all of them fail loudly rather than warning):
  - every tool the submission declares exists in the live catalogue
  - its readOnlyHint / destructiveHint / openWorldHint match the live server
  - no justification contradicts the flag it justifies
  - the contact address matches the agent card
  - the tool count in the prose matches the live count

Usage:
  python3 scripts/gen_chatgpt_bundle.py
  python3 scripts/gen_chatgpt_bundle.py --check
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
BUNDLE = REPO / "integrations" / "chatgpt"
SUBMISSION = BUNDLE / "chatgpt-app-submission.json"
TOOLS_MD = BUNDLE / "tools.md"
# The origin tools.md NAMES, which is the one the submission is for. It is not
# the origin the catalogue is READ from: CI checks this tree against a node it
# built and started on loopback, and a rendered file that quoted where it was
# read would differ from the checked-in one on every line that names a URL.
PUBLISHED_ORIGIN = "https://emem.dev"


def rpc(url: str, method: str, params: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps({"jsonrpc": "2.0", "id": 1,
                              "method": method, "params": params}).encode(),
        headers={"content-type": "application/json",
                 "accept": "application/json, text/event-stream"})
    raw = urllib.request.urlopen(req, timeout=90).read().decode()
    if raw.lstrip().startswith("data:"):
        raw = "\n".join(l[5:].strip() for l in raw.splitlines() if l.startswith("data:"))
    return json.loads(raw)["result"]


def catalogue(origin: str) -> dict:
    """Every tool the responder serves. /mcp advertises the core tier only, so
    this reads /mcp/full and follows nextCursor: reading one page and calling it
    the catalogue is how a tool comes to look absent when it is merely later."""
    out, cursor, pages = {}, None, 0
    while True:
        r = rpc(origin.rstrip("/") + "/mcp/full", "tools/list",
                {} if not cursor else {"cursor": cursor})
        for t in r["tools"]:
            out[t["name"]] = t
        cursor = r.get("nextCursor")
        pages += 1
        if not cursor or pages > 20:
            break
    return out


# How many read-only COUNT claims the last check() call actually examined.
# main() prints it: "0 problems" over 0 claims examined is not the same result
# as "0 problems" over nine, and the two must not print the same line.
# The annotations as the SOURCE declares them, independent of what is deployed.
#
# This gate compares the submission to the LIVE responder, which answers the
# right question ("does what we published match what we serve?") and the wrong
# one in CI. An annotation change is correct in the commit and absent from prod
# until someone deploys, so CI reads red on a commit that is right. It happened
# three times -- find_similar, guard_verdict, locate -- and the last was a race
# of two minutes between a deploy finishing and CI starting.
#
# Two questions, two answers. Disagreeing with the SOURCE is a defect in the
# commit and fails. Agreeing with the source while disagreeing with the
# responder is a deploy that has not happened, reported as UNDETERMINED (exit 2)
# and naming the fix, because passing it silently would hide a bundle that
# really is stale.
ANNOT = re.compile(
    r"read_only_hint:\s*(true|false),\s*destructive_hint:\s*(true|false),"
    r"\s*idempotent_hint:\s*(true|false),\s*open_world_hint:\s*(true|false)")

SOURCE_ANN: dict = {}
DEPLOY_LAG: list = []


def source_annotations() -> dict:
    """Tool -> annotations, parsed from the MCP catalogue in this tree."""
    f = REPO / "crates/emem-mcp/src/lib.rs"
    if not f.exists():
        return {}
    src = f.read_text(encoding="utf-8", errors="ignore")
    # `search` and `fetch` are served without the prefix (a ChatGPT connector
    # looks those names up literally). A parser keyed to `emem_` read neither,
    # so their annotations were checked by nothing for four months.
    names = [(m.start(), m.group(1))
             for m in re.finditer(r'name:\s*"(emem_[a-z0-9_]+|search|fetch)"', src)]
    anns = [(m.start(), m) for m in ANNOT.finditer(src)]
    out = {}
    for pos, name in names:
        nxt = next((m for pp, m in anns if pp > pos), None)
        if nxt:
            out[name] = {
                "readOnlyHint": nxt.group(1) == "true",
                "destructiveHint": nxt.group(2) == "true",
                "openWorldHint": nxt.group(4) == "true",
            }
    return out

CLAIMS_CHECKED = 0


# Validate against the PUBLISHED schema, not against rules typed here.
#
# Two review comments arrived on the same day for the same reason: the subtitle
# was 39 characters against a 30 limit, and every tool carried its annotations
# FLAT when the schema requires an `annotations` object. Both are stated plainly
# in the schema this file has always named in its own `$schema` field, and
# nothing ever read it. A hand-kept list of limits would have caught the first
# and never the second, because the second is a shape and not a number.
#
# The copy is vendored so CI does not depend on that host being up, and the
# fetch below compares the two so a drifted vendor announces itself instead of
# quietly validating against last month's rules.
SCHEMA_PATH = BUNDLE / "submission.schema.json"
SCHEMA_URL = ("https://developers.openai.com/plugins/schemas/"
              "chatgpt-app-submission.v1.json")


class CannotValidate(Exception):
    """The validator could not run. Not the same as the bundle being wrong.

    A missing `jsonschema` was reported as a finding, so the run printed "the
    submission bundle disagrees with https://emem.dev" and exited 1 -- a
    sentence about the bundle, on a run where the bundle was never read. The
    repo's convention has a code for this: 2 is the responder, 3 is us, and a
    dependency we forgot to install is us.
    """


def schema_findings(sub: dict) -> list[str]:
    """Every way the submission violates the published schema."""
    try:
        import jsonschema
    except ImportError as e:
        raise CannotValidate(
            "jsonschema is not installed, so the submission was NOT validated against "
            "its schema. Install it (pip install jsonschema) and re-run; this is not a "
            "verdict on the bundle, which was not checked."
        ) from e
    if not SCHEMA_PATH.exists():
        raise CannotValidate(
            f"{SCHEMA_PATH.name} is missing, so the submission was NOT validated "
            f"against its schema."
        )
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    out = []
    try:
        import urllib.request
        with urllib.request.urlopen(SCHEMA_URL, timeout=20) as r:
            live = json.load(r)
        if live != schema:
            out.append(f"{SCHEMA_PATH.name} differs from {SCHEMA_URL}; re-vendor it "
                       f"before trusting this validation")
    except Exception:
        pass  # offline is fine: the vendored copy still validates
    # The schema's own `$schema` const disagrees with the reviewer.
    #
    # The document is served from BOTH .../apps-sdk/schemas/... (which 301s) and
    # .../plugins/schemas/..., and its `$id` and `$schema` const name the
    # plugins one. The app-directory reviewer requires the apps-sdk one. That is
    # their inconsistency, not ours, and the reviewer decides acceptance -- so
    # the apps-sdk URL is what we publish, and this check does not fail us for
    # obeying the human over the redirect target. Both spellings are the same
    # document; anything else still fails.
    ALIASES = {
        "https://developers.openai.com/apps-sdk/schemas/chatgpt-app-submission.v1.json",
        "https://developers.openai.com/plugins/schemas/chatgpt-app-submission.v1.json",
    }
    for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(sub),
                    key=lambda e: list(e.path)):
        where = ".".join(str(x) for x in e.path) or "<root>"
        if list(e.path) == ["$schema"] and sub.get("$schema") in ALIASES:
            continue
        out.append(f"schema: {where}: {e.message}")
    return out


def local_findings(sub: dict) -> list[str]:
    """Checks that need only the repo.

    Kept out of check() on purpose. check() runs after the responder is
    fetched and the whole run returns 2, waived by CI, when the responder
    is unreachable. A test case whose prompt names nothing is wrong
    whether or not a server answered, and a check that can be skipped by
    someone else's outage is not guarding anything.
    """
    bad: list[str] = []
    cases = sub.get("test_cases") or []
    # A test case is run by a stranger in a fresh chat, so its prompt has to
    # carry its own referent.
    #
    # Three of the five submitted on 2026-08-27 did not. "Give me a citation
    # token for the NDVI at this farm", "Do any sources disagree about the
    # vegetation index at this place", and "Someone handed me an emem:fact:
    # token. Is it genuine?" all read fine in a conversation that had already
    # named a farm, a place, or a token. Opened cold they name nothing, so the
    # assistant asks which one, no tool is called, and the case fails against
    # its own expected_output without anything being wrong with the tools.
    #
    # The rule: a prompt that points at something must also contain the thing.
    # A place word is satisfied by a proper noun; a token word by a literal
    # emem: token. Deliberately narrow, because a checker that guesses at
    # English will reject good prompts.
    DEIXIS = re.compile(r"\b(this|that|the) (place|farm|field|site|cell|"
                        r"location|area|region)\b", re.I)
    # A prompt that talks about a citation at all must CARRY one. "Someone
    # handed me an emem:fact: token" names the grammar and supplies no value,
    # which reads as a token to a person and is nothing to paste into a tool.
    MENTIONS_TOKEN = re.compile(r"\b(token|citation|handle)\b", re.I)
    WHOLE_TOKEN = re.compile(r"emem:(fact|entity|bundle|cell):\S{8,}")
    PROPER = re.compile(r"\b[A-Z][a-z]{2,}(?:[- ][A-Z][a-z]+)*\b")
    STOP = {"Give", "What", "Which", "Where", "How", "Does", "Do", "Is", "Are",
            "Someone", "Show", "Tell", "Find", "Can", "Could", "Please"}
    for i, c in enumerate(cases or []):
        prompt = str(c.get("user_prompt") or "")
        wants = [t.strip() for t in str(c.get("tools_triggered") or "").split(",")]
        if MENTIONS_TOKEN.search(prompt) and not WHOLE_TOKEN.search(prompt) \
                and any("resolve" in t or "verify" in t for t in wants):
            bad.append(f"test_cases[{i}] asks about a citation and does not "
                       f"contain one; a reviewer opening this cold has nothing "
                       f"to hand {wants[0] or 'the tool'}")
        m = DEIXIS.search(prompt)
        if not m:
            continue
        named = [w for w in PROPER.findall(prompt) if w.split()[0] not in STOP]
        if not named:
            bad.append(f"test_cases[{i}] says {m.group(0)!r} but names no place; "
                       f"a reviewer opening this cold has nothing to resolve")

    return bad


def check(sub: dict, live: dict, card: dict, live_core: list | None = None) -> list[str]:
    global CLAIMS_CHECKED, SOURCE_ANN
    SOURCE_ANN = source_annotations()
    DEPLOY_LAG.clear()
    bad = []
    if not SOURCE_ANN:
        bad.append("parsed no tool annotation out of crates/emem-mcp; this tree "
                   "declares many, so the parser broke and the source half of "
                   "this check read nothing")
    for name, decl in sub["tools"].items():
        t = live.get(name)
        if not t:
            bad.append(f"{name}: declared in the submission, not served by the responder")
            continue
        ann = t.get("annotations") or {}
        # The published schema nests these: {"annotations": {...},
        # "justifications": {read_only_justification, ...}}. The bundle carried
        # them FLAT, which is why a reviewer had to tell us "emem_ask must
        # include an annotations object" -- the file had the values and not the
        # shape, and nothing here compared it to the schema that says so.
        d_ann = decl.get("annotations") or {}
        d_just = decl.get("justifications") or {}
        just_key = {
            "readOnlyHint": "read_only_justification",
            "destructiveHint": "destructive_justification",
            "openWorldHint": "open_world_justification",
        }
        src_ann = SOURCE_ANN.get(name, {})
        for flag in ("readOnlyHint", "destructiveHint", "openWorldHint"):
            if flag in d_ann and flag in src_ann and d_ann[flag] != src_ann[flag]:
                bad.append(f"{name}: declares {flag}={d_ann[flag]}, this tree's "
                           f"catalogue says {src_ann[flag]}")
            elif flag in d_ann and flag in ann and d_ann[flag] != ann[flag]:
                DEPLOY_LAG.append(f"{name}: {flag}={d_ann[flag]} in this tree, "
                                  f"the responder still serves {ann[flag]}")
        # a justification that contradicts the flag beside it
        for flag in ("readOnlyHint", "destructiveHint", "openWorldHint"):
            for j in (d_just.get(just_key[flag]), ):
                if not j:
                    continue
                for other in ("readOnlyHint", "destructiveHint"):
                    m = re.search(rf"{other} is (true|false)", j)
                    if m and d_ann.get(other) is not (m.group(1) == "true"):
                        bad.append(f"{name}: {just_key[flag]} says "
                                   f"'{other} is {m.group(1)}' but {other} is {d_ann.get(other)}")
    # Every COUNT the bundle states about read-only tools, checked against the
    # live annotations.
    #
    # This is the hole the scope line used to name and not fill. On 2026-08-27
    # the prose said "Seven of the nine tools are strictly read-only" while the
    # annotations said four, and the same wrong sentence sat in SEVEN
    # openWorldHint_justifications inside the submission JSON -- three of them
    # on tools that are themselves among the five that can add state, so the
    # sentence contradicted itself in place. The flags were right the whole
    # time and agreed with the server; only the sentences counting them were
    # wrong, and nothing compared a sentence to a flag.
    #
    # Scanned over every FILE in the bundle, not *.md, because the worst copies
    # were in the .json.
    ro_true = sum(1 for n in sub["tools"]
                  if ((live.get(n) or {}).get("annotations") or {}).get("readOnlyHint") is True)
    total = len(sub["tools"])
    rw_true = total - ro_true
    # Counts follow the same two-question rule as the flags above. A sentence
    # that agrees with THIS TREE's catalogue and not with the responder is a
    # deploy that has not happened. Judged against live alone, this block
    # reddened the commit that added `search` and `fetch` to the submission,
    # on thirty sentences that were all right.
    if SOURCE_ANN and all(n in SOURCE_ANN for n in sub["tools"]):
        ro_src = sum(1 for n in sub["tools"] if SOURCE_ANN[n].get("readOnlyHint") is True)
        if ro_src != ro_true:
            DEPLOY_LAG.append(f"read-only count: {ro_src} of {total} in this tree, "
                              f"the responder still serves {ro_true}")
            ro_true, rw_true = ro_src, total - ro_src
    claims = 0

    def _num(tok: str):
        words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
        tok = tok.lower()
        return words.get(tok, int(tok) if tok.isdigit() else None)

    for f in sorted(x for x in BUNDLE.iterdir() if x.is_file()):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"(\w+)(?:\s+of the (\w+) tools?)?[^.]{0,80}?strictly read-only",
                             text, re.I):
            n = _num(m.group(1))
            if n is None:
                continue
            claims += 1
            if n != ro_true:
                bad.append(f"{f.name}: says {m.group(1)} tools are strictly read-only, "
                           f"the catalogue says {ro_true}")
            t = _num(m.group(2)) if m.group(2) else None
            if t is not None and t != total:
                bad.append(f"{f.name}: says 'of the {m.group(2)} tools', "
                           f"the submission declares {total}")
        # "the other five ... materialise" -- only where it is plainly about
        # the writing half, so an unrelated "the other two" cannot be accused.
        for m in re.finditer(r"the other (\w+)[^.]{0,160}?(materialis|readOnlyHint|add state)",
                             text, re.I):
            n = _num(m.group(1))
            if n is None:
                continue
            claims += 1
            if n != rw_true:
                bad.append(f"{f.name}: says the other {m.group(1)} can add state, "
                           f"the catalogue says {rw_true}")

    CLAIMS_CHECKED = claims
    if claims == 0:
        bad.append("no read-only COUNT claim was found in any bundle file, and these "
                   "files do state one; the wording moved and this check is now "
                   "reading nothing")

    bad.extend(schema_findings(sub))

    # Portal rules the schema does not state.
    #
    # The schema says test_cases has minItems 5 and NO maximum, and the portal
    # rejected seven with "must include exactly 5 entries". Same shape as the
    # $schema URL: the document and the reviewer disagree, and the reviewer
    # decides acceptance. So these are checked here, marked as what they are --
    # observed portal behaviour, not schema text -- because nothing else will
    # catch them and the next person will otherwise re-derive them from a
    # rejection.
    cases = sub.get("test_cases")
    if isinstance(cases, list) and len(cases) != 5:
        bad.append(f"portal rule (not in the schema): test_cases must be exactly 5, "
                   f"found {len(cases)}")

    # Every tool the responder serves on /mcp, the endpoint this submission
    # names, must be declared. The check above walks the declared set and asks
    # the server; the portal also walks the server and asks the declared set,
    # and for four months `search` and `fetch` were served there, wrongly
    # annotated, and declared nowhere. An empty /mcp listing is a read that
    # failed, not a surface with nothing on it.
    declared = set(sub.get("tools") or {})
    served = [t["name"] for t in (live_core or [])]
    if live_core is not None and not served:
        raise CannotValidate("/mcp listed no tools; the core tier cannot be empty, so the read failed")
    for name in served:
        if name not in declared:
            bad.append(f"{name}: served on /mcp, not declared in the submission")

    # Every tools_triggered must name a tool this submission declares, or the
    # reviewer is told to expect a call we never advertised.
    for i, c in enumerate(cases or []):
        named = [t.strip() for t in str(c.get("tools_triggered") or "").split(",") if t.strip()]
        for t in named:
            if t not in declared:
                bad.append(f"test_cases[{i}] expects {t}, which this submission does not declare")

    contact = (card.get("emem") or {}).get("contact")
    for f in sorted(BUNDLE.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        for addr in set(re.findall(r"[\w.+-]+@[\w.-]+\.\w+", text)):
            if contact and addr != contact:
                bad.append(f"{f.name}: contact {addr} does not match the agent card ({contact})")
    return bad


def render(sub: dict, live: dict) -> str:
    lines = [
        "# Tools",
        "",
        "<!-- GENERATED by scripts/gen_chatgpt_bundle.py from the tool catalogue this",
        "     responder actually serves. Do not edit by hand: run the script.",
        "",
        "     This file previously documented four tools that do not exist",
        "     (emem_ask_place, emem_locate_place, emem_recall_facts, emem_get_receipt)",
        "     while the submission JSON beside it declared nine real ones. Nothing",
        "     generated it, so nothing kept it true. -->",
        "",
        f"The app declares **{len(sub['tools'])} tools**. Each one below is checked against "
        f"`{PUBLISHED_ORIGIN}/mcp/full` at generation time: the name exists, and the MCP annotations "
        "here are the annotations the server sends.",
        "",
        "Reads on emem.dev need an account (sign in, or an API key); a node you run needs none. None of emem's write verbs is exposed in this app.",
        "",
    ]
    for name in sub["tools"]:
        t = live[name]
        decl = sub["tools"][name]
        ann = t.get("annotations") or {}
        schema = t.get("inputSchema") or {}
        props = schema.get("properties") or {}
        required = schema.get("required") or []
        desc = " ".join((t.get("description") or "").split())
        if len(desc) > 600:
            desc = desc[:597].rsplit(" ", 1)[0] + "…"
        lines += [f"## `{name}`", "", desc, ""]
        ro = ann.get("readOnlyHint")
        # The submission keeps these under `justifications.<flag>_justification`.
        # This read `readOnlyHint_justification`, a key the JSON does not have,
        # so every non-read-only tool rendered an empty reason.
        just = decl.get("justifications") or {}

        def why(key: str) -> str:
            return " ".join((just.get(key) or "").split())[:400]

        lines += [
            f"**Read-only:** {'yes' if ro else 'no'}. "
            + (why("read_only_justification") if not ro
               else "It reads and returns; it adds nothing another reader would see."),
            "",
        ]
        for label, flag, key in [("Open world", "openWorldHint", "open_world_justification"),
                                 ("Destructive", "destructiveHint", "destructive_justification")]:
            if why(key):
                lines += [f"**{label}:** {'yes' if ann.get(flag) else 'no'}. {why(key)}", ""]
        if props:
            # Required keys first: the first version listed six optional fields
            # and omitted the one required field directly above a line saying it
            # was required, which is a worked example that does not work. Then
            # the fields a caller actually fills in: a documented example, then
            # the location and question keys. Alphabetical order after the
            # required ones cut `place` from emem_ask's example, the field its
            # description tells you to send.
            primary = ["q", "query", "place", "cell", "lat", "lng", "id", "text", "token", "key"]

            def rank(k: str) -> tuple:
                spec = props[k] or {}
                return (0 if k in required else 1,
                        0 if spec.get("example") is not None else 1,
                        primary.index(k) if k in primary else len(primary))

            order = sorted(props, key=lambda k: (rank(k), list(props).index(k)))
            body = []
            for k in order[:7]:
                spec = props[k] or {}
                ex = spec.get("example")
                if ex is None:
                    # JSON Schema lets `type` be a LIST, and seven properties
                    # became unions when their types were declared. Passing a
                    # list to dict.get raises "unhashable type: 'list'", which
                    # crashed this generator rather than failing a check: a
                    # traceback where a verdict belongs. The first member is the
                    # one a placeholder should look like.
                    t = spec.get("type")
                    if isinstance(t, list):
                        t = t[0] if t else None
                    ex = {"string": f"<{k}>", "number": 0, "integer": 0,
                          "boolean": False, "array": [], "object": {}}.get(t, f"<{k}>")
                # ensure_ascii=False, or a placeholder renders as \u2026 in a code block
                body.append((k, json.dumps(ex, ensure_ascii=False), k in required))
            width = max(len(json.dumps(k, ensure_ascii=False)) + len(v) for k, v, _ in body)
            rows = []
            for i, (k, v, req) in enumerate(body):
                pair = f'{json.dumps(k, ensure_ascii=False)}: {v}'
                comma = "," if i < len(body) - 1 else ""
                note = "" if req else f'{" " * max(1, width + 2 - len(pair) - len(comma))}// optional'
                rows.append(f"  {pair}{comma}{note}")
            lines += ["**Input**", "", "```json", "{"] + rows + ["}", "```", ""]
            if required:
                lines += ["Required: " + ", ".join(f"`{r}`" for r in required), ""]
        lines += ["---", ""]
    lines += [
        "## Verifying any answer",
        "",
        "Every response carries an ed25519 receipt. `emem_verify_receipt` checks it against "
        f"the responder's published key at `{PUBLISHED_ORIGIN}/.well-known/emem.json`, so an answer can "
        "be checked without trusting the responder that produced it. Fact identifiers are "
        "base32 blake3 content addresses over canonical CBOR; they are not IPFS CIDs and do "
        "not begin with `bafy`.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--origin", default="https://emem.dev")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    sub = json.loads(SUBMISSION.read_text(encoding="utf-8"))

    # Before the network, so an unreachable responder cannot waive it.
    local = local_findings(sub)
    if local:
        print("the submission bundle is wrong on its own terms:")
        for p in local:
            print("  ", p)
        return 1

    try:
        live = catalogue(a.origin)
        live_core = rpc(a.origin.rstrip("/") + "/mcp", "tools/list", {})["tools"]
        card = json.loads(urllib.request.urlopen(
            a.origin.rstrip("/") + "/.well-known/agent-card.json", timeout=45).read().decode())
    except Exception as e:
        print(f"could not read the responder at {a.origin}: {type(e).__name__}: {e}")
        print("Undetermined, not clean: this bundle is validated AGAINST the server,")
        print("so an unreachable server means nothing here was checked.")
        return 2

    try:
        problems = check(sub, live, card, live_core)
    except CannotValidate as e:
        print(f"the submission was not checked: {e}")
        return 3
    if problems:
        print(f"the submission bundle disagrees with {a.origin}:")
        for p in problems:
            print("  ", p)
        return 1

    if DEPLOY_LAG:
        # The submission matches this tree and the responder is behind it. That
        # is a deploy that has not happened, not a wrong commit, and calling it
        # a failure taught CI to redden on correct changes three times.
        print(f"UNDETERMINED: the submission matches this tree's catalogue, and "
              f"{a.origin} has not been redeployed with it yet.")
        for m in DEPLOY_LAG:
            print(f"  - {m}")
        print("  Nothing here is wrong. Run scripts/redeploy.sh, then re-run this "
              "check; it stays undetermined rather than passing, because a bundle "
              "that really is stale looks the same from here.")
        return 2

    body = render(sub, live)
    if a.check:
        have = TOOLS_MD.read_text(encoding="utf-8") if TOOLS_MD.exists() else ""
        if have != body:
            # Say WHAT differs. This printed one line -- "is stale" -- and a CI
            # run that failed here could not be told apart from a run where the
            # responder answered with a short catalogue, because the only
            # evidence either way was on the runner and gone.
            import difflib
            diff = list(difflib.unified_diff(
                have.splitlines(), body.splitlines(),
                fromfile="integrations/chatgpt/tools.md (checked in)",
                tofile=f"rendered from {a.origin} just now", lineterm="", n=1))
            print("integrations/chatgpt/tools.md disagrees with the live catalogue "
                  f"({len(diff)} diff line(s)); first 40:")
            for line in diff[:40]:
                print("  ", line)
            # A catalogue that came back SHORT renders a shorter file, and that
            # is a responder or network problem wearing a stale file's clothes.
            documented = have.count("\n## `emem_")
            if documented and len(live) < documented:
                print(f"\n  UNDETERMINED: the responder listed {len(live)} tools and this file "
                      f"documents {documented}. Nothing here is stale; the catalogue read short.")
                return 2
            print("\n  Run scripts/gen_chatgpt_bundle.py to regenerate.")
            return 1
        print(f"bundle agrees with {a.origin}: {len(sub['tools'])} tools declared, all served, "
              f"annotations match, no contradictory justifications, contact matches the card")
        print(f"  scope: the {len(sub['tools'])} tools this submission DECLARES, checked against")
        print(f"  the live catalogue, plus tools.md and the e-mail addresses in "
              f"{len(list(BUNDLE.glob('*.md')))} .md file(s).")
        print(f"  Cross-checked {CLAIMS_CHECKED} read-only COUNT claim(s) across every file "
              f"in the bundle against the live annotations.")
        print(f"  Validated against {SCHEMA_PATH.name}, the published submission schema: "
              f"shape, required fields and every length limit it states.")
        print("  NOT covered: the rest of the prose, whether the declared set is the")
        print("  right set, and the domain-verification token, which the portal")
        print("  reissues per submission and no check here can know.")
        return 0
    TOOLS_MD.write_text(body, encoding="utf-8")
    print(f"wrote {TOOLS_MD.relative_to(REPO)} from {len(live)} live tools "
          f"({len(sub['tools'])} declared)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
