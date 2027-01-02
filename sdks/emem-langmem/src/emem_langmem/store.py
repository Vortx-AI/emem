"""`EmemStore`: LangChain `BaseStore[str, bytes]` over emem MCP.

The four `BaseStore` verbs map onto the six Anthropic memory-tool MCP
tools served by emem:

| BaseStore verb | MCP tool          | Notes                                  |
|----------------|-------------------|----------------------------------------|
| `mget(keys)`   | `memory_view`     | Returns file content as bytes          |
| `mset(pairs)`  | `memory_create`   | `kind` defaults to `"resource"`        |
| `mdelete(ks)`  | `memory_delete`   |                                        |
| `yield_keys`   | `memory_view` (d) | Recursive walk under prefix            |

Writes are signed. The responder refuses an unattested write by
default, so pass `signing_key` (a raw 32-byte ed25519 seed, or an
`EmemSigner`) when constructing the store. Every write verb it issues
then carries an `attester` block, and the store roots itself in that
key's own namespace, `/memories/by_attester/<pubkey8>/`, which no other
key can write to. See `signing.py` for the preimage.

Namespaces map to path components under that root. A store signing with
pubkey8 `q4f2ab7x` answers `mget(("user","u1"), "note")` from
`/memories/by_attester/q4f2ab7x/user/u1/note`. Without a signing key the
root stays `/memories` and writes go out unattested, which works only
against a responder the operator has opened with `EMEM_MEMORY_OPEN=1`.
A key string beginning with `/` is always taken as a literal absolute
path and is left alone, which is the escape hatch for reading or writing
outside the store's root.

Text bytes are stored as they are. Other bytes are stored as a `data:` URI in
base64 and come back as the same bytes. Releases up to 2.5.1 stored bare
base64, which cannot be told from text: `mget` still returns such a value as
its base64 text.

A note too large for one MCP reply arrives without its text. `mget` then reads
it from `GET <base_url>/memories/...` and checks it against its `file_cid`.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from typing import Optional, Union
from urllib.parse import quote

import httpx
from blake3 import blake3
from langchain_core.stores import BaseStore

from emem_langmem.signing import BASE_ABSENT, EmemSigner, b32_nopad_lc, coerce_signer

# LangChain BaseStore is generic over (K, V); we standardise on
# (path-string, opaque-bytes) — the most flexible shape for downstream
# users who want to round-trip JSON, pickles, msgpack, etc.
_K = str
_V = bytes

_DEFAULT_BASE = "https://emem.dev"

# Derive the User-Agent version from the installed distribution (pyproject.toml
# is the single source), so it never drifts from the shipped package version.
# Resolved here rather than imported from `emem_langmem/__init__.py`, which
# imports this module.
try:
    _VERSION = _pkg_version("emem-langmem")
except PackageNotFoundError:  # running from a source checkout, not installed
    _VERSION = "0+unknown"
_USER_AGENT = f"emem-langmem/{_VERSION} (+https://emem.dev)"
_MEMORIES_ROOT = "/memories"
# Marks a value that is not text, so a read can tell it from text.
_BINARY_PREFIX = "data:application/octet-stream;base64,"
_KEYS_URL = "https://emem.dev/account/connect#keys"


class EmemStoreError(RuntimeError):
    """Raised when the emem responder returns a non-OK MCP envelope."""


class EmemAttestationError(EmemStoreError):
    """Raised when the responder refuses a write over its attester
    binding: no signature where one is required, a signature that does
    not verify, or a path owned by a different key."""


def _path_from_namespace(
    namespace: Sequence[str], key: str, root: str = _MEMORIES_ROOT
) -> str:
    """Map (namespace, key) to an emem memory file path under `root`."""
    parts = [p.strip("/") for p in (*namespace, key) if p]
    return f"{root.rstrip('/')}/" + "/".join(parts)


def _key_to_path(
    key: Union[_K, tuple[Sequence[str], str]], root: str = _MEMORIES_ROOT
) -> str:
    """Accept either a bare path string or LangChain's (namespace, key)
    tuple, and resolve it under `root`.

    A string that already starts with `/` is an absolute emem path and is
    returned untouched, so a caller can still reach outside `root`.
    """
    if isinstance(key, tuple) and len(key) == 2 and isinstance(key[1], str):
        namespace, k = key
        # A bare string is a one-segment namespace. Without this, the
        # README's own example `("notes", "harvest")` raised TypeError,
        # because a str is a Sequence of characters, not of segments.
        if isinstance(namespace, str):
            namespace = (namespace,)
        return _path_from_namespace(namespace, k, root)
    if isinstance(key, str):
        if key.startswith("/"):
            return key
        return f"{root.rstrip('/')}/{key.lstrip('/')}"
    raise TypeError(f"unsupported key shape: {type(key).__name__}")


def _decode_value(content: object) -> Optional[_V]:
    """emem's memory_view returns the file body in a `content` field that
    may be a string (text, or bytes behind `_BINARY_PREFIX`), a
    base64-wrapped blob, or `None` for absent."""
    if content is None:
        return None
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    if isinstance(content, str):
        if content.startswith(_BINARY_PREFIX):
            try:
                return base64.b64decode(content[len(_BINARY_PREFIX) :], validate=True)
            except (binascii.Error, ValueError):
                pass  # not ours: a text that only begins like one
        return content.encode("utf-8")
    if isinstance(content, dict) and "base64" in content:
        return base64.b64decode(content["base64"])
    # Fallback: serialise as JSON. Useful when the responder returns
    # a structured listing (e.g. directory walk).
    return json.dumps(content, separators=(",", ":")).encode("utf-8")


def _encode_value(value: _V) -> str:
    """Encode bytes for transport. Text bytes pass through as UTF-8; anything
    else becomes `_BINARY_PREFIX` and base64. So does a text that begins with
    that prefix, or a read would decode it."""
    if not isinstance(value, (bytes, bytearray)):
        raise TypeError(f"value must be bytes, got {type(value).__name__}")
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None and not text.startswith(_BINARY_PREFIX):
        return text
    return _BINARY_PREFIX + base64.b64encode(value).decode("ascii")


def _omitted_cid(view: dict, path: str) -> Optional[str]:
    """The file_cid of a note whose text was left out of the MCP reply for its
    size, else None. Returning None as the value would say "no such key"."""
    if view.get("content") is not None:
        return None
    if view.get("sealed") is True:
        raise EmemStoreError(f"{path} is a sealed note; this store cannot open it")
    cid = view.get("file_cid")
    if not isinstance(view.get("_emem_truncation"), dict):
        return None
    if not isinstance(cid, str) or not cid:
        raise EmemStoreError(
            f"{path} is too large for one MCP reply, and the reply names no file_cid"
        )
    return cid


def _is_private(view: dict) -> bool:
    """A private note of an account is not at a public address."""
    return view.get("visibility") == "private"


def _resource_call(view: dict, path: str) -> dict:
    """The MCP request that the reply names for the whole text."""
    named = view["_emem_truncation"].get("resource")
    if not isinstance(named, dict) or named.get("method") != "resources/read":
        raise EmemStoreError(
            f"{path} is too large for one MCP reply, and the reply names no call that returns it"
        )
    return {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "resources/read",
        "params": named.get("params") or {},
    }


def _resource_text(envelope: dict, path: str) -> bytes:
    try:
        return envelope["result"]["contents"][0]["text"].encode("utf-8")
    except (KeyError, IndexError, TypeError, AttributeError):
        raise EmemStoreError(f"{path}: resources/read returned no text") from None


def _checked_body(body: bytes, cid: str, path: str) -> _V:
    """The bytes of a note read over HTTP, held to the file_cid it was named by."""
    if b32_nopad_lc(blake3(body).digest()[:16]) != cid:
        raise EmemStoreError(
            f"{path}: the bytes read do not hash to file_cid {cid}. "
            "The note changed between two calls, or the reply was altered. Read it again."
        )
    return _decode_value(body.decode("utf-8")) or b""


class EmemStore(BaseStore[_K, _V]):
    """LangChain `BaseStore` backed by emem MCP memory file ops.

    Parameters
    ----------
    base_url:
        Origin of the emem responder. Defaults to `EMEM_BASE_URL` env var
        or `https://emem.dev`.
    signing_key:
        The caller's ed25519 key, as a raw 32-byte seed or a ready
        `EmemSigner`. With a key, every write carries an `attester` block
        and the store roots itself at `/memories/by_attester/<pubkey8>`.
        Without one, writes go out unattested and a responder running the
        default policy will refuse them.
    timeout:
        Per-request timeout in seconds (default 30).
    default_kind:
        CoALA memory kind for `mset` writes. One of
        `episodic / semantic / procedural / resource`. Default `resource`.
    headers:
        Extra HTTP headers (e.g. for self-hosted auth proxies).
    api_key:
        An emem API key, made at https://emem.dev/account/connect#keys.
        emem.dev needs one for every MCP call since 1 December 2026.
        Defaults to the `EMEM_API_KEY` env var; an empty string sends none.
        It is sent as `Authorization: Bearer` to `base_url` only, and not
        when `headers` already names an Authorization header.

    Attributes
    ----------
    root:
        The path every relative key resolves under.
    signer:
        The `EmemSigner` in use, or None for an unsigned store.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        signing_key: Union[EmemSigner, bytes, bytearray, None] = None,
        timeout: float = 30.0,
        default_kind: str = "resource",
        headers: Optional[dict[str, str]] = None,
        api_key: Optional[str] = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("EMEM_BASE_URL") or _DEFAULT_BASE).rstrip("/")
        self.default_kind = default_kind
        self.signer: Optional[EmemSigner] = (
            coerce_signer(signing_key) if signing_key is not None else None
        )
        # A signing key gets its own namespace, which is the only space
        # the responder will let it write. No key means the old open root.
        self.root = self.signer.namespace_root if self.signer else _MEMORIES_ROOT
        self._headers = {"user-agent": _USER_AGENT, **(headers or {})}
        key = str(os.environ.get("EMEM_API_KEY", "") if api_key is None else api_key).strip()
        # Every request goes to {base_url}, so the key reaches no other host.
        if key and not any(k.lower() == "authorization" for k in self._headers):
            self._headers["authorization"] = f"Bearer {key}"
        self._client = httpx.Client(timeout=timeout, headers=self._headers)
        self._async_client: Optional[httpx.AsyncClient] = None
        self._async_timeout = timeout

    # ---------- paths + signing ----------

    def _path(self, key: Union[_K, tuple[Sequence[str], str]]) -> str:
        return _key_to_path(key, self.root)

    def _write_args(
        self, verb: str, path: str, body: bytes, extra: dict, base: Optional[str] = None
    ) -> dict:
        """Assemble MCP arguments for a write verb, signing when the
        store holds a key. `body` must be the bytes the responder hashes
        for this verb (see `signing.py`); `base` is the file_cid being
        replaced, which a delete must name."""
        args = {"path": path, **extra}
        if self.signer is not None:
            args["attester"] = self.signer.attester_block(verb, path, body, base=base)
        return args

    @staticmethod
    def _delete_base(view: dict) -> Optional[str]:
        cid = view.get("file_cid")
        return cid if isinstance(cid, str) and cid else None

    # ---------- transport ----------

    def _envelope(self, tool: str, arguments: dict) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }

    def _mcp_call(self, tool: str, arguments: dict) -> dict:
        r = self._client.post(f"{self.base_url}/mcp", json=self._envelope(tool, arguments))
        _raise_for_status(r)
        return _unwrap_mcp(r.json(), tool, signer=self.signer)

    async def _mcp_call_async(self, tool: str, arguments: dict) -> dict:
        if self._async_client is None:
            self._async_client = httpx.AsyncClient(
                timeout=self._async_timeout, headers=self._headers
            )
        r = await self._async_client.post(
            f"{self.base_url}/mcp", json=self._envelope(tool, arguments)
        )
        _raise_for_status(r)
        return _unwrap_mcp(r.json(), tool, signer=self.signer)

    def _note_url(self, path: str) -> str:
        return f"{self.base_url}{quote(path)}"

    # ---------- BaseStore sync surface ----------

    def mget(self, keys: Sequence[_K]) -> list[Optional[_V]]:
        out: list[Optional[_V]] = []
        for k in keys:
            path = self._path(k)
            try:
                resp = self._mcp_call("emem_memory_view", {"path": path})
            except EmemStoreError as e:
                if "not_found" in str(e).lower():
                    out.append(None)
                    continue
                raise
            cid = _omitted_cid(resp, path)
            if cid is None:
                out.append(_decode_value(resp.get("content")))
                continue
            if _is_private(resp):
                r = self._client.post(f"{self.base_url}/mcp", json=_resource_call(resp, path))
                _raise_for_status(r)
                out.append(_checked_body(_resource_text(r.json(), path), cid, path))
                continue
            r = self._client.get(self._note_url(path), headers={"accept": "text/markdown"})
            _raise_for_status(r)
            out.append(_checked_body(r.content, cid, path))
        return out

    def _create_base(self, path: str) -> Optional[str]:
        """The v2 `base` for a signed create: the note's file_cid when one
        is there (an overwrite), else BASE_ABSENT. None when unsigned."""
        if self.signer is None:
            return None
        try:
            view = self._mcp_call("emem_memory_view", {"path": path})
        except EmemStoreError as e:
            if _is_missing(e):
                return BASE_ABSENT
            raise
        return self._delete_base(view) or BASE_ABSENT

    async def _acreate_base(self, path: str) -> Optional[str]:
        if self.signer is None:
            return None
        try:
            view = await self._mcp_call_async("emem_memory_view", {"path": path})
        except EmemStoreError as e:
            if _is_missing(e):
                return BASE_ABSENT
            raise
        return self._delete_base(view) or BASE_ABSENT

    def mset(self, key_value_pairs: Sequence[tuple[_K, _V]]) -> None:
        """Write each pair. A signed store first reads each key's current
        file_cid to sign as the v2 base, so it makes two calls per key."""
        for k, v in key_value_pairs:
            # Anthropic memory-tool spec field name is `file_text`, not
            # `content`, confirmed against the emem responder which
            # returns `tool error (-32602): missing field 'file_text'`
            # when the wrong field is sent.
            file_text = _encode_value(v)
            path = self._path(k)
            self._mcp_call(
                "emem_memory_create",
                self._write_args(
                    "create",
                    path,
                    # The responder hashes `file_text.as_bytes()`, so the
                    # signature covers the encoded string, not `v`. These
                    # differ whenever `v` was base64-wrapped.
                    file_text.encode("utf-8"),
                    {"file_text": file_text, "kind": self.default_kind},
                    self._create_base(path),
                ),
            )

    def mdelete(self, keys: Sequence[_K]) -> None:
        for k in keys:
            path = self._path(k)
            if self.signer is None:
                self._mcp_call("emem_memory_delete", {"path": path})
                continue
            # The responder refuses a delete signed without the file_cid it
            # removes, so read it first. A key that is not there is already
            # deleted, which is what BaseStore.mdelete promises.
            try:
                base = self._delete_base(self._mcp_call("emem_memory_view", {"path": path}))
            except EmemStoreError as e:
                if "not_found" in str(e).lower():
                    continue
                raise
            if base is None:
                continue
            # delete carries no body: the responder hashes b"".
            self._mcp_call("emem_memory_delete", self._write_args("delete", path, b"", {}, base))

    def yield_keys(self, *, prefix: Optional[str] = None) -> Iterator[_K]:
        path = _folder(self._path(prefix) if prefix else self.root)
        offset = 0
        while True:
            try:
                resp = self._mcp_call("emem_memory_view", _listing_args(path, offset))
            except EmemStoreError as e:
                if _is_missing(e):
                    return
                raise
            yield from _walk_view(resp)
            offset = _next_listing_offset(resp, offset)
            if offset is None:
                return

    # ---------- BaseStore async surface ----------

    async def amget(self, keys: Sequence[_K]) -> list[Optional[_V]]:
        out: list[Optional[_V]] = []
        for k in keys:
            path = self._path(k)
            try:
                resp = await self._mcp_call_async("emem_memory_view", {"path": path})
            except EmemStoreError as e:
                if "not_found" in str(e).lower():
                    out.append(None)
                    continue
                raise
            cid = _omitted_cid(resp, path)
            if cid is None:
                out.append(_decode_value(resp.get("content")))
                continue
            if _is_private(resp):
                r = await self._async_client.post(
                    f"{self.base_url}/mcp", json=_resource_call(resp, path)
                )
                _raise_for_status(r)
                out.append(_checked_body(_resource_text(r.json(), path), cid, path))
                continue
            r = await self._async_client.get(
                self._note_url(path), headers={"accept": "text/markdown"}
            )
            _raise_for_status(r)
            out.append(_checked_body(r.content, cid, path))
        return out

    async def amset(self, key_value_pairs: Sequence[tuple[_K, _V]]) -> None:
        for k, v in key_value_pairs:
            # See note on mset: field is `file_text`, and the signature
            # covers the encoded string the responder hashes.
            file_text = _encode_value(v)
            path = self._path(k)
            await self._mcp_call_async(
                "emem_memory_create",
                self._write_args(
                    "create",
                    path,
                    file_text.encode("utf-8"),
                    {"file_text": file_text, "kind": self.default_kind},
                    await self._acreate_base(path),
                ),
            )

    async def amdelete(self, keys: Sequence[_K]) -> None:
        for k in keys:
            path = self._path(k)
            if self.signer is None:
                await self._mcp_call_async("emem_memory_delete", {"path": path})
                continue
            try:
                view = await self._mcp_call_async("emem_memory_view", {"path": path})
            except EmemStoreError as e:
                if "not_found" in str(e).lower():
                    continue
                raise
            base = self._delete_base(view)
            if base is None:
                continue
            await self._mcp_call_async(
                "emem_memory_delete", self._write_args("delete", path, b"", {}, base)
            )

    async def ayield_keys(self, *, prefix: Optional[str] = None) -> AsyncIterator[_K]:
        path = _folder(self._path(prefix) if prefix else self.root)
        offset = 0
        while True:
            try:
                resp = await self._mcp_call_async(
                    "emem_memory_view", _listing_args(path, offset)
                )
            except EmemStoreError as e:
                if _is_missing(e):
                    return
                raise
            for entry in _walk_view(resp):
                yield entry
            offset = _next_listing_offset(resp, offset)
            if offset is None:
                return

    # ---------- lifecycle ----------

    def close(self) -> None:
        """Close the sync client, and the async one when no event loop runs in
        this thread. In async code, `await store.aclose()` instead."""
        self._client.close()
        if self._async_client is None:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            try:
                asyncio.run(self._async_client.aclose())
            except Exception:
                pass  # its connections belonged to a loop that has ended

    async def aclose(self) -> None:
        """Close both clients from async code."""
        self._client.close()
        if self._async_client is not None:
            await self._async_client.aclose()

    def __enter__(self) -> "EmemStore":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    async def __aenter__(self) -> "EmemStore":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()


# ---------- helpers ----------


def _folder(path: str) -> str:
    """The responder lists a folder only when the path ends with `/`.
    Without it, the path is read as a note and a folder gives not_found."""
    return path if path.endswith("/") else path + "/"


def _listing_args(path: str, offset: int) -> dict:
    return {"path": path, "offset": offset} if offset else {"path": path}


def _is_missing(error: Exception) -> bool:
    return "not_found" in str(error).lower()


def _next_listing_offset(resp: dict, offset: int) -> Optional[int]:
    """A listing longer than the MCP byte budget is cut, and the cut is
    recorded in `_emem_truncation`. The `entries` stub there names the
    index where the next page starts."""
    note = resp.get("_emem_truncation")
    if not isinstance(note, dict):
        return None
    for dropped in note.get("omitted_fields") or []:
        if not isinstance(dropped, dict) or dropped.get("field") != "entries":
            continue
        stub = dropped.get("stub")
        nxt = stub.get("_next_offset") if isinstance(stub, dict) else None
        # A cursor that does not advance would loop for ever.
        if isinstance(nxt, int) and nxt > offset:
            return nxt
    return None


# Every path under a signed namespace contains `by_attester`, so a plain
# not_found on such a path is not about the attester block.
_ATTESTER_WORD = re.compile(r"(?<!by_)attester")


def _is_attestation_error(message: object) -> bool:
    """The responder's typed `memory_attestation_*` details are dropped
    by the MCP layer, which forwards only the message text. Every one of
    those messages names the `attester` block, so that is the marker."""
    return isinstance(message, str) and bool(_ATTESTER_WORD.search(message.lower()))


def _attestation_hint(signer: Optional[EmemSigner]) -> str:
    if signer is None:
        return (
            " This EmemStore has no signing key, so its writes are unattested, and the "
            "responder refuses those by default. Pass a key: "
            "EmemStore(signing_key=<raw 32-byte ed25519 seed>), which also roots the store "
            "in that key's own /memories/by_attester/<pubkey8>/ space. If you meant to write "
            "unattested, the operator has to run the responder with EMEM_MEMORY_OPEN=1."
        )
    return (
        f" This EmemStore signs with pubkey {signer.pubkey_short!r} and the "
        f"responder rejected the call. Check the path is under {signer.namespace_root}/ "
        "(another key's namespace is refused), and that this is the key that namespace "
        "belongs to."
    )


def _raise_for_status(r: httpx.Response) -> None:
    """A refused credential raises EmemStoreError naming where keys are
    made, without the key; any other HTTP error raises as httpx does."""
    if r.status_code == 401 or r.status_code == 403:
        try:
            body = r.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        code = body.get("code") or body.get("error") or ""
        if r.status_code == 401 or code == "insufficient_scope":
            keys = body.get("api_keys") if isinstance(body.get("api_keys"), str) else _KEYS_URL
            sent = "authorization" in r.request.headers
            why = (
                "the API key was not accepted (revoked, expired or mistyped)"
                if sent and r.status_code == 401
                else "the API key may not make this call"
                if sent
                else "this call needs an emem account; pass api_key= or set EMEM_API_KEY"
            )
            raise EmemStoreError(
                f"{r.request.url} answered {r.status_code} {code or 'sign_in_required'}: "
                f"{why}. Make a key at {keys}"
            )
    r.raise_for_status()


def _unwrap_mcp(envelope: dict, tool: str, *, signer: Optional[EmemSigner] = None) -> dict:
    if "error" in envelope and envelope["error"] is not None:
        err = envelope["error"]
        message = f"emem {tool}: {err.get('code')} {err.get('message')}"
        if _is_attestation_error(err.get("message")):
            raise EmemAttestationError(message + _attestation_hint(signer))
        raise EmemStoreError(message)
    result = envelope.get("result")
    if not isinstance(result, dict):
        raise EmemStoreError(f"emem {tool}: malformed result envelope")
    # A refused tool call is a successful JSON-RPC response with isError set.
    # Returning its text as data made a refused write look like a stored one.
    if result.get("isError"):
        content = result.get("content")
        text = ""
        if isinstance(content, list) and content and isinstance(content[0], dict):
            text = str(content[0].get("text", ""))
        message = f"emem {tool}: {text[:500]}"
        if _is_attestation_error(text):
            raise EmemAttestationError(message + _attestation_hint(signer))
        raise EmemStoreError(message)
    # MCP `tools/call` wraps the tool's actual return inside
    # `result.content[0].text` (text content) or `result.structuredContent`.
    # Near the size limit the structured copy is marked `_emem_truncation`, and
    # the text block then holds more: for one, the text of a note.
    copy = result.get("structuredContent")
    content = result.get("content")
    if isinstance(copy, dict) and isinstance(copy.get("_emem_truncation"), dict):
        try:
            whole = json.loads(content[0]["text"])
        except (KeyError, IndexError, TypeError, ValueError):
            return copy
        return whole if isinstance(whole, dict) else copy
    if "structuredContent" in result:
        return copy
    if isinstance(content, list) and content:
        first = content[0]
        if first.get("type") == "text":
            try:
                return json.loads(first["text"])
            except (KeyError, json.JSONDecodeError):
                return {"content": first.get("text")}
    return result


def _walk_view(resp: dict) -> Iterator[str]:
    """memory_view on a directory returns `entries: [{path, kind, ...}]`.
    On a file it returns `content`. We yield paths for directory walks
    and a single path for file responses."""
    entries = resp.get("entries")
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict) and "path" in entry:
                yield entry["path"]
    elif resp.get("path"):
        yield resp["path"]
