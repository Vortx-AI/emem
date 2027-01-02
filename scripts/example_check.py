#!/usr/bin/env python3
"""Does every example we publish actually work when you run it?

    python3 scripts/example_check.py                  run them all
    python3 scripts/example_check.py --list           show what was found
    python3 scripts/example_check.py --origin http://127.0.0.1:5051

Why this exists
---------------
Documentation is a promise about behaviour, and nothing here was checking it.
`route_truth.py` asserts the routes ANSWER; that is a weaker claim than the
examples being runnable, and the gap between them is where a caller lives. A
worked example that 400s teaches an agent that the surface is broken, and it
teaches it at exactly the moment the agent is deciding whether to keep going.

The failure this is aimed at is not a 404. It is the plausible repair: a
published line that returns 200 and does not carry what the text around it
promised, so the caller follows the advice, gets a success, and is no further
forward. That shape has now been found twice on this pair of systems in one day
-- once where `GET /at` was advertised for counts that only `POST /at` returns,
and once where a refusal told a caller to rephrase a question whose place had
already been extracted and distrusted. Both answered 200. Neither helped.

What counts as a pass
---------------------
The call is made and the response is NOT an `emem.error.v1` envelope. A 2xx
carrying an error body is a failure here, because that is precisely the shape
that reads as success to everything except a human.

Placeholders are SKIPPED AND COUNTED, never silently dropped: `<cid>`, `{cell}`,
`YOUR_KEY`, an elided body. A harness that quietly ignores what it cannot run
reports a coverage it does not have, which is the same defect in the checker
that it exists to find in the docs.
"""
import argparse
import concurrent.futures
import glob
import html
import json
import os
import pathlib
import re
import shlex
import subprocess
import time
import sys

import emem_auth

REPO = pathlib.Path(__file__).resolve().parent.parent

SOURCES = ["docs/**/*.md", "web/*.html", "SKILL.md", "README.md", "AGENTS.md", "examples/**/*.md"]

# Files that record what a call looked like ON A DATE, or reproduce another
# agent's signed words. Rewriting or re-running those is not a check, it is
# damage. Same list-with-reasons discipline as sync_counts.
FROZEN = (
    "collaboration-log.md",   # reproduces signed notes verbatim
    "collaboration-log/",     # its parts, the notes in full
    "docs/errors.md",         # shows each error envelope on purpose
    "audit-repro-",           # a dated reproduction of one run
    "whitepaper-v1",          # the DOI-cited archive
    "CHANGELOG.md",           # every entry is a past release
)

# `curl` at a line start, after whitespace, or straight after a tag. The last
# case is the one that was missing: a served page writes `<pre><code>curl ...`,
# so the character before the command is `>` and a pattern wanting whitespace
# matched nothing at all. Twelve commands on the homepage, none of them seen.
CURL_START = re.compile(r"(?:^|[\s>])(?P<c>curl\b)")

# The dot is for a placeholder that names a field of an earlier answer, such as
# `<tokens.cube from the call above>`. Without it that example was sent as
# written and failed with a 400 every run from 7 November 2026.
PLACEHOLDER = re.compile(r"<[a-z_][a-z_. ]*>|\{[a-z_0-9]+\}|YOUR_|\.\.\.|…|\$\{|\bexample\.com\b|xxxx", re.I)

# A PUBLISHED REFUSAL.
#
# Some examples are the first half of a signed write. The page sends the body
# with no signature on purpose, because the refusal is where a caller gets the
# digest to sign. Run as an ordinary example, it "fails" for doing what the page
# says it does: production truth was red from 7 November 2026 on two of them.
# Skipping them would stop checking the thing the page promises, which is the
# refusal itself. So the page states it on a line above the fence:
#
#     <!-- example_check: refuses 401 derive_attestation_required -->
#
# and the example passes only when the responder refuses with that status and
# that code, at the top level or in `details.code`. An unsigned write that
# starts to succeed fails here, and that is a regression worth hearing about.
EXPECT = re.compile(r"<!--\s*example_check:\s*refuses\s+(\d{3})\s+([a-z_]+)\s*-->")


def where(path) -> str:
    """Render a source label, whichever KIND of source it came from.

    `sources()` yields `pathlib.Path` under the repo; `served_sources()` yields
    a STRING like "https://emem.dev/ (served)", because a command injected into
    a page by the responder has no file. This line called
    `path.relative_to(REPO)` unconditionally and crashed with AttributeError on
    the string.

    It only ever ran when there WAS a failure, and only for a served-page one --
    exactly the case served scanning was added to catch. So the reporting path
    took out the finding it existed to report, and CI showed a traceback
    instead of which example is broken.
    """
    if isinstance(path, pathlib.Path):
        try:
            return str(path.relative_to(REPO))
        except ValueError:
            return str(path)
    return str(path)


def sources():
    out = []
    for pat in SOURCES:
        for f in glob.glob(str(REPO / pat), recursive=True):
            name = pathlib.Path(f).name
            if any(fr in f for fr in FROZEN):
                continue
            out.append(pathlib.Path(f))
    return sorted(set(out))


# COMMANDS THE FILES DO NOT CONTAIN.
#
# The homepage's film strip is rendered by the responder: twelve frames, each
# with a command parameterised by that place's real cell64, none of which exists
# in web/index.html. A gate that reads the repository therefore checks every
# published example EXCEPT the ones a reader is most likely to try, which is the
# wrong twelve to miss.
#
# So the served page is scanned too, as one more source. It is fetched, not
# built, because what is being checked is what a reader receives.
SERVED = ["/"]


def served_sources(origin: str):
    """The pages whose commands only exist after the responder fills them in."""
    out = []
    for path in SERVED:
        # run_one, not _run_once: this fetch competes with the very checks it
        # is fetching FOR, and a page that did not arrive silently drops every
        # command the responder injects into it. Which is the twelve on the
        # homepage's film strip, the ones a reader is most likely to try.
        code, body = run_one(f"curl -s {origin}{path}", origin, timeout=90)
        if code and code.isdigit() and 200 <= int(code) < 300 and body:
            out.append((f"{origin}{path} (served)", body))
        else:
            # Undetermined, and said so: a served page that did not arrive is
            # not a page with no examples in it.
            print(f"  note: could not read {origin}{path} (status {code}), so any "
                  f"commands the responder injects there went unchecked")
    return out


def extract(path: pathlib.Path):
    """Every curl invocation, with the file and line it came from."""
    return _extract_from(path.read_text(encoding="utf-8", errors="ignore"))


def _extract_from(text: str):
    """The same, from markup already in hand (a served page, say)."""
    # Unescape with the stdlib rather than a hand-written table: my table
    # covered &#39; and not &#x27;, so every example in web/tools.html came out
    # carrying literal entity text and would have "failed" as a shell parse
    # error -- a checker reporting the docs broken when it was the reader.
    text = html.unescape(text)
    # FOLLOW BACKSLASH CONTINUATIONS. Stopping at the first newline reported 30
    # published examples as broken when every one of them was correct: the
    # extractor was cutting the command before its -H and -d lines, then
    # blaming the docs for the 400 that a bodyless POST obviously returns. A
    # harness that truncates its input finds faults it created.
    out = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        if not CURL_START.search(lines[i]):
            i += 1
            continue
        start = i
        parts = []
        while i < len(lines):
            seg = lines[i].rstrip()
            parts.append(seg.rstrip("\\").strip())
            i += 1
            joined = " ".join(parts)
            # Continue while the line asks to (trailing backslash) OR while a
            # quote is still open -- several examples put a JSON body across
            # lines inside one pair of quotes with no backslashes at all, and
            # cutting at the newline turned a correct example into a bodyless
            # POST that obviously 400s.
            if seg.endswith("\\"):
                continue
            if joined.count("'") % 2 or joined.count('"') % 2:
                continue
            break
        joined = " ".join(p for p in parts if p).strip()
        expect = _expected_refusal(lines, start)
        # EVERY command on the line, not the first.
        #
        # A file puts one command per block, so taking the first `curl` and
        # stopping was right for files and wrong the moment a page was rendered
        # by the responder: the homepage's film strip is twelve commands on one
        # 14,900-character line, and eleven of them went unchecked while the
        # report said everything was checked.
        for m in CURL_START.finditer(joined):
            cmd = joined[m.start("c"):]
            # strip a trailing ``` or prose that shares the closing line
            cmd = cmd.split("```")[0].strip()
            # HTML pages carry the command inside <code>; the closing tags ride
            # along on the last line and became part of the URL.
            cmd = re.split(r"</code>|</pre>|</div>|<br\s*/?>", cmd)[0].strip()
            # SYNTAX HIGHLIGHTING IS NOT PART OF THE COMMAND.
            #
            # Three pages wrap every token of their examples in a <span> for
            # colour, so the command reads `curl</span> <span
            # class="tok-flag">-sX</span> ...`. The old pattern wanted whitespace
            # before `curl` and those start with `>`, so those examples were
            # never extracted and never checked -- silently, while the report
            # said every published example answers. They are extracted now, and
            # the tags come out here, which is what makes them runnable rather
            # than four new false findings.
            # Only real markup tags. A bare `<[^>]+>` also ate the placeholders
            # written as `<the receipt you were handed>` or `&lt;id&gt;`, so the
            # placeholder check never saw them and the empty result was run.
            cmd = re.sub(r"</?(?:span|code|pre|b|i|em|strong|a|kbd|samp|var|p|li|td|th|tr|ul|ol|dd|dt|h[1-6]|small|sup|sub|u|s)\b[^>]*>", "", cmd)
            cmd = html.unescape(cmd).strip()
            if "http" in cmd:
                out.append((start + 1, cmd, expect))
    return out


def _expected_refusal(lines, start):
    """(status, code) when the lines just above a command declare a refusal.

    Looks back over blank lines and the opening fence only, so a marker binds
    to the one block under it and never to a later example in the section.
    """
    i = start - 1
    while i >= 0 and i >= start - 4:
        s = lines[i].strip()
        m = EXPECT.search(s)
        if m:
            return m.group(1), m.group(2)
        if s and not s.startswith("```"):
            return None
        i -= 1
    return None


def verdict_refusal(status, body, expect):
    """For a declared refusal: that status, an error envelope, that code."""
    want_status, want_code = expect
    if status is None:
        return "unrun"
    try:
        doc = json.loads(body)
    except Exception:
        doc = None
    if not (isinstance(doc, dict) and doc.get("schema") == "emem.error.v1"):
        return (f"{status} with no emem.error.v1 envelope; the page says it is "
                f"refused with {want_status} {want_code}")
    details = doc.get("details") if isinstance(doc.get("details"), dict) else {}
    codes = [c for c in (doc.get("code"), details.get("code")) if c]
    if status != want_status or want_code not in codes:
        return (f"{status} {'/'.join(codes) or 'no code'}; the page says it is "
                f"refused with {want_status} {want_code}")
    return "ok"


def runnable(cmd: str):
    """(ok, why-not). Placeholders are a reason, not a silent skip."""
    if PLACEHOLDER.search(cmd):
        return False, "carries a placeholder"
    if LOCAL.search(cmd):
        return False, "is for a node on your own machine"
    if "$(" in cmd or "$1" in cmd:
        return False, "needs a shell"
    if re.search(r"(?:-d|--data(?:-binary)?)\s+@", cmd):
        return False, "sends a local file an earlier step writes"
    if "|" in cmd and "jq" not in cmd:
        return False, "piped into something that is not jq"
    # A step in a sequence, not a standalone example: it needs a value the
    # previous step produced. Counted, not silently dropped -- these are
    # exactly the examples a reader runs in order, and claiming to have
    # checked them would be worse than saying I did not.
    if re.search(r"\$\(|\$[A-Z_]{2,}", cmd):
        return False, "depends on a value from an earlier step"
    # A command that lives inside a SCRIPT STRING, which the page renders and
    # this file cannot. The giveaway is JavaScript escaping: `\'` is how a quote
    # survives inside a single-quoted JS literal and is never valid inside a
    # single-quoted shell word. Reconstructing it would mean writing a JS string
    # parser into a curl checker, and guessing at the unescaping is how a
    # checker starts inventing the commands it then reports on.
    if "\\'" in cmd or "\\n" in cmd:
        return False, "lives inside a script string; the page renders it, the file cannot"
    # A stream has no end, so "did it finish" is the wrong question for it.
    if " -N" in cmd or "/sse" in cmd or "text/event-stream" in cmd:
        return False, "a stream: correct behaviour is not to finish"
    # Reads its body from stdin, which a runner has no way to supply.
    if "@-" in cmd:
        return False, "reads its body from stdin"
    return True, ""


# A published example is judged by what the responder SAYS about it. When the
# responder says nothing -- a refused connection during a restart, or a 429
# because this suite and everything else on the box share one source address --
# the example was never exercised, and reporting it as broken sends somebody to
# fix a document that is correct. Both of those clear on their own within
# seconds, so they are waited out before they are believed.
# Same sizing as lib_patience, and for the same reason: the limiter's window is
# per minute and CI shares one source address with whatever else is running.
# This failed in CI at 08:07:54 on five seconds of patience while the same suite
# passed on the box minutes either side.
TRANSPORT_RETRIES = 5
TRANSPORT_PAUSE_S = (1.0, 4.0, 10.0, 25.0)


def run_one(cmd: str, origin: str, timeout: int = 90):
    for attempt in range(TRANSPORT_RETRIES):
        status, body = _run_once(cmd, origin, timeout)
        # 502/503/504 join 429 and the transport failures. All four say the
        # responder was busy or in front of something that was, and none of them
        # is a statement about the command. Both examples this caught were
        # correct: /v1/verify answered in 30 ms and the ask-with-a-model in 6 s
        # when asked again, while the suite that reported them broken was itself
        # the load. A persistent one still fails, because five attempts over
        # forty seconds is patience, not blindness.
        transient = (status is None or status in ("", "000", "429", "502", "503", "504"))
        if not transient or attempt + 1 == TRANSPORT_RETRIES:
            return status, body
        time.sleep(TRANSPORT_PAUSE_S[min(attempt, len(TRANSPORT_PAUSE_S) - 1)])
    return status, body


HOSTED = re.compile(r"https?://emem\.dev(?![\w.])")
# An operator's command for the machine they sit at. It is never sent elsewhere.
LOCAL = re.compile(r"https?://(?:127\.0\.0\.1|localhost|\[::1\])[:/]")


def curl_argv(cmd: str, origin: str) -> list[str]:
    """The curl call of an example: no pipe, comment or `> file` after it.
    curl takes each of those words for one more address, and reports 000."""
    lex = shlex.shlex(HOSTED.sub(origin, cmd), posix=True, punctuation_chars="|>")
    lex.whitespace_split = True
    argv = []
    for word in lex:
        if word.startswith("|"):
            break
        if word.startswith(">"):
            next(lex, None)
            continue
        argv.append(word)
    return argv


def _run_once(cmd: str, origin: str, timeout: int = 90):
    try:
        argv = curl_argv(cmd, origin)
    except ValueError as e:
        return None, f"unparseable: {e}"
    # force a body-only, status-reporting invocation
    argv = [a for a in argv if a not in ("-s", "--silent")]
    argv[1:1] = ["-s", "-o", "-", "-w", "\n__STATUS__%{http_code}"]
    # A documented call that needs a signed-in account (MCP, publishing, and
    # every read on a node with REST behind an account): send the node's key
    # when the run has one.
    if any(emem_auth.headers(a) for a in argv if a.startswith("http")):
        argv[1:1] = ["-H", "Authorization: Bearer " + os.environ["EMEM_API_KEY"].strip()]
    try:
        # bytes, not text: several examples fetch a PNG or a CBOR body and
        # decoding those as utf-8 kills the run partway through, which looks
        # exactly like the harness passing everything before it.
        p = subprocess.run(argv, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s"
    except OSError as e:
        return None, f"could not run: {e}"
    raw = p.stdout.decode("utf-8", "replace")
    body, _, status = raw.rpartition("\n__STATUS__")
    return (status.strip(), body)


# What the node says when the company that runs its text model turns a call
# away. The example is right and the node is up, so the run names the cause.
MODEL_REFUSED = re.compile(r"\bmodel \S+ refused the request\b")


def model_refused(v: str) -> bool:
    return bool(MODEL_REFUSED.search(v))


def verdict(status, body):
    """A 2xx carrying an error envelope is a failure, not a pass."""
    if status is None:
        return "unrun"
    if not status.isdigit():
        return "no status"
    code = int(status)
    # curl writes 000 when nothing answered. That is no working example.
    if code == 0:
        return "no answer: the connection failed"
    try:
        doc = json.loads(body)
    except Exception:
        doc = None
    if isinstance(doc, dict) and doc.get("schema") == "emem.error.v1":
        return f"{code} but the body is an emem.error.v1: {str(doc.get('message'))[:90]}"
    if isinstance(doc, dict) and isinstance(doc.get("error"), dict):
        return f"{code} but the body carries a JSON-RPC error: {str(doc['error'].get('message'))[:80]}"
    if code >= 400:
        return f"{code}"
    return "ok"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origin", default="https://emem.dev")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--workers", type=int, default=4,
                    help="concurrent commands; kept well under the published rate")
    args = ap.parse_args()

    found, skipped = [], []
    expects = {}
    for path in sources():
        for line, cmd, expect in extract(path):
            ok, why = runnable(cmd)
            (found if ok else skipped).append((path, line, cmd, why))
            if ok and expect:
                expects[(str(path), line)] = expect

    # And the commands that only exist once the responder has filled the page
    # in. The homepage's film strip is twelve of them, each carrying a real
    # cell64, and none of them appears in any file in this repository.
    for label, body in served_sources(args.origin):
        for line, cmd, expect in _extract_from(body):
            ok, why = runnable(cmd)
            (found if ok else skipped).append((label, line, cmd, why))
            if ok and expect:
                expects[(str(label), line)] = expect

    if not found:
        print("MATCHED NOTHING: no runnable curl example found. Either the docs "
              "stopped carrying them or the extractor stopped matching; both are "
              "worth knowing and neither is a pass.")
        return 1

    if args.list:
        for path, line, cmd, _ in found:
            print(f"  {path.relative_to(REPO)}:{line}  {cmd[:110]}")
        print(f"\n  {len(found)} runnable, {len(skipped)} skipped")
        return 0

    # RUN THEM CONCURRENTLY, at a rate this responder is happy to serve.
    #
    # Sequentially this is 198 commands at one to three seconds each, and the
    # job that runs it has a five minute budget for every step it carries. It
    # was cancelled mid-run: a checker that cannot finish inside its own job
    # reports nothing at all, which is the least useful of the three possible
    # outcomes.
    #
    # Four at a time, not more. This responder publishes about ten requests a
    # second and four workers land nowhere near it, which matters because the
    # thing being measured is also the thing being asked; a checker that trips
    # the limiter it is checking against manufactures its own failures, and this
    # file has done exactly that twice.
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(run_one, cmd, args.origin): (path, line, cmd)
            for path, line, cmd, _ in found
        }
        for fut in concurrent.futures.as_completed(futures):
            path, line, cmd = futures[fut]
            try:
                status, body = fut.result()
            except Exception as e:  # a worker that died is a finding, not a pass
                failures.append((path, line, cmd, f"checker error: {e}"))
                continue
            expect = expects.get((str(path), line))
            v = verdict_refusal(status, body, expect) if expect else verdict(status, body)
            if v != "ok":
                # `unrun` on its own does not say WHY, and `run` already knows:
                # it returns "timed out after Ns" or "could not run: ...". Those
                # are different findings -- one is a slow or hung endpoint, the
                # other is a broken checker or a missing binary -- and reporting
                # both as "unrun" made a loaded machine indistinguishable from a
                # regression. Reading a status without its body is exactly how a
                # bare 504 on /v1/memory_bundle read as a proxy problem for an
                # hour on 2026-08-27.
                if v == "unrun" and body:
                    v = f"unrun: {body}"
                failures.append((path, line, cmd, v))
    # Deterministic output regardless of which finished first.
    failures.sort(key=lambda f: (str(f[0]), f[1]))

    # Exercise the label renderer on EVERY source before reporting anything.
    # It used to run only when a failure existed, and only for a served-page
    # one, so a type error in it survived until the day it had something to
    # report -- and then hid it. Formatting every label costs nothing and
    # cannot be reached only on the unhappy path.
    for src in {p for p, _, _, _ in found} | {p for p, _, _, _ in skipped}:
        where(src)

    print(f"example check: {len(found)} runnable example(s) across "
          f"{len({p for p, _, _, _ in found})} file(s); {len(skipped)} skipped "
          f"for placeholders or pipes; {len(expects)} of the runnable ones are "
          f"refusals the page declares, checked for that status and code")
    if failures:
        refused = [f for f in failures if model_refused(f[3])]
        if refused:
            print(f"\nTHE TEXT MODEL REFUSED {len(refused)} CALL(S). The example is not at fault: "
                  "the node's access to its model is. It stays red until the node answers.")
        if len(refused) < len(failures):
            print("\nA PUBLISHED EXAMPLE DOES NOT DO WHAT IT SAYS:")
        for path, line, cmd, v in sorted(failures, key=lambda f: model_refused(f[3])):
            if model_refused(v):
                v = "the text model refused the call (not a fault of the example): " + v
            print(f"  {where(path)}:{line}  -> {v}")
            print(f"      {cmd[:150]}")
            # The job log needs a login to read and annotations do not: a
            # failed production-truth run said only "exit code 1" otherwise.
            if os.environ.get("GITHUB_ACTIONS") == "true":
                msg = f"{v} :: {cmd[:200]}".replace("\r", " ").replace("\n", " ")
                print(f"::error file={where(path)},line={line}::{msg}")
        return 1
    print("Every runnable example we publish answers, none of them answers with "
          "an error envelope, and every declared refusal refuses as the page says.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
