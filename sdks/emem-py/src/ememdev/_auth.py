"""Which requests carry the account key, and what a refused one says.

Since 1 December 2026, emem.dev needs an emem account for every MCP endpoint
and for most REST routes. A program sends an API key, made at
https://emem.dev/account/connect#keys, as `Authorization: Bearer <key>`.

The key goes only to the emem node the client was made for: the scheme, host
and port of its base URL. A URL on any other origin never gets it, even when
the client is handed one (a result link, a redirect target). On that node the
key goes with every request except one to a route that answers without an
account. `OPEN` lists those routes, as `scripts/emem_auth.py` in the
repository does for emem.dev. When a listed route asks for an account all the
same, the client sends the request once more with the key, so a route that
moves behind the gate keeps working.

This module uses the standard library only, so `ememdev.rlvr` can use it where
httpx is not installed. Nothing here logs or prints a key.
"""

from __future__ import annotations

import os
import urllib.parse
from typing import Any, Optional, Tuple

ENV_VAR = "EMEM_API_KEY"
KEYS_URL = "https://emem.dev/account/connect#keys"

# (methods, route patterns). A pattern that ends in "*" covers every path that
# starts with the text before it; a ":name" segment matches one segment and a
# "*name" segment the rest of the path. "GET" covers HEAD. The website's pages
# and assets are left out: nothing in this package requests them, and a
# request to a route outside this list only carries the key.
OPEN: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    # Discovery.
    ("ANY", ("/.well-known/*",)),
    ("GET", ("/openapi.json", "/openapi.action.json", "/v1/openapi.action.json")),
    ("GET", ("/v1/discover",)),
    ("GET", ("/v1/agent_card", "/v1/a2a/skills", "/extendedAgentCard",
             "/a2a/tasks/.well-known/*", "/agent.json", "/server.json",
             "/agents.json", "/agents.txt", "/mcp.json", "/gemini-extension.json")),
    ("GET", ("/llms.txt", "/llms-full.txt", "/robots.txt", "/sitemap.xml")),
    ("GET", ("/v1/health", "/health", "/live", "/ping", "/a2a/tasks/health", "/metrics")),
    ("GET", ("/v1/errors", "/v1/deprecations", "/v1/schema", "/v1/schemas",
             "/v1/schemas/:name", "/v1/schemas/eudr_dds.json")),
    ("ANY", ("/v1/models", "/v1/chat/completions")),
    # What the node offers and how it is doing.
    ("GET", ("/v1/tools", "/v1/bands", "/v1/algorithms", "/v1/intents")),
    ("GET", ("/v1/agents",)),
    ("GET", ("/v1/worlds", "/v1/worlds/:preset/:file")),
    ("GET", ("/v1/scoreboard",)),
    # Verification.
    ("GET", ("/v1/verifier_spec",)),
    ("GET", ("/v1/log/*",)),
    ("POST", ("/v1/log/witness",)),
    ("GET", ("/v1/rlvr/decks", "/v1/rlvr/tasks", "/v1/rlvr/result/:task_cid/:pk8",
             "/v1/rlvr/trace/:pk8", "/v1/rlvr/transcripts/:handle")),
    ("POST", ("/v1/rlvr/reveal",)),
    ("GET", ("/v1/facts/:cid", "/v1/state/:cid", "/v1/tree/:file_cid",
             "/v1/memory_bundle/:token", "/v1/artifacts/:cid")),
    ("POST", ("/v1/memory_token/resolve", "/v1/memory_token/resolve_many",
              "/v1/raster/resolve", "/v1/cube/resolve", "/v1/raster_bundle/resolve",
              "/v1/trace_resolve")),
    ("POST", ("/v1/verify_receipt", "/v1/trace_verify", "/v1/enroll_verify")),
    ("GET", ("/v1/cells/:cell64/info", "/v1/entity/:id")),
    ("POST", ("/v1/tree/path",)),
    # Pack and share links.
    ("GET", ("/p/:token", "/s/:token")),
    # An RLVR episode's own MCP address. Its unguessable path opens that
    # episode's tools, so a sandbox that runs them holds no account key.
    ("POST", ("/rlvr/e/:id/mcp",)),
)


def resolve_key(api_key: Optional[str]) -> Optional[str]:
    """The key to use: `api_key` when given (an empty string means none),
    else `$EMEM_API_KEY`. Surrounding whitespace is dropped."""
    raw = os.environ.get(ENV_VAR, "") if api_key is None else api_key
    key = str(raw).strip()
    return key or None


def _covers(pattern: str, path: str) -> bool:
    if pattern.endswith("*"):
        return path.startswith(pattern[:-1])
    want, have = pattern.split("/"), path.split("/")
    for i, seg in enumerate(want):
        if seg.startswith("*"):
            return len(have) > i and have[i] != ""
        if i >= len(have):
            return False
        if seg.startswith(":"):
            if not have[i]:
                return False
        elif seg != have[i]:
            return False
    return len(have) == len(want)


def is_open(path: str, method: str = "GET") -> bool:
    """Whether `method path` answers without an account on emem.dev."""
    m = method.upper()
    for methods, patterns in OPEN:
        if methods == "GET" and m not in ("GET", "HEAD"):
            continue
        if methods == "POST" and m != "POST":
            continue
        if any(_covers(p, path) for p in patterns):
            return True
    return False


def _origin(url: str) -> Optional[Tuple[str, str, int]]:
    u = urllib.parse.urlsplit(url)
    scheme = (u.scheme or "").lower()
    if scheme not in ("http", "https") or not u.hostname:
        return None
    try:
        port = u.port or (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return scheme, u.hostname.lower(), port


def route(url: str, base_url: str) -> Optional[str]:
    """The route `url` names on the node at `base_url`, or None when `url`
    is on another origin (or outside the base URL's path)."""
    here, base = _origin(url), _origin(base_url)
    if here is None or base is None or here != base:
        return None
    path = urllib.parse.urlsplit(url).path or "/"
    prefix = urllib.parse.urlsplit(base_url).path.rstrip("/")
    if prefix:
        if path != prefix and not path.startswith(prefix + "/"):
            return None
        path = path[len(prefix):] or "/"
    return path


def wants_key(url: str, base_url: str, method: str = "GET") -> bool:
    """Whether a request to `url` should carry the key of a client made for
    `base_url`: on that node, to a route that is not open."""
    r = route(url, base_url)
    return r is not None and not is_open(r, method)


def may_retry_with_key(url: str, base_url: str, status: int) -> bool:
    """Whether a 401 from an open-listed route on the client's own node
    should be sent once more with the key."""
    return status == 401 and route(url, base_url) is not None


def _code(body: Any) -> str:
    if isinstance(body, dict):
        for k in ("code", "error"):
            v = body.get(k)
            if isinstance(v, str) and v:
                return v
        details = body.get("details")
        if isinstance(details, dict) and isinstance(details.get("code"), str):
            return details["code"]
    return ""


def is_auth_refusal(status: int, body: Any) -> bool:
    """A refusal about the credential: any 401, or a 403 for a missing scope."""
    return status == 401 or (status == 403 and _code(body) == "insufficient_scope")


def refusal_message(status: int, url: str, body: Any, key_sent: bool) -> str:
    """What to tell the caller about a 401 or a scope 403. Names where keys
    are made; never includes the key."""
    keys = body.get("api_keys") if isinstance(body, dict) else None
    if not (isinstance(keys, str) and keys.startswith(("https://", "http://"))):
        keys = KEYS_URL
    code = _code(body) or ("sign_in_required" if status == 401 else "forbidden")
    if status == 403:
        return (
            f"{url} answered {status} {code}: the API key may not make this call. "
            f"Make a key with the scope it needs at {keys}."
        )
    if key_sent:
        return (
            f"{url} answered {status} {code}: the API key was not accepted. It may be "
            f"revoked, expired or mistyped. Make a new one at {keys}."
        )
    return (
        f"{url} answered {status} {code}: this call needs an emem account. Make an API "
        f"key at {keys}, then set {ENV_VAR} or pass api_key=..."
    )
