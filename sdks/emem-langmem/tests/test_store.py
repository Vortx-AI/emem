"""Smoke tests for EmemStore: pure shape tests using respx for the
HTTP boundary. No live emem responder needed."""

import asyncio
import base64
import json

import httpx
import pytest
import respx

from emem_langmem import EmemAttestationError, EmemSigner, EmemStore, EmemStoreError
from emem_langmem.signing import BASE_ABSENT, attester_preimage_v2, body_hash
from emem_langmem.store import _key_to_path, _decode_value, _encode_value

# Fixed, throwaway seed so the derived namespace is stable. Test-only.
_SEED = bytes(range(32))
_SIGNER = EmemSigner(_SEED)


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": {"ok": True}}},
    )


def _capture_into(box: dict):
    def _fn(request: httpx.Request) -> httpx.Response:
        box["body"] = json.loads(request.content)
        return _ok(request)

    return _fn


def _args_of(box: dict) -> dict:
    return box["body"]["params"]["arguments"]


def test_path_mapping_bare_string():
    assert _key_to_path("hello") == "/memories/hello"
    assert _key_to_path("/memories/abs/path.txt") == "/memories/abs/path.txt"


def test_path_mapping_namespace_tuple():
    assert _key_to_path((["user", "u1"], "note")) == "/memories/user/u1/note"


def test_path_mapping_string_namespace_tuple():
    """A plain string namespace is one segment, as the README shows."""
    assert _key_to_path(("notes", "harvest")) == "/memories/notes/harvest"
    assert _key_to_path(("ns", "key"), _SIGNER.namespace_root) == (
        f"{_SIGNER.namespace_root}/ns/key"
    )
    assert _key_to_path((("prefs",), "tone")) == "/memories/prefs/tone"


def test_path_mapping_rejects_other_shapes():
    with pytest.raises(TypeError):
        _key_to_path(("a", "b", "c"))
    with pytest.raises(TypeError):
        _key_to_path(42)


def test_path_mapping_under_an_attester_root():
    """The namespace mapping is preserved, just re-rooted."""
    root = _SIGNER.namespace_root
    assert _key_to_path("hello", root) == f"{root}/hello"
    assert _key_to_path((["user", "u1"], "note"), root) == f"{root}/user/u1/note"
    # An absolute key stays an escape hatch out of the root.
    assert _key_to_path("/memories/elsewhere.txt", root) == "/memories/elsewhere.txt"


def test_value_round_trip_text():
    encoded = _encode_value(b"hello world")
    assert encoded == "hello world"
    assert _decode_value(encoded) == b"hello world"


@pytest.mark.parametrize(
    "raw",
    [
        bytes(range(256)),
        b"\xff",
        # Text that begins like a wrapped value must come back as itself.
        b"data:application/octet-stream;base64,aGk=",
        b"data:application/octet-stream;base64,",
    ],
)
def test_value_round_trip_binary(raw):
    encoded = _encode_value(raw)
    assert encoded.startswith("data:application/octet-stream;base64,")
    assert _decode_value(encoded) == raw


def test_text_that_only_begins_like_a_wrapped_value_stays_text():
    text = "data:application/octet-stream;base64,not base64!"
    assert _decode_value(text) == text.encode()


def test_bare_base64_of_an_older_release_stays_text():
    assert _decode_value("/wD+") == b"/wD+"


def _large_note(body: bytes, mirror: bool = False, **more) -> httpx.Response:
    from blake3 import blake3

    from emem_langmem.signing import b32_nopad_lc

    view = {
        "kind": "file",
        "path": "/memories/a b",
        "file_cid": b32_nopad_lc(blake3(body).digest()[:16]),
        "content": None,
        "_emem_truncation": {
            "omitted_fields": [{"field": "content", "stub": {"_omitted": True}}]
        },
        **more,
    }
    result = {"content": [{"type": "text", "text": json.dumps(view)}]}
    if mirror:  # the structured copy leaves an omitted key out
        result["structuredContent"] = {k: v for k, v in view.items() if v is not None}
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": "x", "result": result})


@pytest.mark.parametrize("mirror", [False, True])
@respx.mock
def test_mget_reads_a_note_too_large_for_one_reply(mirror):
    """It answered None, which says that the key does not exist."""
    body = b"line\r\n" * 9000
    respx.post("https://emem.dev/mcp").mock(return_value=_large_note(body, mirror))
    get = respx.get("https://emem.dev/memories/a%20b").mock(
        return_value=httpx.Response(200, content=body)
    )
    store = EmemStore(base_url="https://emem.dev", api_key="emk_test")
    assert store.mget(["a b"]) == [body]
    assert get.calls[0].request.headers["authorization"] == "Bearer emk_test"


def _private_note(body: bytes, text) -> httpx.Response:
    """A private note: `text` is the text block's `content`; the copy has none."""
    from blake3 import blake3

    from emem_langmem.signing import b32_nopad_lc

    uri = "emem-account://notes/memories/a b"
    copy = {
        "path": "/memories/a b",
        "file_cid": b32_nopad_lc(blake3(body).digest()[:16]),
        "visibility": "private",
        "_emem_truncation": {"resource": {"method": "resources/read", "params": {"uri": uri}}},
    }
    block = {**copy, "content": text} if text is not None else copy
    if text is not None:
        block = {k: v for k, v in block.items() if k != "_emem_truncation"}
    result = {"content": [{"type": "text", "text": json.dumps(block)}], "structuredContent": copy}
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": "x", "result": result})


def _private_server(body: bytes, once: bool, sent: bytes):
    seen = []

    def _answer(request: httpx.Request):
        call = json.loads(request.content)
        seen.append(call["method"])
        if call["method"] == "tools/call":
            return _private_note(body, body.decode() if once else None)
        assert call["params"] == {"uri": "emem-account://notes/memories/a b"}
        contents = [{"uri": call["params"]["uri"], "text": sent.decode()}]
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": "x", "result": {"contents": contents}}
        )

    respx.post("https://emem.dev/mcp").mock(side_effect=_answer)
    return seen


@pytest.mark.parametrize("once", [True, False])
@pytest.mark.parametrize("use_async", [False, True])
@respx.mock
def test_mget_reads_a_long_private_note(once, use_async):
    """It is at no public address: the text block has it, or resources/read."""
    body = b"line\r\n" * (2500 if once else 9000)
    seen = _private_server(body, once, body)
    store = EmemStore(base_url="https://emem.dev", api_key="emk_test")
    got = asyncio.run(store.amget(["a b"])) if use_async else store.mget(["a b"])
    assert got == [body]
    assert seen == ["tools/call"] + ([] if once else ["resources/read"])


@respx.mock
def test_mget_refuses_a_private_text_that_does_not_match_its_cid():
    body = b"line\r\n" * 9000
    _private_server(body, False, body + b"x")
    store = EmemStore(base_url="https://emem.dev", api_key="emk_test")
    with pytest.raises(EmemStoreError, match="do not hash"):
        store.mget(["a b"])


@respx.mock
def test_mget_refuses_large_bytes_that_do_not_match_their_cid():
    respx.post("https://emem.dev/mcp").mock(return_value=_large_note(b"x" * 30000))
    respx.get("https://emem.dev/memories/a%20b").mock(
        return_value=httpx.Response(200, content=b"y" * 30000)
    )
    with pytest.raises(EmemStoreError, match="do not hash"):
        EmemStore(base_url="https://emem.dev", api_key="").mget(["a b"])


@respx.mock
def test_mget_does_not_call_a_sealed_note_missing():
    respx.post("https://emem.dev/mcp").mock(return_value=_large_note(b"", sealed=True))
    with pytest.raises(EmemStoreError, match="sealed"):
        EmemStore(base_url="https://emem.dev", api_key="").mget(["a b"])


def test_the_async_client_is_closed_in_and_after_a_loop():
    def store():
        s = EmemStore(base_url="http://127.0.0.1:9", api_key="")
        s._async_client = httpx.AsyncClient()
        return s

    async def inside():
        async with store() as s:
            pass
        return s

    for s in (asyncio.run(inside()), store()):
        s.close()
        assert s._async_client.is_closed and s._client.is_closed


@respx.mock
def test_amget_reads_a_note_too_large_for_one_reply():
    import asyncio

    body = b"\xc3\xa9" * 20000
    respx.post("https://emem.dev/mcp").mock(return_value=_large_note(body))
    respx.get("https://emem.dev/memories/a%20b").mock(
        return_value=httpx.Response(200, content=body)
    )
    store = EmemStore(base_url="https://emem.dev", api_key="")
    assert asyncio.run(store.amget(["a b"])) == [body]


@respx.mock
def test_mget_round_trip():
    respx.post("https://emem.dev/mcp").mock(
        return_value=httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": "x",
                "result": {
                    "structuredContent": {"content": "remembered"},
                },
            },
        )
    )
    store = EmemStore(base_url="https://emem.dev")
    out = store.mget(["my-note"])
    assert out == [b"remembered"]


@respx.mock
def test_mset_dispatches_emem_memory_create():
    captured = {}

    def _capture(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": {"ok": True}}},
        )

    respx.post("https://emem.dev/mcp").mock(side_effect=_capture)
    store = EmemStore(base_url="https://emem.dev")
    store.mset([("my-note", b"hello")])

    assert captured["body"]["method"] == "tools/call"
    # Canonical name. The bare `memory_create` still dispatches server-side
    # until 3.0, but this SDK should send the name that outlives the alias.
    assert captured["body"]["params"]["name"] == "emem_memory_create"
    assert captured["body"]["params"]["arguments"]["path"] == "/memories/my-note"
    assert captured["body"]["params"]["arguments"]["file_text"] == "hello"
    assert captured["body"]["params"]["arguments"]["kind"] == "resource"


@respx.mock
def test_mdelete_dispatches_emem_memory_delete():
    captured = {}

    def _capture(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": {"ok": True}}},
        )

    respx.post("https://emem.dev/mcp").mock(side_effect=_capture)
    store = EmemStore(base_url="https://emem.dev")
    store.mdelete(["my-note"])

    assert captured["body"]["params"]["name"] == "emem_memory_delete"
    assert captured["body"]["params"]["arguments"]["path"] == "/memories/my-note"


# ---------- signed writes ----------


def _verify_block(
    block: dict, verb: str, path: str, body: bytes, base: str = BASE_ABSENT
) -> None:
    """Check an attester block the way the responder does: v2 only."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    def _b32d(s: str) -> bytes:
        return base64.b32decode(s.upper() + "=" * (-len(s) % 8))

    Ed25519PublicKey.from_public_bytes(_b32d(block["pubkey_b32"])).verify(
        _b32d(block["sig_b32"]), attester_preimage_v2(verb, path, body_hash(body), base)
    )


@respx.mock
def test_mset_over_an_existing_note_signs_its_file_cid_as_base():
    """The responder refuses v1 on every verb, and a v2 create must name
    the file_cid it replaces, or `absent` for a new note."""
    captured = {}
    cid = "3aytp566f6s4nvb64ex2pn5o5i"

    def _fn(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["params"]["name"] == "emem_memory_view":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": {"file_cid": cid}}},
            )
        captured["body"] = body
        return _ok(request)

    respx.post("https://emem.dev/mcp").mock(side_effect=_fn)
    EmemStore(base_url="https://emem.dev", signing_key=_SEED).mset([("my-note", b"v2")])
    args = _args_of(captured)
    _verify_block(args["attester"], "create", args["path"], b"v2", base=cid)


@respx.mock
def test_mset_of_a_new_note_signs_absent():
    captured = {}

    def _fn(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["params"]["name"] == "emem_memory_view":
            return _refusal("cid_not_found: no memory at that path")
        captured["body"] = body
        return _ok(request)

    respx.post("https://emem.dev/mcp").mock(side_effect=_fn)
    EmemStore(base_url="https://emem.dev", signing_key=_SEED).mset([("new", b"x")])
    args = _args_of(captured)
    _verify_block(args["attester"], "create", args["path"], b"x")


def test_signing_key_reroots_the_store():
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert store.root == _SIGNER.namespace_root
    assert store.root.startswith("/memories/by_attester/")
    assert store.signer.pubkey_b32 == _SIGNER.pubkey_b32
    # A ready-made signer is accepted too.
    assert EmemStore(signing_key=_SIGNER).root == _SIGNER.namespace_root
    # No key keeps the old open root.
    assert EmemStore(base_url="https://emem.dev").root == "/memories"


@respx.mock
def test_mset_signs_and_lands_in_the_owner_namespace():
    captured = {}
    respx.post("https://emem.dev/mcp").mock(side_effect=_capture_into(captured))
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    store.mset([("my-note", b"hello")])

    args = _args_of(captured)
    assert args["path"] == f"{_SIGNER.namespace_root}/my-note"
    assert args["file_text"] == "hello"
    assert args["attester"]["pubkey_b32"] == _SIGNER.pubkey_b32
    # The path segment must match the signing key or the responder 403s.
    assert args["path"].split("/")[3] == _SIGNER.pubkey_short
    _verify_block(args["attester"], "create", args["path"], b"hello")


@respx.mock
def test_mset_signs_the_encoded_file_text_not_the_raw_value():
    """Binary values are base64-wrapped into `file_text`, and the
    responder hashes `file_text.as_bytes()`. Signing the pre-encoding
    bytes would 401 on every binary write."""
    captured = {}
    respx.post("https://emem.dev/mcp").mock(side_effect=_capture_into(captured))
    raw = bytes(range(256))  # not valid UTF-8, so it gets base64-wrapped
    EmemStore(base_url="https://emem.dev", signing_key=_SEED).mset([("blob", raw)])

    args = _args_of(captured)
    assert args["file_text"] == (
        "data:application/octet-stream;base64," + base64.b64encode(raw).decode()
    )
    _verify_block(args["attester"], "create", args["path"], args["file_text"].encode("utf-8"))


@respx.mock
def test_mdelete_signs_v2_against_the_current_file_cid():
    """A delete is refused under v1, so the store reads the note's file_cid
    and signs it as the v2 base."""
    captured = {}
    cid = "3aytp566f6s4nvb64ex2pn5o5i"

    def _fn(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["params"]["name"] == "emem_memory_view":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": {"file_cid": cid}}},
            )
        captured["body"] = body
        return _ok(request)

    respx.post("https://emem.dev/mcp").mock(side_effect=_fn)
    EmemStore(base_url="https://emem.dev", signing_key=_SEED).mdelete(["my-note"])

    args = _args_of(captured)
    assert args["path"] == f"{_SIGNER.namespace_root}/my-note"
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from emem_langmem.signing import attester_preimage_v2

    def _b32d(s: str) -> bytes:
        return base64.b32decode(s.upper() + "=" * (-len(s) % 8))

    Ed25519PublicKey.from_public_bytes(_b32d(args["attester"]["pubkey_b32"])).verify(
        _b32d(args["attester"]["sig_b32"]),
        attester_preimage_v2("delete", args["path"], body_hash(b""), cid),
    )


@respx.mock
def test_a_refused_call_raises_instead_of_returning_its_text():
    def _refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": "x", "result": {"isError": True, "content": [{"type": "text", "text": "memory_attestation_required: sign it"}]}},
        )

    respx.post("https://emem.dev/mcp").mock(side_effect=_refused)
    with pytest.raises(EmemStoreError):
        EmemStore(base_url="https://emem.dev").mset([("my-note", b"hello")])


@respx.mock
def test_unsigned_store_sends_no_attester():
    captured = {}
    respx.post("https://emem.dev/mcp").mock(side_effect=_capture_into(captured))
    EmemStore(base_url="https://emem.dev").mset([("my-note", b"hello")])

    assert "attester" not in _args_of(captured)
    assert _args_of(captured)["path"] == "/memories/my-note"


@respx.mock
def test_yield_keys_walks_the_store_root():
    captured = {}

    def _listing(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": "x",
                "result": {"structuredContent": {"entries": [{"path": "/memories/a"}]}},
            },
        )

    respx.post("https://emem.dev/mcp").mock(side_effect=_listing)
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert list(store.yield_keys()) == ["/memories/a"]
    # The responder lists a folder only when the path ends with "/".
    assert _args_of(captured)["path"] == _SIGNER.namespace_root + "/"


def _page(entries, next_offset=None):
    content = {"entries": [{"path": p} for p in entries]}
    if next_offset is not None:
        content["_emem_truncation"] = {
            "omitted_fields": [
                {"field": "entries", "stub": {"_truncated": True, "_next_offset": next_offset}}
            ]
        }
    return httpx.Response(
        200, json={"jsonrpc": "2.0", "id": "x", "result": {"structuredContent": content}}
    )


@respx.mock
def test_yield_keys_follows_a_truncated_listing():
    seen = []

    def _listing(request: httpx.Request):
        args = json.loads(request.content)["params"]["arguments"]
        seen.append(args.get("offset"))
        if args.get("offset") is None:
            return _page(["/m/a", "/m/b"], next_offset=2)
        if args["offset"] == 2:
            return _page(["/m/c"], next_offset=3)
        return _page(["/m/d"])

    respx.post("https://emem.dev/mcp").mock(side_effect=_listing)
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert list(store.yield_keys(prefix="ns")) == ["/m/a", "/m/b", "/m/c", "/m/d"]
    assert seen == [None, 2, 3]


@respx.mock
def test_yield_keys_stops_on_a_cursor_that_does_not_advance():
    respx.post("https://emem.dev/mcp").mock(return_value=_page(["/m/a"], next_offset=0))
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert list(store.yield_keys()) == ["/m/a"]


@respx.mock
def test_yield_keys_on_an_empty_namespace_yields_nothing():
    """The miss names a by_attester path. That is not an attestation error."""
    respx.post("https://emem.dev/mcp").mock(
        return_value=_refusal(f"cid_not_found: no memory at {_SIGNER.namespace_root}/")
    )
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert list(store.yield_keys()) == []


@respx.mock
def test_ayield_keys_follows_a_truncated_listing():
    # Sync wrapper: CI installs no pytest-asyncio.
    import asyncio

    def _listing(request: httpx.Request):
        args = json.loads(request.content)["params"]["arguments"]
        if args.get("offset") is None:
            return _page(["/m/a"], next_offset=1)
        return _page(["/m/b"])

    respx.post("https://emem.dev/mcp").mock(side_effect=_listing)
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)

    async def _collect():
        return [k async for k in store.ayield_keys()]

    assert asyncio.run(_collect()) == ["/m/a", "/m/b"]


# ---------- the refusal is legible ----------


def _refusal(message: str):
    return httpx.Response(
        200,
        json={"jsonrpc": "2.0", "id": "x", "error": {"code": -3, "message": message}},
    )


_REQUIRED_MSG = (
    "unattested `create` is refused by this responder's memory-write policy; supply an "
    "`attester: {pubkey_b32, sig_b32}` block (see /memories/by_attester/<pubkey8>/...), "
    "or the operator can relax the policy."
)


@respx.mock
def test_unsigned_write_refusal_names_the_fix():
    respx.post("https://emem.dev/mcp").mock(return_value=_refusal(_REQUIRED_MSG))
    store = EmemStore(base_url="https://emem.dev")

    with pytest.raises(EmemAttestationError) as ei:
        store.mset([("my-note", b"hello")])

    msg = str(ei.value)
    assert "signing_key" in msg
    assert "EMEM_MEMORY_OPEN=1" in msg
    assert _REQUIRED_MSG in msg  # the responder's own words survive


@respx.mock
def test_signed_write_refusal_points_at_the_namespace():
    respx.post("https://emem.dev/mcp").mock(
        return_value=_refusal(
            "memory_attestation_invalid: signature verified, but path is under a "
            "different attester's namespace."
        )
    )
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)

    with pytest.raises(EmemAttestationError) as ei:
        store.mset([("my-note", b"hello")])

    msg = str(ei.value)
    assert _SIGNER.pubkey_short in msg
    assert _SIGNER.namespace_root in msg
    # It should not tell a caller who already has a key to go get one.
    assert "EMEM_MEMORY_OPEN=1" not in msg


@respx.mock
def test_unrelated_errors_are_not_relabelled_as_attestation():
    """A write failing for some other reason must stay a plain
    EmemStoreError, with no signing advice bolted on."""
    respx.post("https://emem.dev/mcp").mock(
        return_value=_refusal("memory tool persistence requires a sled-backed hot cache")
    )
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)

    with pytest.raises(EmemStoreError) as ei:
        store.mset([("my-note", b"hello")])

    assert not isinstance(ei.value, EmemAttestationError)
    assert "signing_key" not in str(ei.value)


@respx.mock
def test_mget_still_reports_a_miss_as_none():
    respx.post("https://emem.dev/mcp").mock(return_value=_refusal("not_found: no such path"))
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    assert store.mget(["missing"]) == [None]


@respx.mock
def test_a_by_attester_path_alone_is_not_an_attestation_error():
    respx.post("https://emem.dev/mcp").mock(
        return_value=_refusal(f"internal: storage busy at {_SIGNER.namespace_root}/x")
    )
    store = EmemStore(base_url="https://emem.dev", signing_key=_SEED)
    with pytest.raises(EmemStoreError) as ei:
        store.mget(["x"])
    assert not isinstance(ei.value, EmemAttestationError)


# The account key: emem.dev needs one for every MCP call.

_KEY = "emk" + "_test_langmem_0123456789"  # a fixture, built from parts


@respx.mock
def test_the_api_key_goes_to_the_base_url(monkeypatch):
    monkeypatch.delenv("EMEM_API_KEY", raising=False)
    seen = []

    def _record(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return _ok(request)

    respx.post("https://emem.dev/mcp").mock(side_effect=_record)
    EmemStore(api_key=_KEY).mget(["note"])
    monkeypatch.setenv("EMEM_API_KEY", _KEY)
    EmemStore().mget(["note"])
    EmemStore(api_key="").mget(["note"])
    EmemStore(headers={"Authorization": "Bearer other"}).mget(["note"])
    assert seen == [f"Bearer {_KEY}", f"Bearer {_KEY}", None, "Bearer other"]


@respx.mock
def test_a_401_names_where_keys_are_made_and_not_the_key(monkeypatch):
    monkeypatch.delenv("EMEM_API_KEY", raising=False)
    respx.post("https://emem.dev/mcp").mock(
        return_value=httpx.Response(
            401,
            json={"error": "invalid_token", "error_description": "Sign in to use emem"},
        )
    )
    with pytest.raises(EmemStoreError) as e:
        EmemStore().mget(["note"])
    assert "https://emem.dev/account/connect#keys" in str(e.value)
    assert "EMEM_API_KEY" in str(e.value)
    with pytest.raises(EmemStoreError) as e:
        EmemStore(api_key=_KEY).mget(["note"])
    assert "not accepted" in str(e.value) and _KEY not in str(e.value)
