# @vortxai/emem: TypeScript client for emem.dev

`@vortxai/emem` is the TypeScript client for the [emem.dev](https://emem.dev)
Earth memory protocol. Use it when a JavaScript or TypeScript agent must
read signed Earth-observation facts, check them and cite them.
On emem.dev a read needs an account: make an API key at
[emem.dev/account/connect](https://emem.dev/account/connect#keys) and set
`EMEM_API_KEY`, or pass the `apiKey` option. The client sends it to
emem.dev and to no other host.

```bash
npm install @vortxai/emem
export EMEM_API_KEY=emk_...   # your key
```

```ts
import { Client } from "@vortxai/emem";

const loc = (await new Client().locate({ place: "Mount Fuji" })) as { cell64: string };
console.log(loc.cell64);
```

The snippet is TypeScript and uses top-level `await`, so it must run as an
ES module. Save it as `fuji.mts` and run `npx tsx fuji.mts`. It prints
the cell64 address of Mount Fuji (`defi.zb592.netO.zEwa` on 29 December
2026). For the protocol itself, read
[the quickstart](https://emem.dev/docs/start/quickstart/)
and [docs/agents.md](https://github.com/Vortx-AI/emem/blob/main/docs/agents.md).

> We ran the snippets of this README that read emem.dev on 29 December 2026,
> with version 2.5.3 and Node 22.23.2. The outputs shown come from those runs.

## What the client does

The `Client` class wraps the public REST surface. Each method sends one
request and returns the parsed JSON without changes. That JSON includes
the Ed25519-signed receipt and the content-addressed CIDs, so you can cite a
fact and verify it offline. The full REST surface is the list in
[`/openapi.json`](https://emem.dev/openapi.json). This README gives no
count, because a count goes out of date.

Every method returns the type `Json`. Cast the result to the shape that you
read, as the examples here do.

## Install

```bash
npm install @vortxai/emem
```

The npm package is `@vortxai/emem`. npm
refuses the name `ememdev`, so the package has the `@vortxai` scope. The
Python client has the name `ememdev` on PyPI.

The client needs Node.js 18 or later. It also runs on Bun, Deno, browsers
and edge runtimes, because it uses the platform `fetch`. It has no runtime
dependencies: the BLAKE3 and Ed25519 code of the offline check is in the
package (`@noble/hashes` 1.5.0 and `@noble/curves` 1.6.0, MIT).

To build the client from a checkout of this repository:

```bash
cd sdks/emem-ts
npm install
npm run build
```

The build writes `dist/`. Then, in your project, run
`npm install <path-to-checkout>/sdks/emem-ts`. `npm test` builds and runs
the tests in `test/` with Node's own test runner.

## Sign in with an API key

Since 1 December 2026, emem.dev needs an emem account for every MCP
endpoint and for most REST routes. Make an API key at
[emem.dev/account/connect](https://emem.dev/account/connect#keys), then set
`EMEM_API_KEY` or pass it:

```ts
import { Client } from "@vortxai/emem";

const em = new Client({ apiKey: "emk_..." }); // or new Client() with EMEM_API_KEY set
```

The client sends the key as `Authorization: Bearer <key>`, and only to the
scheme, host and port of its own `baseUrl`. It sends no key on the routes
that answer without an account: discovery, the catalogue, the transparency
log, content by its content id, token resolution and the receipt verifier.
If one of those routes asks for an account all the same, the client sends
the request once more with the key. An `Authorization` header in the
`headers` option wins over `apiKey`. In a browser there is no
`process.env`, so pass `apiKey`, and keep the key out of pages that other
people load.

## Read a fact

```ts
import { Client, currentFact } from "@vortxai/emem";

const em = new Client();
const loc = (await em.locate({ place: "Mount Fuji" })) as { cell64: string };
const answer = await em.recall({ cell: loc.cell64, bands: ["copdem30m.elevation_mean"] });
const fact = currentFact(answer, "copdem30m.elevation_mean");
console.log(fact?.value, fact?.unit, fact?.fact_cid);
```

A recall lists its facts oldest first, so `facts[0]` is the oldest reading
and not the current one. `currentFact` returns the reading that the
responder marks as current. Current means the newest that emem holds: read
`observed_at` to see how old it is.

On 29 December 2026 the value was `3751.64599609375` (metres). A recall
on a cell that has no fact yet fetches the source data first. That first
call can take tens of seconds.

The file [`examples/recall.ts`](https://github.com/Vortx-AI/emem/blob/main/sdks/emem-ts/examples/recall.ts) does the same steps and
also prints the receipt. Run it from `sdks/emem-ts` with
`npx tsx examples/recall.ts`. `tsx` is not a dependency of the package, so
`npx` downloads it on the first run.

## Read a series and field outlines

```ts
const box = [75.8, 30.8, 75.81, 30.81] as const; // west, south, east, north

const outlines = await em.fieldBoundaries({ polygon_bbox: box, max_features: 20 });
const series = await em.fieldSeries({ start_date: "2026-06-01", end_date: "2026-07-31", bbox: box });
```

A box is four numbers in the order **west, south, east, north** (longitude
first, as in GeoJSON), or `{ min_lat, min_lng, max_lat, max_lng }`. The call
rejects with an `EmemError` for a box that cannot be: a latitude past 90, or
a west that is not below the east. It cannot tell that you swapped latitude
and longitude when the swapped box is a possible place too. The named form
has no order to get wrong.

`memoryToken({ cell, fact_cid })` gives the `emem:fact:` token of a fact, and
`resolve(token)` gives the fact back.

## Configure the client

| Option | Environment variable | Default | Effect |
|---|---|---|---|
| `baseUrl` | `EMEM_BASE_URL` | `https://emem.dev` | Responder root. Set it to use a self-hosted node. |
| `timeoutMs` | `EMEM_TIMEOUT_SECS` | `180000` ms (180 s) | The longest one try may take, with the whole reply read. |
| `maxRetries` | none | `2` | How often a read is sent again. `0` turns it off. |
| `fetch` | none | `globalThis.fetch` | Use a different `fetch`, for example in tests. |
| `headers` | none | `{}` | Adds HTTP headers to every request. |
| `apiKey` | `EMEM_API_KEY` | unset | The account key sent to `baseUrl`. emem.dev needs one for most reads. An empty string sends none. |

The environment variables apply only where `process.env` exists (Node.js,
Bun, Deno). An option that you give to `new Client({...})` overrides the
variable.

## Handle errors

A response with an HTTP status other than 2xx throws `EmemHTTPError`. It
has the fields `status`, `url`, `body` and `retryAfter`. `body` holds the
parsed error JSON from the responder. `EmemHTTPError` extends `EmemError`, and the
package exports both. A refused credential (a 401 such as
`sign_in_required`, or a 403 `insufficient_scope`) throws `EmemAuthError`,
which extends `EmemHTTPError`. Its message names where keys are made, and
`keySent` says whether the request carried a key: `false` means none was
set, `true` means the key was revoked, expired or mistyped. The message
never contains the key. When no `fetch` exists, the constructor throws
`EmemError`.

A call that takes longer than `timeoutMs` rejects with `EmemTimeoutError`,
also when the reply began and then stopped. A 429 rejects with
`EmemRateLimitError`, which extends `EmemHTTPError`; `retryAfter` is the
number of seconds to wait, when the responder names one.

The client sends a read again after a 429, a 502, a 503 or a connection that
failed. It does this at most twice, waits as long as `Retry-After` says (or
about 0.5 s, then 1 s), and rejects at once when the wait would be longer
than 20 seconds. It never repeats a write (`backfill`) or a call that timed
out.

## Check an answer offline

**The signature of a receipt covers the fact ids, not the values printed
beside them.** An answer whose `value` was changed on the way still has a
good receipt. A fact's id is the BLAKE3 hash of its signed bytes, so the
check of a value needs those bytes. `verifyFacts` gets them from the open
route `GET /v1/facts/<cid>`, hashes them on your machine, and compares the
id, value, unit, band, cell and time with what the answer prints.

```ts
const verdict = await em.verifyFacts(answer);
console.log(verdict.ok, verdict.state); // true facts_verified
if (!verdict.ok) console.log(verdict.why);
```

With no network, keep the bytes with the answer and give them yourself. The
subpath `@vortxai/emem/verify` holds the check without the client:

```ts
import { factIds, verifyFacts, verifyReceiptOffline } from "@vortxai/emem/verify";

const held = new Map<string, Uint8Array>();
for (const cid of factIds(answer)) {
  const bytes = await em.factBytes(cid); // once, online
  if (bytes) held.set(cid, bytes);
}
const later = verifyFacts(answer, held); // later, offline
```

`verdict.checked` and `verdict.notChecked` say in words what the check
covered. It covers each printed object that carries a value and a fact id (or
a cell and a band). It does not cover the prose of an answer, a number that
the responder computed from facts, or the rows of `fieldSeries`, and it does
not show that a measurement is right: only that this is what the key signed.
`verifyReceiptOffline(receipt)` checks the signature alone, and its verdict
has `valuesChecked: false`.

Many values are signed as 32-bit numbers. An answer may print such a number in
full (3539.042236328125) or in its shortest form (3539.0422), as the open route
does. Both pass, and no other number does, however near. Version 2.5.3 on npm
takes the full form only.

Both trust one key: that of emem.dev, which the package holds as
`EMEM_DEV_KEY`. A receipt that another key signed gives `foreign_key`,
however good its signature is, because anybody can make a key. For a node of
your own, read `responder.pubkey_b32` in its `/.well-known/emem.json` once,
from the node itself and not from a receipt, and pass it as
`{ expectedKey }`. The functions
do not throw. The Python client `ememdev` has the same check, and both run
the same test cases.

## Keep the receipt

Every response from a read primitive (for example `recall`) has a `receipt`
object. On 7 November 2026 a recall receipt had these fields, among others:

| Field | Content |
|---|---|
| `responder_pubkey_b32` | Ed25519 public key of the responder, lowercase base32 without padding |
| `signature_b32` | Ed25519 signature over the BLAKE3 preimage digest |
| `preimage_version` | The rule that made the preimage. Read it; do not assume it. The value was `2`. |
| `merkle_proof` | Inclusion proof for `fact_cids[0]`, when the log has one |
| `fact_cids` | The CIDs of the facts that the receipt covers |

To cite a reading, give its own `fact_cid` (or its `memory_token`) and the
responder public key. `receipt.fact_cids[0]` is the first fact of the answer,
which is often not the one you used.
The responder also publishes the key at
[`/.well-known/emem.json`](https://emem.dev/.well-known/emem.json), field
`responder.pubkey_b32`.

To check a receipt without this package, use one of these:

- The browser verifier at [emem.dev/verify](https://emem.dev/verify). Its
  code is [`web/emem-verify-core.js`](https://github.com/Vortx-AI/emem/blob/main/web/emem-verify-core.js).
- `verify_receipt_offline` in the Python client `ememdev`.
- The rules in section 7 of
  [docs/protocol.md](https://github.com/Vortx-AI/emem/blob/main/docs/protocol.md#7-receipt).

Keep the receipt object exactly as the responder sent it. From
`preimage_version: 2`, the signature also covers the inclusion proof. This
stops an intermediary that removes the proof. But a receipt that you change
in any way does not verify. If you remove `merkle_proof`, rename a field or
rebuild the object, the check returns `signature_valid: false`. That result
looks the same as a forgery.

## License

Apache-2.0.
