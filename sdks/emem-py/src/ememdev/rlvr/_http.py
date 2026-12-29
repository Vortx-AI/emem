"""A small HTTP transport for the RLVR routes, on the standard library only.

The training and evaluation helpers (`env`, `export`, `evals`) use it so
that a lab can run them where httpx is not installed. It retries what the
server says to retry (429 and 503, honouring Retry-After) with capped
exponential backoff, and turns every refusal into an `RlvrHTTPError` that
carries the server's error code (`episode_cap_day`, `sign_in_required`, ...).

The account key follows the client's rule (`ememdev._auth`): it goes to the
base URL's origin only, on every route there except the open ones, and a
refusal of it names https://emem.dev/account/connect#keys.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .. import _auth

DEFAULT_BASE_URL = "https://emem.dev"

# A 429 with one of these codes is a cap for the rest of the UTC day or the
# month: retrying inside the run cannot pass it. `over_plan` carries a
# Retry-After that runs to the first of the next month.
NOT_RETRYABLE_429 = frozenset({"episode_cap_day", "episode_over_plan", "over_plan"})


class RlvrHTTPError(Exception):
    """A refusal from the server: its HTTP status, the error code it named
    (from `details.code`, else the message's `code:` prefix) and its body."""

    def __init__(self, status: int, code: str, message: str, url: str, body: Any = None) -> None:
        super().__init__(f"{status} {code}: {message} ({url})")
        self.status = status
        self.code = code
        self.message = message
        self.url = url
        self.body = body


class McpToolError(Exception):
    """An episode tool answered `isError`: its code (`episode_*`) and message."""

    def __init__(self, tool: str, code: str, message: str) -> None:
        super().__init__(f"{tool}: {code}: {message}")
        self.tool = tool
        self.code = code
        self.message = message


@dataclass
class Response:
    status: int
    headers: Dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


def _error_code(status: int, body: Any) -> Tuple[str, str]:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        # A JSON-RPC error, as an episode's MCP address answers for an
        # unknown episode: {"error": {"code": -32001, "message": "episode_unknown: ..."}}.
        err = body["error"]
        message = str(err.get("message") or "")
        head, sep, _ = message.partition(":")
        if sep and head and " " not in head:
            return head, message
        return f"jsonrpc_{err.get('code')}", message
    if isinstance(body, dict):
        details = body.get("details")
        message = str(body.get("message") or body.get("error") or "")
        if isinstance(details, dict) and isinstance(details.get("code"), str):
            return details["code"], message
        head, sep, _ = message.partition(":")
        if sep and head and " " not in head:
            return head, message
        if isinstance(body.get("code"), str):
            return body["code"], message
        return f"http_{status}", message
    return f"http_{status}", str(body or "")[:500]


@dataclass
class Http:
    """Where the server is and how to reach it.

    `api_key` (default `$EMEM_API_KEY`; None or "" for none) is sent as
    `Authorization: Bearer` to the base URL's origin only, on every route
    there that is not open to all (`ememdev._auth.OPEN`). A route called with
    `auth=True` (opening and closing an episode, a commit) fails before any
    request when there is no key. `sleep` and `rng` are there so tests run
    without waiting."""

    base_url: str = field(default_factory=lambda: os.environ.get("EMEM_BASE_URL", DEFAULT_BASE_URL))
    api_key: Optional[str] = field(default_factory=lambda: _auth.resolve_key(None), repr=False)
    timeout: float = 120.0
    retries: int = 4
    backoff_s: float = 2.0
    max_backoff_s: float = 120.0
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    user_agent: str = "ememdev-rlvr"
    waited_s: float = 0.0

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        if self.api_key is not None:
            self.api_key = _auth.resolve_key(self.api_key)

    def url(self, path: str, params: Optional[Mapping[str, Any]] = None) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            u = path
        else:
            u = self.base_url + (path if path.startswith("/") else "/" + path)
        if params:
            q = {k: v for k, v in params.items() if v is not None}
            if q:
                u += ("&" if "?" in u else "?") + urllib.parse.urlencode(q)
        return u

    def backoff(self, attempt: int, retry_after: Optional[str]) -> float:
        if retry_after:
            try:
                return min(self.max_backoff_s, max(0.0, float(retry_after)))
            except ValueError:
                pass
        base = min(self.max_backoff_s, self.backoff_s * (2 ** attempt))
        return base * (0.5 + 0.5 * self.rng.random())

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Any = None,
        auth: bool = False,
        accept: str = "application/json",
        retry_network: Optional[bool] = None,
    ) -> Response:
        """One request, retried on 429 (except a daily or monthly cap), 502,
        503 and 504. A network error is retried for a GET, and for a POST only
        when `retry_network` is set (the caller knows a repeat is harmless).
        An open route that answers 401 is sent once more with the key."""
        url = self.url(path, params)
        data = None
        headers = {"accept": accept, "user-agent": self.user_agent}
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["content-type"] = "application/json"
        own = _auth.route(url, self.base_url) is not None
        if auth and own and not self.api_key:
            raise RlvrHTTPError(
                401,
                "sign_in_required",
                "this route needs an account key with the publish scope: set EMEM_API_KEY "
                f"or pass api_key. Make one at {_auth.KEYS_URL}",
                url,
            )
        send_key = bool(self.api_key) and own and (auth or _auth.wants_key(url, self.base_url, method))
        if retry_network is None:
            retry_network = method == "GET"
        attempt = 0
        while True:
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            if send_key:
                # Unredirected: urllib copies ordinary headers to a redirect's
                # target, which may be another host.
                req.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
            except urllib.error.HTTPError as e:
                raw = e.read()
                try:
                    parsed: Any = json.loads(raw.decode("utf-8"))
                except ValueError:
                    parsed = raw.decode("utf-8", "replace")
                code, message = _error_code(e.code, parsed)
                if self.api_key and not send_key and _auth.may_retry_with_key(url, self.base_url, e.code):
                    send_key = True
                    continue
                if own and _auth.is_auth_refusal(e.code, parsed):
                    message = _auth.refusal_message(e.code, url, parsed, send_key)
                retryable = e.code in (502, 503, 504) or (e.code == 429 and code not in NOT_RETRYABLE_429)
                if retryable and attempt < self.retries:
                    wait = self.backoff(attempt, e.headers.get("retry-after") if e.headers else None)
                    self.waited_s += wait
                    self.sleep(wait)
                    attempt += 1
                    continue
                raise RlvrHTTPError(e.code, code, message, url, parsed) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if retry_network and attempt < self.retries:
                    wait = self.backoff(attempt, None)
                    self.waited_s += wait
                    self.sleep(wait)
                    attempt += 1
                    continue
                raise RlvrHTTPError(0, "network", str(getattr(e, "reason", e)), url) from None

    def get_json(self, path: str, params: Optional[Mapping[str, Any]] = None) -> Any:
        return self.request("GET", path, params=params).json()

    def post_json(self, path: str, body: Any, *, auth: bool = True, retry_network: bool = False) -> Any:
        return self.request("POST", path, body=body, auth=auth, retry_network=retry_network).json()

    def get_jsonl(self, path: str, params: Optional[Mapping[str, Any]] = None) -> Tuple[List[Any], Dict[str, str]]:
        r = self.request("GET", path, params=params, accept="application/x-ndjson")
        lines = [json.loads(x) for x in r.body.decode("utf-8").splitlines() if x.strip()]
        return lines, r.headers

    def mcp(self, path: str, method: str, params: Any = None, *, rid: int = 1, retry_network: bool = False) -> Any:
        """One JSON-RPC request to an MCP endpoint; its `result`."""
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        reply = self.request("POST", path, body=msg, retry_network=retry_network).json()
        if isinstance(reply.get("error"), dict):
            code, message = _error_code(200, reply)
            raise RlvrHTTPError(200, code, message, self.url(path), reply)
        return reply.get("result")

    def call_tool(self, path: str, name: str, arguments: Mapping[str, Any], *, retry_network: bool = False) -> Any:
        """Call one MCP tool; its `structuredContent`. Raises McpToolError when
        the tool answers isError."""
        result = self.mcp(path, "tools/call", {"name": name, "arguments": dict(arguments)}, retry_network=retry_network)
        content = (result or {}).get("structuredContent")
        if content is None:
            text = next((c.get("text") for c in (result or {}).get("content", []) if c.get("type") == "text"), None)
            try:
                content = json.loads(text) if text else {}
            except ValueError:
                content = {"text": text}
        if (result or {}).get("isError"):
            raise McpToolError(name, str(content.get("code", "error")), str(content.get("message", "")))
        return content
