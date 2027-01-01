# ememdev: Python client for emem.dev

<!-- mcp-name: io.github.Vortx-AI/emem -->

`ememdev` is the Python client for the [emem.dev](https://emem.dev) Earth
memory protocol. Use it when a Python program or agent must read signed
Earth-observation facts, check them and cite them. On emem.dev a read
needs an account: make an API key at
[emem.dev/account/connect](https://emem.dev/account/connect#keys) and set
`EMEM_API_KEY`. The client sends it to emem.dev and to no other host.

```bash
pip install ememdev
export EMEM_API_KEY=emk_...   # your key
python -c 'from ememdev import Client; print(Client().locate("Mount Fuji")["cell64"])'
```

The second line prints the cell64 address of Mount Fuji (`defi.zb592.netO.zEwa`
on 25 December 2026). For the protocol itself, read
[the quickstart](https://emem.dev/docs/start/quickstart/)
and [docs/agents.md](https://github.com/Vortx-AI/emem/blob/main/docs/agents.md).

## What the client does

The `Client` class wraps the public REST surface. Each method sends one
request and returns the parsed JSON without changes. That JSON includes
the Ed25519-signed receipt and the content-addressed CIDs, so you can cite a
fact and verify it offline. The module docstring of `ememdev.client` maps
each endpoint to its method. The full REST surface is the list in
[`/openapi.json`](https://emem.dev/openapi.json). This README gives no count,
because a count goes out of date.

The client does not wrap endpoints that do not return JSON over HTTP/1.1.
Examples are `/v1/stream` (SSE), the scene PNG and RGB images, and
`/v1/attest_cbor`. Call them with `httpx` directly. The module docstring
lists all of them.

## Install

```bash
pip install ememdev
```

The PyPI distribution and the import package have the same name, `ememdev`.
The shorter name `emem` on PyPI belongs to a different project.
To install from a checkout of this repository:

```bash
pip install -e sdks/emem-py
```

The client needs Python 3.9 or later. Its runtime dependencies are
[`httpx`](https://www.python-httpx.org/) and `blake3`, which `ememdev.rlvr`
uses for content ids and log hashes. To sign memory writes or verify
receipts offline, add the `signing` extra. It installs `cryptography`:

```bash
pip install "ememdev[signing]"
```

## Read a fact

```python
from ememdev import Client, current_fact

with Client() as em:
    cell = em.locate("Mount Fuji")["cell64"]
    answer = em.recall(cell, bands=["copdem30m.elevation_mean"])
    fact = current_fact(answer, "copdem30m.elevation_mean")
    print(fact["value"], fact["unit"])
```

A recall lists its facts oldest first, so `answer["facts"][0]` is the oldest
reading and not the current one. `current_fact` returns the reading that the
responder marks as current. Current means the newest that emem holds: read
`fact["observed_at"]` to see how old it is.

On 25 December 2026 the value was `3751.64599609375` (metres). If no fact
is in memory for the cell, `recall` fetches the source first. That first
read can take tens of seconds; the client timeout is 180 seconds.

## Read a series and field outlines

```python
from ememdev import Client

box = [75.80, 30.80, 75.81, 30.81]   # west, south, east, north

with Client() as em:
    outlines = em.field_boundaries(polygon_bbox=box, max_features=20)
    series = em.field_series(start_date="2026-06-01", end_date="2026-07-31", bbox=box)
```

A box is four numbers in the order **west, south, east, north** (longitude
first, as in GeoJSON), or `{"min_lat", "min_lng", "max_lat", "max_lng"}`. The
client refuses a box that cannot be, with a `ValueError`: a latitude past 90,
or a west that is not below the east. It cannot tell that you swapped
latitude and longitude when the swapped box is a possible place too. The
named form has no order to get wrong.

For a phone or a slow line, ask for the newest looks only. It works with
`fields`, not with `bbox`:

```python
    small = em.field_series(start_date="2026-06-01", end_date="2026-07-31",
                            fields=[{"id": "a", "geometry": outline}],
                            form="short", looks=6)
```

The full record is signed too, and `small["full"]` names it. A server without
this form sends the full record. The short one has `small["schema"]` equal to
`emem.field_series_short.v1`.

## Sign in with an API key

Since 1 December 2026, emem.dev needs an emem account for every MCP endpoint
and for most REST routes. Make an API key at
[emem.dev/account/connect](https://emem.dev/account/connect#keys), then set
`EMEM_API_KEY` or pass it to the constructor:

```python
from ememdev import Client

em = Client(api_key="emk_...")   # or Client() with EMEM_API_KEY set
```

The client sends the key as `Authorization: Bearer <key>`, and only to the
scheme, host and port of its own `base_url`. It sends no key on the routes
that answer without an account: discovery, the catalogue, the transparency
log, content by its content id, token resolution and the receipt verifier.
If one of those routes asks for an account all the same, the client sends
the request once more with the key. It never logs or prints the key.

A refused credential raises `ememdev.EmemAuthError`, a subclass of
`EmemHTTPError`. Its message names where keys are made, and `key_sent` says
whether the request carried one: `False` means no key was set, `True` means
the key was revoked, expired or mistyped. A key without the scope a call
needs raises it with status 403. A node you run yourself without accounts
needs no key, and the client sends one only if you set it.

## Use the async client

```python
import asyncio
from ememdev import AsyncClient

async def main() -> None:
    async with AsyncClient() as em:
        out = await em.ask("How tall is Mount Everest?")
        print(out["answer"])

asyncio.run(main())
```

`AsyncClient` has the same methods as `Client`.

## Configure the client

| Environment variable | Default            | Effect                                         |
|----------------------|--------------------|------------------------------------------------|
| `EMEM_BASE_URL`      | `https://emem.dev` | Responder root. Set it to use a self-hosted node. |
| `EMEM_TIMEOUT_SECS`  | `180`              | HTTP timeout in seconds. It matches the gateway timeout. |
| `EMEM_API_KEY`       | unset              | The account key sent to `EMEM_BASE_URL`. emem.dev needs one for most reads. |

You can also give `base_url=`, `timeout=`, `api_key=` and `max_retries=` to the
constructor.

## Handle errors, limits and slow answers

| Error | When | What it carries |
|---|---|---|
| `EmemHTTPError` | Any status other than 2xx. | `status_code`, `body`, `retry_after` |
| `EmemRateLimitError` | A 429. | the same; `retry_after` is the seconds to wait, or `None` |
| `EmemAuthError` | A credential was refused. | the same, and `key_sent` |
| `EmemTimeoutError` | The responder was silent for longer than `timeout`. | `url` |

The first three are `EmemHTTPError`s, and all four are `EmemError`s.
`EmemTimeoutError` is an `httpx.TimeoutException` too. `timeout` is the
longest wait for the next piece of an answer, as in `httpx`, and not the
length of the whole call.

The client sends a read again after a 429, a 502, a 503 or a connection that
could not be made. It does this at most twice, waits as long as `Retry-After`
says (or about 0.5 s, then 1 s), and raises the error at once when the wait
would be longer than 20 seconds. It never repeats a write (`attest`,
`reviews`, `eudr_dds`, `backfill`, `benchmark_grade`) or a call that timed
out. `Client(max_retries=0)` turns this off.

## Write a signed note

On emem.dev a read or a write needs an account key. A write into the agent
memory namespace must also carry an Ed25519 `attester` block. The MCP client cannot make that signature for you.
`ememdev[signing]` makes it from a persistent identity, so one command
writes a signed note.

The key owns your namespace at `/memories/by_attester/<pubkey8>/...`, so
the client uses the same identity in every session. It looks for the key
in this order:

1. `EMEM_AGENT_KEY`: a 64-character hex seed or the path of a key file.
2. `~/.emem/agent_ed25519.pem`. Set `EMEM_HOME` to use a different directory.
3. If there is no key, the client makes one at that path with mode `0600`.

From the command line, for an agent that already uses emem over MCP:

```bash
ememdev whoami          # your pubkey and namespace_root

# write only the attester block to stdout; no network call:
ememdev sign  --verb create --path /memories/by_attester/<you>/note.md --stdin < note.md

# sign a create and POST it to /mcp in one step (this is a write to emem.dev,
# and sends EMEM_API_KEY to --base-url):
ememdev write --path /memories/by_attester/<you>/note.md --body-file note.md
```

In Python:

```python
from ememdev import load_or_create_signer

signer = load_or_create_signer()             # persistent identity
path = f"{signer.namespace_root}/note.md"
body = b"a durable, signed, citeable note"
attester = signer.attester_block("create", path, body)
# POST {path, file_text, kind, attester} to /mcp emem_memory_create.
```

Each block uses the v2 preimage, which binds `base`: the `file_cid` that is at
the path now. A `create` with no `base` signs `absent`, for a new path. To
overwrite a note, pass `base=<its file_cid>` (`ememdev write --base`). The
other verbs change a note that exists, so they need `base`.

For `str_replace` and `insert`, sign the whole file after the edit. For
`rename`, use `signer.rename_attester_block(old, new)`, which signs both
paths. The `ememdev.signing` docstring gives the body rule for each verb.
The server refuses a write into the namespace of a different key with a 403.
The `sign` and `write` commands refuse it locally before they send anything.

## Cite and verify a receipt

Every response from a read primitive (for example `recall`) has a `receipt`
block. Some responses, such as `locate`, have none. A receipt contains these
fields:

- `responder_pubkey_b32`: the Ed25519 public key, base32 without padding, lowercase.
- `signature_b32`: the Ed25519 signature over the BLAKE3 preimage digest.
- `preimage_version`: the rule that made the signature. Read it; do not assume it.
- `merkle_proof`: the inclusion proof for `fact_cids[0]`, if the log recorded one.
- `fact_cids[]`: the BLAKE3 CIDs of all facts in the response.

To cite a reading, quote its own `fact_cid` (or its `memory_token`) and the
responder pubkey. `receipt.fact_cids[0]` is the first fact of the answer,
which is often not the one you used.

### Check the values

**The signature covers the fact ids, not the values printed beside them.** An
answer whose `value` was changed on the way still has a good receipt. A
fact's id is the BLAKE3 hash of its signed bytes, so the check of a value
needs those bytes. `verify_facts` gets them from the open route
`GET /v1/facts/<cid>`, hashes them on your machine, and compares the id,
value, unit, band, cell and time with what the answer prints. It needs the
`signing` extra.

```python
from ememdev import Client

with Client() as em:
    cell = em.locate("Mount Fuji")["cell64"]
    answer = em.recall(cell, bands=["copdem30m.elevation_mean"])
    verdict = em.verify_facts(answer)
    print(verdict.ok, verdict.state)        # True facts_verified

    answer["facts"][0]["value"] = 9999
    verdict = em.verify_facts(answer)
    print(verdict.ok, verdict.state)        # False mismatch
    print(verdict.why)
```

With no network, keep the bytes with the answer and give them yourself:

```python
from ememdev.verify import fact_ids, verify_facts

held = {cid: em.fact_bytes(cid) for cid in fact_ids(answer)}   # once, online
verdict = verify_facts(answer, held)                           # later, offline
```

`verdict.checked` and `verdict.not_checked` say in words what the check
covered. It covers each printed object that carries a value and a fact id (or
a cell and a band). It does not cover the prose of an answer, a number that
the responder computed from facts, or the rows of `field_series`, and it
does not show that a measurement is right: only that this is what the key
signed. A missing fact, a changed value and a fact that no receipt lists each
make `ok` false.

Many values are signed as 32-bit numbers. An answer may print such a number in
full (3539.042236328125) or in its shortest form (3539.0422), as the open route
does. From 2.5.4 both pass, and no other number does, however near.

### Check the signature alone

`verify_receipt_offline(receipt)` and `Client.verify_receipt(receipt)` check
the signature. Their verdict has `values_checked` false, and `why` says that
the values were not checked.

### Which key is trusted

Both checks trust one key: that of emem.dev, which the package holds as
`EMEM_DEV_KEY` (`777er3yi...`). It is also `responder.pubkey_b32` in
`https://emem.dev/.well-known/emem.json`. A receipt that another key
signed gives `foreign_key`, however good its signature is, because anybody
can make a key. A node shows its own key in the same place: read
`responder.pubkey_b32` in `http://<your node>/.well-known/emem.json` once, from
the node itself and not from a receipt, and pass it:

```python
verdict = em.verify_facts(answer, expected_key="<your node's responder_pubkey_b32>")
```

The offline functions do not raise and do not use the network. Without the
extra, the state is `crypto_unavailable`. If the local encoders disagree with
the Rust test vectors, the state is `self_test_failed`. In both cases `ok` is
false. `Client.verify_receipt(receipt, offline=False)` is different: it asks
the responder to do the check.

### Keep the receipt whole

Keep and forward the receipt whole. `ememdev` returns it without changes;
store it and pass it on the same way. From `preimage_version: 2`, the
signature also covers the inclusion proof. Thus a party between you and the
reader cannot remove the proof without detection.

The cost is that a changed receipt fails. Remove `merkle_proof`, rename a
field or summarise the envelope, and the check gives
`signature_valid: false`. That result looks the same as a forgery, although
nobody changed the data. If the responder can prove that someone reshaped
the receipt, `POST /v1/verify_receipt` gives `reason:
receipt_reshaped_after_signing` instead of `signature_invalid`. It never
accepts the changed receipt.

## Verify an RLVR reward offline

emem's RLVR engine (Reinforcement Learning with Verifiable Rewards) scores
forecasts of physical quantities, such as the 2 m temperature at a place at
a time to come. `ememdev.rlvr` computes the same numbers in Python, so you
can check a reward and a time proof without asking emem.dev. It is a port of
the Rust crate `emem-rlvr`. The tests compare it with vectors that the crate
wrote: task cids and their CBOR, reference forecasts, rewards, leaderboard
skill, the tasks a deck issues, commit bytes, and RFC 3161 requests. Every
value is the same, byte for byte or float for float.

BLAKE3 for content ids and log hashes installs with the package. The
authority's signature check needs `cryptography`, from the `signing` extra.

Recompute a task's cid and a reward:

```python
from ememdev.rlvr import Forecast, Form, Reference, Resolution, Task, reward

task = Task(
    v=1, deck="", cell="defi.zb64a.cAzU.zfa27", band="era5.t2m", reader="era5@1",
    window=(1796470200, 1796473800), resolution=Resolution.nearest(1796472000),
    lock=1796211000, form=Form.quantiles([0.1, 0.5, 0.9]),
    reference=Reference.climatology(10, 7), scale=1.8,
)
print(task.cid())
ref = Forecast.quantiles([270.772, 273.85, 277.023])
print(reward(task, Forecast.quantiles([272.0, 274.5, 277.25]), ref, 275.1))
```

This prints `ccwm2u7kv3tu2fkstjp27stspf4hisn4i4ihpghbkzv6onkqja2q` and a
`Scored` with `reward=0.15744444444444153`, the values in the Rust crate's
vectors.

A time proof shows that a log entry, such as an agent's commit, existed by
an outside authority's clock. It has three links: the entry is in a tree
head, an anchored head is a prefix of that head, and an RFC 3161 token from
the authority stamps the anchored head. Check one from the command line:

```bash
ememdev rlvr verify-proof proof.json token.tsr --ca-file /etc/ssl/certs/ca-certificates.crt
```

With `proof-12345.json` and `anchor-3487000.digicert.tsr` from
`sdks/emem-py/tests/vectors/rlvr/`, the first line is
`existed by 2026-11-29T12:54:26Z (unix 1795956866), by the authority's clock`.
The exit status is 0 when every link holds and the signature verified, 1
when a link is broken (the output names it), and 3 when the links hold but
the signature was not checked.

In Python, `fixed_in_time(task, proof)` returns the stamped second, or
raises a `ProofError` that names the broken link: `AfterAnchor`,
`Inclusion`, `Consistency`, `Anchor` (the token stamps other bytes) or
`Late` (the stamp is not strictly before the task's lock).

```python
from ememdev.rlvr import TimeProof, fixed_in_time, parse_response, verify_token

with open("proof.json") as f, open("token.tsr", "rb") as t:
    proof = TimeProof.from_json(f.read(), parse_response(t.read()))
when = fixed_in_time(task, proof)
v = verify_token(proof.token, "/etc/ssl/certs/ca-certificates.crt")
print(when, v.ok, v.signer)
```

What the checks cover:

- `fixed_in_time` does not check the authority's signature, as in the Rust
  crate. `verify_token` does. It checks that the signed attributes bind the
  token's content, that the signature verifies with the key of the signer's
  certificate (RSA PKCS #1 v1.5, ECDSA or Ed25519), that the certificate is
  for time-stamping only, and that it chains to a certificate in the CA file
  you pass.
- `v.ok` is `True` only when every check ran and passed. When a check cannot
  run here, for example for an RSASSA-PSS signature or a SHA-1 digest,
  `v.state` is `not_checked` and `v.ok` is `False`.
- Certificates are checked at the token's genTime. Revocation, certificate
  policies and name constraints are not checked.
- `verify_with_openssl` runs `openssl ts -verify` instead. It runs only
  when you call it, and openssl checks certificates at the current time.
- On 29 November 2026 the DigiCert and Sectigo tokens in the test vectors
  verified against `/etc/ssl/certs/ca-certificates.crt`. The FreeTSA token
  verified against FreeTSA's own root, which is not in that file.
- A valid proof shows when the forecast was fixed. It does not show that the
  outcome reading is correct: a reward is only as sound as the signed
  readings it is computed from.

## Train, evaluate and research with RLVR

Three modules connect a multi-agent system to the RLVR engine. They use only
the Python standard library, so they run without httpx. The account key comes
from `$EMEM_API_KEY` (or `api_key=`) and follows the client's rule: it goes to
the base URL only, and not on the open routes (decks, tasks, results, traces,
transcripts, facts). Opening and closing an episode and a commit need it,
with the `publish` scope. An episode's own MCP address needs no key.

- `ememdev.rlvr.env`: `ReplayEnv`, a Gymnasium-style environment over replay
  episodes. `reset(as_of=...)` opens one and returns its tasks and its
  bounded tool address; `step({task: forecast})` answers, closes the
  episode, and returns the rewards with the signed records and the
  transcript token in `info`. `run_replays` runs many, within the server's
  caps, and writes each episode's rows to a JSONL file as it closes.
- `ememdev.rlvr.export`: a key's trace (with its `?format=jsonl` training
  lines) and a replay episode's records as dataset rows that keep their
  provenance, written as JSONL or Parquet (with the `parquet` extra), and
  `verify`, which re-checks the rows offline (with the `signing` extra).
- `ememdev.rlvr.claims`: the reward of a reasoning step. `grounded_reward`
  pays for a number whose `emem:fact:` token opens a record with the same
  place, band, time and value (`examples/rlvr_grounded_step_trl.py`).
- `ememdev.rlvr.evals`: a deck's open tasks as an evaluation set, a fixed
  rule that reads a model's answer, and scores from the result route. With
  `visibility="private"` they work on a deck your account or organisation
  owns, and the key needs `rlvr.private` in place of `publish`:
  `examples/rlvr_private_river_flow.py` does it on river-flow rows you have.
- `claim_reward` and `step_reward`: the reward of one reasoning step from the
  intervals it states (`claim_step_reward@2`), computed on your machine.

```python
from ememdev.rlvr.env import ReplayEnv

env = ReplayEnv("era5-t2m-72h")
obs, info = env.reset(as_of="2025-06-01")
obs, reward, done, _, info = env.step({t["cid"]: [20.0, 23.0, 26.0] for t in obs["tasks"]})
print(reward, info["status"], info["transcript"]["token"])
```

Replay runs on past days, by default on the deck `era5-t2m-72h`. Its reward is
clipped, so use it to evaluate and to try the calls, not to train:
[which task set to train on](https://emem.dev/docs/train-and-evaluate.html#which-task-set-to-train-on). For live tasks,
`evals.eval_set()` without a deck asks the server which weather deck is live,
so your program does not stop when a deck ends.

The guide, with the limits (replay is leak-limited, a live task is
contamination-resistant, the live outcome is an ERA5 reanalysis value), is at
[emem.dev/docs/train-and-evaluate.html](https://emem.dev/docs/train-and-evaluate.html).

## Name your fields' crops from about ten you know

`ememdev.crops` (from 2.5.3) learns from fields whose crop you know, and gives a best guess
for your other fields. It learns on your computer. Your outlines go to
emem.dev, and your crops do not.

```python
from ememdev import Client
from ememdev.crops import calls_needed, local_crops, read_fields

with Client() as em:
    print(calls_needed(fields), "calls")            # each counts as one series
    series = read_fields(em, fields, "2025-06-01", "2026-04-30")
answer = local_crops(series, {"f1": "wheat", "f2": "mustard"})  # about ten of each
print(answer["held_out"])                           # how often it is right on your own fields
print(answer["fields"]["f7"]["best_guess"])
```

- `fields` maps a name to a GeoJSON Polygon. The signed record of each call
  is public. It holds the exact box round the fields of that call and a
  fingerprint of each outline, not its corners. A person who has an outline
  can confirm it, and with one field in a call the box is the box of that
  field. Do not send an outline you must keep private.
- `held_out` is the accuracy on your own fields. Each named field is guessed
  by a model that saw neither it nor any named field within 300 m.
- On open labels in India and Pakistan (28 areas), ten named fields a label
  gave the right label to 0.73 of the other fields, as a mean over labels
  (0.66 to 0.80). The nearest named field's crop gave 0.54. For fields more
  than 2 km from every named one it was 0.70. The test read 3 x 3 pixels at
  labelled points. The kit reads the median of a whole field, for which the
  share is not measured.
- A field with a crop you did not name still gets one of the crops you named.
  Name some fields for each main crop, and some as "other".
- It holds for one season and one area. Do it again for the next.

## License

Apache-2.0, the same license as the protocol.
