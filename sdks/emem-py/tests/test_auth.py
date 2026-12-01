"""The account key: sent to the client's own node, never to another origin,
and a refusal that says where keys are made.

Two fake servers on loopback stand in for an emem node and a third party.
Each records the Authorization header of every request it gets.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from ememdev import _auth
from ememdev.client import AsyncClient, Client, EmemAuthError, EmemHTTPError

# Fixtures, built from parts so that no key-shaped literal sits in the tree.
GOOD = "emk" + "_test_good_0123456789"
BAD = "emk" + "_test_revoked_0123456789"

SIGN_IN = {
    "schema": "emem.error.v1",
    "error": "sign_in_required",
    "code": "sign_in_required",
    "message": "This call reads emem's memory, and on this node that needs an emem account.",
    "api_keys": "https://emem.dev/account/connect#keys",
}


class _Node:
    """A fake node. /v1/recall needs the good key; /v1/facts/<cid> is open;
    /v1/bands is on the open list but asks for an account all the same, as a
    route that moved behind the gate would."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str, str | None]] = []
        self.redirect_to: str | None = None
        node = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                pass

            def _answer(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                auth = self.headers.get("authorization")
                node.seen.append((self.command, self.path, auth))
                path = self.path.split("?", 1)[0]
                if path == "/v1/redirect" and node.redirect_to:
                    self.send_response(302)
                    self.send_header("location", node.redirect_to)
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                needs = path in ("/v1/recall", "/v1/bands", "/mcp")
                if needs and auth != f"Bearer {GOOD}":
                    status, body = 401, dict(SIGN_IN)
                else:
                    status, body = 200, {"ok": True, "path": path}
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = _answer
            do_POST = _answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def auths(self) -> list[str | None]:
        return [a for _, _, a in self.seen]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def node():
    n = _Node()
    yield n
    n.close()


@pytest.fixture
def other():
    n = _Node()
    yield n
    n.close()


@pytest.fixture(autouse=True)
def no_env_key(monkeypatch):
    monkeypatch.delenv("EMEM_API_KEY", raising=False)


def test_the_key_goes_to_the_base_host(node):
    with Client(base_url=node.url, api_key=GOOD) as c:
        assert c.recall("defi.zb592.nUkO.zEzE")["ok"] is True
    assert node.auths() == [f"Bearer {GOOD}"]


def test_the_key_comes_from_the_environment(node, monkeypatch):
    monkeypatch.setenv("EMEM_API_KEY", f"  {GOOD}\n")
    with Client(base_url=node.url) as c:
        c.recall("defi.zb592.nUkO.zEzE")
    assert node.auths() == [f"Bearer {GOOD}"]


def test_an_empty_api_key_sends_none(node, monkeypatch):
    monkeypatch.setenv("EMEM_API_KEY", GOOD)
    with Client(base_url=node.url, api_key="") as c, pytest.raises(EmemAuthError):
        c.recall("defi.zb592.nUkO.zEzE")
    assert node.auths() == [None]


def test_an_open_route_gets_no_key(node):
    with Client(base_url=node.url, api_key=GOOD) as c:
        c.fact_by_cid("bafyexample")
    assert node.seen == [("GET", "/v1/facts/bafyexample", None)]


def test_an_open_route_that_asks_for_an_account_is_sent_once_more_with_the_key(node):
    with Client(base_url=node.url, api_key=GOOD) as c:
        assert c.bands()["ok"] is True
    assert node.auths() == [None, f"Bearer {GOOD}"]


def test_the_key_never_goes_to_another_host(node, other):
    with Client(base_url=node.url, api_key=GOOD) as c:
        # The client's own transport, pointed at another origin: what a
        # result link or a redirect target would reach.
        r = c._http.post(f"{other.url}/v1/recall", json={"cell": "x"})
        assert r.status_code == 401
        r = c._http.get(f"{other.url}/v1/bands")
        assert r.status_code == 401
    assert other.auths() == [None, None]
    assert node.seen == []


def test_a_missing_key_raises_a_clear_error(node):
    with Client(base_url=node.url) as c, pytest.raises(EmemAuthError) as e:
        c.recall("defi.zb592.nUkO.zEzE")
    err = e.value
    assert isinstance(err, EmemHTTPError)
    assert err.status_code == 401 and err.key_sent is False
    assert err.body["code"] == "sign_in_required"
    assert "https://emem.dev/account/connect#keys" in str(err)
    assert "EMEM_API_KEY" in str(err)


def test_a_refused_key_raises_without_printing_it(node):
    with Client(base_url=node.url, api_key=BAD) as c, pytest.raises(EmemAuthError) as e:
        c.recall("defi.zb592.nUkO.zEzE")
    assert e.value.key_sent is True
    assert "https://emem.dev/account/connect#keys" in str(e.value)
    assert BAD not in str(e.value) and BAD not in repr(e.value)
    assert BAD not in repr(c)


def test_another_error_stays_an_http_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"code": "not_found"})

    with Client(base_url="https://emem.dev", api_key=GOOD, transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(EmemHTTPError) as e:
            c.recall("defi.zb592.nUkO.zEzE")
    assert e.value.status_code == 404 and not isinstance(e.value, EmemAuthError)


def test_the_async_client_sends_the_key_to_the_base_host_only(node, other):
    async def run() -> None:
        async with AsyncClient(base_url=node.url, api_key=GOOD) as c:
            await c.recall("defi.zb592.nUkO.zEzE")
            await c._http.post(f"{other.url}/v1/recall", json={})
            with pytest.raises(EmemAuthError):
                async with AsyncClient(base_url=node.url, api_key=BAD) as bad:
                    await bad.recall("defi.zb592.nUkO.zEzE")

    asyncio.run(run())
    assert node.auths() == [f"Bearer {GOOD}", f"Bearer {BAD}"]
    assert other.auths() == [None]


def test_the_write_command_sends_the_key_to_its_base_url(node, monkeypatch):
    from ememdev.__main__ import _post_memory_create

    monkeypatch.setenv("EMEM_API_KEY", BAD)
    with pytest.raises(SystemExit) as e:
        _post_memory_create(node.url, "/memories/by_attester/x/n.md", "hi", "resource", {})
    assert "https://emem.dev/account/connect#keys" in str(e.value)
    assert BAD not in str(e.value)
    assert node.seen == [("POST", "/mcp", f"Bearer {BAD}")]


@pytest.mark.parametrize(
    "url, base, method, want",
    [
        ("https://emem.dev/v1/recall", "https://emem.dev", "POST", True),
        ("https://emem.dev/mcp", "https://emem.dev", "POST", True),
        ("https://emem.dev:443/v1/recall", "https://emem.dev", "POST", True),
        ("https://EMEM.dev/v1/locate", "https://emem.dev/", "POST", True),
        ("https://emem.dev/v1/log/sth", "https://emem.dev", "GET", False),
        ("https://emem.dev/v1/facts/abc", "https://emem.dev", "GET", False),
        ("https://emem.dev/v1/facts", "https://emem.dev", "GET", True),
        ("https://emem.dev/v1/verify_receipt", "https://emem.dev", "POST", False),
        ("https://emem.dev/v1/rlvr/trace/abcd1234", "https://emem.dev", "GET", False),
        ("https://emem.dev/v1/rlvr/commit", "https://emem.dev", "POST", True),
        ("https://emem.dev/v1/rlvr/episodes/ep1", "https://emem.dev", "GET", True),
        ("https://emem.dev/rlvr/e/ep1/mcp", "https://emem.dev", "POST", False),
        # Another origin: another host, scheme or port.
        ("https://example.com/v1/recall", "https://emem.dev", "POST", False),
        ("https://emem.dev.example.com/v1/recall", "https://emem.dev", "POST", False),
        ("https://www.emem.dev/v1/recall", "https://emem.dev", "POST", False),
        ("http://emem.dev/v1/recall", "https://emem.dev", "POST", False),
        ("https://emem.dev:8443/v1/recall", "https://emem.dev", "POST", False),
        # A base URL with a path: only routes under it.
        ("https://node.example/emem/v1/recall", "https://node.example/emem", "POST", True),
        ("https://node.example/emem/v1/log/sth", "https://node.example/emem", "GET", False),
        ("https://node.example/other/v1/recall", "https://node.example/emem", "POST", False),
    ],
)
def test_wants_key(url, base, method, want):
    assert _auth.wants_key(url, base, method) is want


def test_resolve_key(monkeypatch):
    monkeypatch.setenv("EMEM_API_KEY", " emk_env ")
    assert _auth.resolve_key(None) == "emk_env"
    assert _auth.resolve_key("emk_arg") == "emk_arg"
    assert _auth.resolve_key("") is None
    monkeypatch.delenv("EMEM_API_KEY")
    assert _auth.resolve_key(None) is None


def test_mock_transport_sees_the_header_only_on_gated_routes():
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        return httpx.Response(200, json={})

    with Client(base_url="https://emem.dev", api_key=GOOD, transport=httpx.MockTransport(handler)) as c:
        c.locate("Pune")
        c.discover()
        c.memory_token_resolve("emem:fact:abc")
    assert seen == [
        ("/v1/locate", f"Bearer {GOOD}"),
        ("/v1/discover", None),
        ("/v1/memory_token/resolve", None),
    ]


# The RLVR helpers' standard-library transport follows the same rule.


def test_rlvr_http_sends_the_key_to_the_base_host_only(node, other):
    from ememdev.rlvr._http import Http, RlvrHTTPError

    h = Http(base_url=node.url, api_key=GOOD)
    assert h.post_json("/v1/recall", {"cell": "x"}, auth=False)["ok"] is True
    assert h.get_json("/v1/facts/abc")["ok"] is True
    assert h.get_json("/v1/bands")["ok"] is True  # open-listed, asks anyway: sent again with the key
    with pytest.raises(RlvrHTTPError):
        h.request("GET", f"{other.url}/v1/recall")
    assert node.auths() == [f"Bearer {GOOD}", None, None, f"Bearer {GOOD}"]
    assert other.auths() == [None]
    assert GOOD not in repr(h)


def test_rlvr_http_does_not_carry_the_key_across_a_redirect(node, other):
    from ememdev.rlvr._http import Http, RlvrHTTPError

    node.redirect_to = f"{other.url}/v1/recall"
    with pytest.raises(RlvrHTTPError):
        Http(base_url=node.url, api_key=GOOD, retries=0).get_json("/v1/redirect")
    assert node.seen == [("GET", "/v1/redirect", f"Bearer {GOOD}")]
    assert other.seen == [("GET", "/v1/recall", None)]


def test_rlvr_http_names_where_keys_are_made(node):
    from ememdev.rlvr._http import Http, RlvrHTTPError

    with pytest.raises(RlvrHTTPError) as e:
        Http(base_url=node.url, api_key=None).post_json("/v1/recall", {}, auth=False)
    assert (e.value.status, e.value.code) == (401, "sign_in_required")
    assert "https://emem.dev/account/connect#keys" in str(e.value)
    with pytest.raises(RlvrHTTPError) as e:
        Http(base_url=node.url, api_key=BAD).post_json("/v1/recall", {})
    assert e.value.code == "sign_in_required" and BAD not in str(e.value)
    assert "not accepted" in e.value.message
    with pytest.raises(RlvrHTTPError) as e:
        Http(base_url=node.url, api_key="").post_json("/v1/rlvr/commit", {})
    assert e.value.code == "sign_in_required" and "account/connect#keys" in e.value.message
    assert node.auths() == [None, f"Bearer {BAD}"]
