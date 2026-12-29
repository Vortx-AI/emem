# Upgrade the clients to 2.5.3

For `ememdev` (PyPI) and `@vortxai/emem` (npm), from 2.5.2 or older. Most
programs need no change. Look for the lines below in your code.

## Both clients

**You check receipts of a node that is not emem.dev.** The offline check now
expects one key, that of emem.dev, unless you name another. Read
`responder.pubkey_b32` in `http://<your node>/.well-known/emem.json` once, and pass it:

```python
verify_receipt_offline(receipt, expected_key=NODE_KEY)
Client(base_url=NODE).verify_facts(answer, expected_key=NODE_KEY)
```

```ts
verifyReceiptOffline(receipt, { expectedKey: NODE_KEY });
await new Client({ baseUrl: NODE }).verifyFacts(answer, { expectedKey: NODE_KEY });
```

Without it, the state is `foreign_key` and `ok` is false.

**You took a verified receipt as proof of the values.** It never was: a
receipt signs fact ids. Call `verify_facts(answer)` (`verifyFacts`).

**You read `facts[0]`.** That is the oldest reading of a band with dates. Use
`current_fact(answer, band)` (`currentFact`).

**You have your own retry loop.** A read is now sent again at most twice after
a 429, 502, 503 or a failed connection. Set `max_retries=0`
(`maxRetries: 0`) to keep only your loop.

## Python

| Before | Now |
|---|---|
| `em.intent("...")` was refused | Works. `type=` picks the kind of question, `"ask"` by default. |
| `polygon_bbox=[...]` was refused | `[west, south, east, north]`, or the four corners by name. An impossible box raises `ValueError`. |
| `em.attest(fact, signature_b32, pubkey_b32)`, which the server always refused | `em.attest(attestation)`, the whole signed envelope |
| `em.reviews(id, outcome)`, which the server always refused | `task="..."` is required |
| `polygon_geojson=` on `hunt`, which the server ignored | `ValueError`. Give `polygon_bbox`. `field_boundaries` still takes `polygon_geojson`: the server reads its box and does not cut the fields to the outline. |
| `n_cells=` (`hunt`), `include_evidence=` (`eudr_dds`), `tslot=` (`memory_contradictions`), which the server ignored | Not sent, with a `DeprecationWarning` |
| `max_polygons=` (`field_boundaries`), which the server ignored | Sent as `max_features`, its real name |
| `except httpx.ReadTimeout` | `except EmemTimeoutError`. `except httpx.TimeoutException` works as before. |
| A 429 raised `EmemHTTPError` | `EmemRateLimitError`, a kind of `EmemHTTPError`, with `retry_after` |

## TypeScript

| Before | Now |
|---|---|
| A late call rejected with the platform's `AbortError` | `EmemTimeoutError`. The time covers the whole reply. |
| `intent({ q })` was refused | Works. `type` is `"ask"` by default. |
| `polygon_bbox: [...]` was refused | `[west, south, east, north]`, or the four corners by name |
| no offline check | `verifyFacts`, `verifyReceiptOffline`, also from `@vortxai/emem/verify` |
