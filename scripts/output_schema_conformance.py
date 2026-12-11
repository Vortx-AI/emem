#!/usr/bin/env python3
"""Every tool that declares an outputSchema must actually satisfy it.

Why this exists
---------------
`outputSchema` is the only descriptor field that binds runtime behaviour: the
MCP spec requires a tool declaring one to return conforming `structuredContent`
on every successful call. A unit test can check the schema is well-formed JSON
Schema; only a live call can check the RESULT conforms to it.

The gap was real. A sweep of the live responder found eleven declaring tools,
all conforming on success, and turned up a documentation defect instead: three
places in this repo said the obligation held "on EVERY call". It does not —
an `isError` result carries prose and no structured mirror, because there is no
result to mirror, and synthesising a conforming object for a failure would make
the schema describe something that did not happen. The code was right and the
comments overstated it, which is the failure mode this repo keeps finding.

So this asserts the thing that is true: declare a schema, and a successful call
returns structured content that validates against it.

Usage:
  scripts/output_schema_conformance.py             # against https://emem.dev
  scripts/output_schema_conformance.py --check     # non-zero exit on violation
  EMEM_RESPONDER=http://localhost:5051 scripts/... # against a local node
  EMEM_MCP_BUDGET=6000 ...                         # the budget that node runs with
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

from lib_patience import patient

RESPONDER = os.environ.get("EMEM_RESPONDER", "https://emem.dev").rstrip("/")
CELL = "defi.zb4e3.zaeed.fEya"

# One successful call per declaring tool. A tool added to the declaring set
# without an entry here fails the run rather than being skipped silently: an
# unverifiable promise is the thing this script exists to prevent.
ARGS: dict[str, dict] = {
    "emem_recall": {"cell": CELL, "bands": ["indices.ndvi"]},
    "emem_memory_token": {"cell": CELL, "fact_cid": "v" * 52},
    "emem_guard_verdict": {"texts": ["Elevation at Leh is 3500 m."]},
    "emem_echo_verify": {},  # filled at runtime with a real token
    "emem_errors": {},
    "emem_manifests": {},
    "emem_capabilities": {},
    "emem_grid_info": {},
    "emem_substrates": {},
    "emem_log_sth": {},
    "emem_log_witnesses": {},
    # The ChatGPT deep-research contract pair plus the one-shot ask. All
    # three declared an outputSchema with no success-path call here, so
    # three of fourteen promises were unverified. `fetch` takes an id from
    # `search`, so like echo_verify it is filled at runtime from a real one
    # rather than from a constant that would rot.
    "emem_ask": {"cell": CELL, "question": "What is the elevation here?"},
    "search": {"query": CELL},
    "fetch": {},  # filled at runtime with an id `search` actually returned
    "emem_locate": {"place": "Mount Fuji"},
    "emem_memory_token_resolve": {},  # filled at runtime with a real token
    # Recent days and a short climatology keep the call small and quick.
    "emem_temperature_series": {"lat": 18.52, "lng": 73.86, "past_days": 10,
                                "forecast_days": 3, "climatology_years": 3},
}

# Calls whose result is over the MCP wire budget, so the slimmer runs. Every
# call above is small, and a small result is the mirror of itself: it never
# reached the code that nulled `facts` and `fact_order` on a recall, or that
# left a 195 KB receipt in a 24 KB answer. A strict client met both on the
# first busy cell it asked about. Run against a local node, set
# EMEM_MCP_RESPONSE_BUDGET_BYTES on that node low (for example 6000) so these
# calls go over it on a near-empty corpus, and pass the same number here as
# EMEM_MCP_BUDGET.
LARGE: dict[str, dict] = {
    "emem_recall": {"place": "Trafalgar Square, London"},
    "emem_ask": {"q": "What is at Trafalgar Square, and what does it look like?"},
}

BUDGET = int(os.environ.get("EMEM_MCP_BUDGET", "24000"))


def _result_bytes(result: dict) -> int:
    """The result as the server sized it: compact JSON, UTF-8."""
    return len(json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode())


def _text_is_json(result: dict) -> bool:
    """A host that cuts the text block leaves JSON that does not parse."""
    for block in result.get("content") or []:
        if block.get("type") == "text":
            try:
                json.loads(block.get("text") or "")
                return True
            except ValueError:
                return False
    return False


def _post(path: str, body: dict, timeout: int = 90):
    req = urllib.request.Request(
        RESPONDER + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"})
    return json.load(patient(req, timeout=timeout))


def _rpc(method: str, params: dict, ep: str = "/mcp"):
    return _post(ep, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def _all_tools(ep: str = "/mcp/full") -> list[dict]:
    """Every tool, following `nextCursor` to the end.

    `tools/list` was one response until the catalog outgrew the 24KB result
    cap and the server started paging it. This script read `result.tools` from
    the first page and stopped, so it saw 27 of 107 tools and 1 of the 11 that
    declare an outputSchema. It printed "1 of 27 tools declare an outputSchema"
    and passed, which reads like good news and was the gate losing 10 of its 11
    subjects. Nothing in the output said coverage had shrunk, because a page is
    a well-formed answer to the question it asked.

    Paging is also why the count is not stable: the page break is a byte
    budget, so the first page holds 27 or 28 tools depending on how long the
    descriptions are that day. A gate whose subject set moves with description
    length is measuring the wrong thing entirely.
    """
    tools: list[dict] = []
    cursor = None
    seen_cursors: set[str] = set()
    while True:
        params = {"tier": "all"} if cursor is None else {"tier": "all", "cursor": cursor}
        r = _rpc("tools/list", params, ep=ep)["result"]
        tools.extend(r.get("tools") or [])
        cursor = r.get("nextCursor")
        if not cursor:
            return tools
        # A server that returns the cursor it was handed would spin here
        # forever. Stop and say so rather than hang a CI job.
        if cursor in seen_cursors:
            raise RuntimeError(f"tools/list repeated cursor {cursor!r}; paging is looping")
        seen_cursors.add(cursor)


def _real_search_id() -> str | None:
    """An id `search` actually returned, so `fetch` is exercised on its
    success path against a live result rather than a hand-written constant.

    A constant here would be the fixture trap this repo keeps finding: it
    would pass while search's id format drifted, and the drift is exactly
    what pairs these two tools.
    """
    try:
        r = _rpc("tools/call", {"name": "search", "arguments": {"query": CELL}})["result"]
        sc = r.get("structuredContent") or {}
        results = sc.get("results") or []
        return results[0].get("id") if results else None
    except Exception:
        return None


def _real_token(tries: int = 3, wait_s: int = 20) -> tuple[str, str] | None:
    """A token that resolves, so echo_verify is exercised on its success path.

    On a fresh node the recall reads Sentinel-2 upstream, and one failed read
    must not look like a schema violation: retry, then let the caller say it
    is a fixture failure.
    """
    for attempt in range(tries):
        try:
            d = _post("/v1/recall", {"cell64": CELL, "bands": ["indices.ndvi"]})
            cid = ((d.get("receipt") or {}).get("fact_cids") or [None])[0]
            val = str((d.get("facts") or [{}])[0].get("value"))
            if cid:
                return (f"emem:fact:{CELL}:{cid}", val)
        except Exception:
            pass
        if attempt + 1 < tries:
            time.sleep(wait_s)
    return None


def _error_text(r: dict) -> str:
    return " ".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))


def _upstream_failed(r: dict) -> bool:
    """An isError result whose cause is the tool's upstream source, not the tool.

    A fresh node reads every source live. On CI that read runs from shared runner
    addresses, which a free upstream tier can throttle for a whole day; the
    server says so with the typed `source_fetch_failed` code.
    """
    return bool(r.get("isError")) and "source_fetch_failed" in _error_text(r)


def _call_with_retry(name: str, args: dict, tries: int = 3, wait_s: int = 20) -> dict:
    """Retry a call only while its upstream source is what fails."""
    r = _rpc("tools/call", {"name": name, "arguments": args})["result"]
    for _ in range(tries - 1):
        if not _upstream_failed(r):
            break
        time.sleep(wait_s)
        r = _rpc("tools/call", {"name": name, "arguments": args})["result"]
    return r


def main() -> int:
    check = "--check" in sys.argv
    try:
        import jsonschema
    except ImportError:
        print("jsonschema not installed; pip install jsonschema")
        return 0 if not check else 2

    try:
        tools = _all_tools()
    except Exception as e:
        print(f"  (skipped: {RESPONDER} unreachable: {e})")
        return 0 if not check else 2

    declaring = {t["name"]: t["outputSchema"] for t in tools if t.get("outputSchema")}
    print(f"{len(declaring)} of {len(tools)} tools declare an outputSchema")

    # The catalog is paged and this script follows the cursor, so a run that
    # somehow sees only a page would otherwise report a clean sweep over a
    # fraction of the surface. Below the smallest page ever observed (27) is
    # not "fewer tools shipped", it is paging broken again.
    if len(tools) < 40:
        problems_early = (f"tools/list returned {len(tools)} tools, which is about one "
                          f"page. Paging is not being followed and this run would "
                          f"check a fraction of the declaring tools.")
        print(f"\nVIOLATIONS:\n  x {problems_early}")
        return 1 if check else 0

    tok = _real_token()
    no_token: list[str] = []
    if tok:
        ARGS["emem_echo_verify"] = {"token": tok[0], "claimed_value": tok[1]}
        ARGS["emem_memory_token_resolve"] = {"token": tok[0]}
    else:
        # Calling them with no token gets a JSON-RPC error that reads as a
        # violation. It is a fixture failure: the schemas went unchecked.
        for name in ("emem_echo_verify", "emem_memory_token_resolve"):
            if name in declaring:
                ARGS.pop(name, None)
                no_token.append(f"{name}: not exercised, because the recall of indices.ndvi at "
                                f"{CELL} gave no fact in 3 tries (an upstream read, not a "
                                f"schema violation); run again")
    sid = _real_search_id()
    if sid:
        ARGS["fetch"] = {"id": sid}
    else:
        # Leaving the empty dict would call fetch with no id, get a typed
        # error, and report a schema violation that is really a fixture
        # failure. Say which it is.
        problems_fetch = ("fetch: search returned no id to dereference, so its "
                          "output schema could not be exercised. That is a "
                          "broken fixture, not a proven violation.")
        print(f"\n  ! {problems_fetch}")
        ARGS.pop("fetch", None)

    problems: list[str] = []
    unchecked: list[str] = []
    # A fixture for a tool that no longer declares a schema is a decision about
    # a file nobody can look at: it stops being exercised and stops being read,
    # and the next person takes its presence as evidence the tool is covered.
    for name in sorted(set(ARGS) - set(declaring)):
        problems.append(f"{name}: has a success-path call in this script but no longer "
                        f"declares an outputSchema; drop the entry or restore the schema")
    for name in sorted(set(LARGE) - set(declaring)):
        problems.append(f"{name}: has an over-budget call in this script but no longer "
                        f"declares an outputSchema")
    cases = [(n, s, ARGS.get(n), "") for n, s in sorted(declaring.items())]
    cases += [(n, declaring[n], a, " [over budget]") for n, a in sorted(LARGE.items())
              if n in declaring]
    problems.extend(no_token)
    for name, schema, args, label in cases:
        if args is None and name in {n.split(":")[0] for n in no_token}:
            continue
        if args is None:
            problems.append(f"{name}: declares a schema but this script has no "
                            f"success-path call for it, so the promise is unverified")
            continue
        try:
            r = _call_with_retry(name, args)
        except Exception as e:
            problems.append(f"{name}{label}: call failed: {str(e)[:80]}")
            continue
        if _upstream_failed(r):
            # Not a schema verdict either way: the success path never ran. Printed, not hidden.
            unchecked.append(f"{name}{label}: its upstream source failed on every try: "
                             f"{_error_text(r)[:200]}")
            continue
        if r.get("isError"):
            problems.append(f"{name}{label}: test call returned isError ({_error_text(r)[:160]}); "
                            f"fix the args in this script so the SUCCESS path is what gets checked")
            continue
        size = _result_bytes(r)
        if size > BUDGET:
            problems.append(f"{name}{label}: result is {size} bytes, over the "
                            f"{BUDGET}-byte MCP wire budget")
        if not _text_is_json(r):
            problems.append(f"{name}{label}: the text block is not whole JSON")
        sc = r.get("structuredContent")
        if sc is None:
            problems.append(f"{name}{label}: declared an outputSchema and returned no "
                            f"structuredContent on a successful call")
            continue
        try:
            jsonschema.validate(sc, schema)
            slim = " slimmed" if "_emem_truncation" in json.dumps(r) else ""
            print(f"  ok   {name}{label} ({len(sc)} keys, {size} bytes{slim})")
        except jsonschema.ValidationError as e:
            where = "/".join(str(p) for p in e.absolute_path)
            problems.append(f"{name}{label}: structuredContent violates its own schema "
                            f"at {where or '(root)'}: {e.message[:90]}")

    if unchecked:
        print("\nNOT CHECKED (the upstream source failed, so the success path never ran):")
        for u in unchecked:
            print(f"  ? {u}")
    # An upstream outage excuses one tool, not the gate: past that, nothing much was checked.
    if len(unchecked) > 1:
        problems.append(f"{len(unchecked)} tools could not be checked because their upstream failed")
    if problems:
        print("\nVIOLATIONS:")
        for p in problems:
            print(f"  x {p}")
        return 1 if check else 0
    print("\nEvery declared outputSchema is honoured on the success path.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
