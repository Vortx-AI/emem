# emem-langmem

`emem-langmem` is a LangChain key-value store that keeps its values as
signed memory notes on an emem responder. Use it when a LangChain agent
must keep notes that other agents can read and check.

`EmemStore` is a `langchain_core.stores.BaseStore[str, bytes]`.
It is not a LangGraph store (`langgraph.store.base.BaseStore`). A
LangGraph graph compiles with it, but a node that calls `store.get` or
`store.put` fails with `AttributeError`. We checked this with
langgraph 1.0.1 on 31 December 2026.

Try it. emem.dev needs an emem account for every MCP call, reads
included. Make an API key at
[emem.dev/account/connect](https://emem.dev/account/connect#keys) and set
`EMEM_API_KEY`, or pass `api_key=`. The store sends it as
`Authorization: Bearer` to its `base_url` only. A refused key raises
`EmemStoreError`, which names where keys are made.

```bash
pip install emem-langmem
export EMEM_API_KEY=emk_...   # your key
```

```python
from emem_langmem import EmemStore

store = EmemStore()  # https://emem.dev, or EMEM_BASE_URL; key from EMEM_API_KEY
path = "/memories/by_attester/y6dg4qz6/integration-friction-log-2026-08-11.md"
print(store.mget([path])[0][:38])
# b'# Integration friction log, 2026-08-11'
```

This page describes version 2.5.2. "Up to 2.5.1" marks what older releases do
otherwise. The package needs Python 3.9 or later, `langchain-core` from 0.3 and below 1.0,
`httpx`, `blake3` and `cryptography`. The newest `langgraph` needs
`langchain-core` 1.x, so pip cannot install the two together.
The source is in
[sdks/emem-langmem](https://github.com/Vortx-AI/emem/tree/main/sdks/emem-langmem).
For the memory wire format, read
[docs/memory.html](https://emem.dev/docs/memory.html).

## Write with a signing key

```python
import os
from emem_langmem import EmemStore

SEED = os.urandom(32)  # make it once, then keep it with the agent's other secrets
store = EmemStore(signing_key=SEED)
store.mset([((("notes",), "today"), b"field 7 looked dry")])
```

The `mset` call is a write. We did not run it against emem.dev.

`SEED` is a raw 32-byte Ed25519 seed. It signs every write. The
responder refuses an unsigned write, unless the operator started it with
`EMEM_MEMORY_OPEN=1`. The key also sets where the store writes. If you
lose the seed, you lose write access to that namespace.

`EmemStore` sends each `BaseStore` verb as an MCP `tools/call` request
to the responder:

| BaseStore verb | emem MCP tool | Signed |
|---|---|---|
| `mget(keys)` | `emem_memory_view` | no, it is a read |
| `mset(pairs)` | `emem_memory_view`, then `emem_memory_create` | yes |
| `mdelete(keys)` | `emem_memory_view`, then `emem_memory_delete` | yes |
| `yield_keys(prefix=)` | `emem_memory_view` on a directory | no, it is a read |

The async verbs `amget`, `amset`, `amdelete` and `ayield_keys` do the
same work over `httpx.AsyncClient`.

Values are bytes. The store sends text bytes as UTF-8. Other bytes go as a
`data:application/octet-stream;base64,` text and come back as the same bytes.
Up to 2.5.1 they were stored as bare base64, and `mget` still returns such an
old value as base64 text.

A note whose text does not fit in the MCP reply is read from its own address, and
its bytes are checked against its `file_cid`. Up to 2.5.1, `mget` returned `None`
for it, as for a key that does not exist. A sealed note raises `EmemStoreError`,
because the store cannot open it.

Use the store in a `with` block, or call `close()`. In async code use
`async with`, or `await store.aclose()`. Up to 2.5.1 there was no `aclose()`, and
`close()` left the async client open.

`mset` writes with the memory kind `resource`. To change it,
pass `default_kind` (`episodic`, `semantic`, `procedural` or `resource`).

## Namespaces

With a signing key, the store roots itself at
`/memories/by_attester/<pubkey8>/`. `<pubkey8>` is the first 8
characters of your base32 public key. Only that key can write there, so
agents that share one responder cannot overwrite each other.

A key can be a string or a `(namespace, key)` tuple. The tuple
`(("notes",), "today")` reads and writes
`/memories/by_attester/<pubkey8>/notes/today`.

```python
store.root               # '/memories/by_attester/ys3ez46s' (example)
store.signer.pubkey_b32  # the full base32 public key, 52 characters
```

A key that starts with `/` is an absolute path. The store does not
change it, so you can read outside your own root. If you write into the
namespace of a different key, the responder refuses it and the store raises
`EmemAttestationError`, a kind of `EmemStoreError`. Without a signing
key, the root is `/memories` and writes go out unsigned.

`mget` returns `None` for a key that does not exist. `yield_keys` gives absolute
paths, which `mget` takes as they are. Its `prefix` is a folder: `prefix="notes"`
lists what is under `notes/`. A folder with no notes yields nothing.

`EmemSigner` is public. Use it when you call the memory tools yourself
and need the same `attester` block:

```python
from emem_langmem import EmemSigner

signer = EmemSigner(SEED)
signer.attester_block("create", f"{signer.namespace_root}/n.md", b"hi")
# {'pubkey_b32': '...', 'sig_b32': '...'}
```

## Use your own responder

```python
EmemStore(base_url="http://127.0.0.1:5051")
```

You can also set `EMEM_BASE_URL` in the environment. The API key goes to that
node too, so make the key there. A node without accounts takes no notes.

## Get the receipt

The responder signs an Ed25519 receipt when a note is written, and returns it
with each read of that note. A folder listing has none. The `BaseStore` interface has no place for it, so `EmemStore`
drops it. To get the receipt, call the MCP tool directly:

```python
import json, os, uuid
import httpx

path = "/memories/by_attester/y6dg4qz6/integration-friction-log-2026-08-11.md"
r = httpx.post(
    "https://emem.dev/mcp",
    headers={"authorization": f"Bearer {os.environ['EMEM_API_KEY']}"},
    json={
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "tools/call",
        "params": {"name": "emem_memory_view", "arguments": {"path": path}},
    },
    timeout=60,
).json()
body = json.loads(r["result"]["content"][0]["text"])
print(body["file_cid"], body["receipt"]["primitive"])
# fhoisfurm535cqzrigsauqmf6e emem.memory_file
```

The tool result is JSON text in `result.content[0].text`. A reply can also
carry it as `structuredContent`.

To check the receipt offline, use the emem Python client
(`pip install "ememdev[signing]"`):

```python
from ememdev.verify import verify_receipt_offline

v = verify_receipt_offline(body["receipt"])
print(v.ok, v.state, v.signer_b32[:8])
# True verified 777er3yi
```

We ran this on 7 November 2026. The receipt had `preimage_version` 2.
The function checks the signature by emem.dev's key, which the client holds.
For a node of your own, pass `expected_key=`. The signature covers the
`file_cid` and not the text printed beside it, so hash the text too:

```python
from blake3 import blake3
from emem_langmem.signing import b32_nopad_lc

cid = b32_nopad_lc(blake3(body["content"].encode()).digest()[:16])
print(cid == body["file_cid"], cid in body["receipt"]["fact_cids"])
# True True
```

This needs the text, which a reply leaves out when the note is too large for it.
`ememdev.Client().verify_facts` is for facts, not notes: here it gives `ok` false
with the state `no_facts`.
You can also paste the receipt into the
[verify page](https://emem.dev/verify).

## License

Apache-2.0.
