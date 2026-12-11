# Glossary

Each term has one plain definition and the page or code that defines it in full. Use these terms in the docs. Use one
term for one thing.

The picture puts twelve of these terms on the parts of one live answer from emem.dev (7 November 2026, 16:03 UTC).

<p align="center"><img src="media/stills/glossary-map.webp" width="420" alt="The glossary on one live answer: a recall of NDVI at the Mount Fuji cell. cell64 defi.zb592.nUkO.zEzE. tslot 20389, the day 28 October 2025, the oldest of the 19 NDVI facts at the cell. band indices.ndvi. fact value 0.0112. fact_cid banvya7hge...vqv6bq. provenance class deterministic_index. manifest bands_cid mesoyti3qc...5rpgra. responder emem.dev with key 777er3yi...mvka. receipt served_at 16:03:29 UTC, one signature over 19 facts. preimage BLAKE3 1d5ab7f0...0f2b, version 2. STH tree_size 3,253,178. token emem:fact for the same cell and fact_cid."></p>

## Places and time

| Term | Definition | Full definition |
|---|---|---|
| cell, `cell64` | One square of about 10 m on the Earth. Its address has four parts, for example `defi.zb592.nUkO.zEzE`. | [Protocol, section 1](protocol.md#1-cell64-the-spatial-primitive) |
| tslot | A whole number for a time period: the day, month or other period of an observation, at the cadence of its band. | [Protocol, section 2](protocol.md#2-tslot-temporal-addressing) |
| bi-temporal read | A read with two time filters. `as_of_tslot` asks what was true on the ground on a date. `as_of_signed_at` asks what emem knew on a date. The first takes a tslot number, the second an RFC 3339 time in UTC that ends in `Z`. The responder compares that time as text, so an offset such as `+05:30` gives a wrong cut. | [Memory](https://emem.dev/docs/guides/memory/), [Intro diagram, "Two time filters"](https://emem.dev/docs/start/intro/#two-time-filters) |

## Facts

| Term | Definition | Full definition |
|---|---|---|
| band | A named kind of measurement, for example `copdem30m.elevation_mean` or `indices.ndvi`. | [Registries](registries.md), [`/v1/bands`](https://emem.dev/v1/bands) |
| cube slot | A family of bands in the fixed layout of a cell, for example `sentinel2_raw`. One slot holds many bands. | [Registries](registries.md) |
| fact | One signed observation: a cell, a band, a time and a value. | [Protocol, section 5](protocol.md#5-fact) |
| `fact_cid` | The id of a fact: the BLAKE3 hash of its canonical bytes, written as 52 base32 characters. | [Protocol, section 3.2](protocol.md#32-factcid) |
| canonical CBOR | A fixed binary encoding. The same data always gives the same bytes, so it always gives the same hash. | [Protocol, section 4](protocol.md#4-cbor-canonicalisation) |
| materialise | To read a value from the public archive on the first request, then sign it and store it. A band is "wired" when a connector for it exists. | [Data sources](developers/data-sources.md) |
| provenance class | How emem made a value. A sensor read is `direct_sensor`, and a formula over a cited source is `deterministic_index`. These two carry no caution. The other five carry a caution: `estimator` (a fitted model), `attested_execution` (a run on an enrolled device), `model_output`, `human_curated` and `unclassified`. | [Protocol, "What a fact asserts"](protocol.md#what-a-fact-asserts-and-what-it-does-not) |
| absence | A signed statement that emem looked and found nothing. It names what it looked at (`reason_cid`). It is not the same as "no record". | [Protocol, section 5.3](protocol.md#53-negativefact) |
| manifest | A registry file with a content id, for example the list of bands. A fact that cites a manifest id fixes the meaning of its band. | [`/v1/manifests`](https://emem.dev/v1/manifests) |
| profile, substrate | A class of data source with its own rule for what it can write. Only `earth.satellite.v0` is active. | [`/v1/substrates`](https://emem.dev/v1/substrates) |

## Trust

| Term | Definition | Full definition |
|---|---|---|
| responder | The server that answers and signs: emem.dev or your own node. | [Protocol, section 7](protocol.md#7-receipt) |
| receipt | The responder's Ed25519 signature over a hash of its answer. You check it offline. | [Protocol, section 7](protocol.md#7-receipt), [Start here diagram](https://emem.dev/docs/start/start-here/#five-ideas) |
| preimage | The exact bytes that the responder hashes before it signs. `/v1/verifier_spec` gives the rule. | [`/v1/verifier_spec`](https://emem.dev/v1/verifier_spec) |
| attester | The Ed25519 key that signed a write. | [Memory](https://emem.dev/docs/guides/memory/) |
| transparency log | The append-only Merkle log of everything emem signs. It follows RFC 6962, the Certificate Transparency standard. | [Protocol, section 9](protocol.md#9-append-only-attestation-log) |
| STH, signed tree head | A signed snapshot of the log: its size and its root hash. Keep one, and later prove that the log only grew. | [`/v1/log/sth`](https://emem.dev/v1/log/sth) |
| witness | An independent key that also signs a log head, so a server cannot show different histories to different readers. | [Federation](federation.md) |
| guard | A checker that resolves each citation in a draft and answers allow or deny with a reason code, such as `PROV_SIG`. | [emem-guard](https://github.com/Vortx-AI/emem/blob/main/crates/emem-guard/README.md) |

## Tokens

| Term | Definition | Full definition |
|---|---|---|
| token | A short text that names a record, for example `emem:fact:<cell64>:<fact_cid>`. Another agent resolves it to the same signed bytes. | [Protocol, "The tokenverse"](protocol.md#the-tokenverse), [Start here diagram](https://emem.dev/docs/start/start-here/#five-ideas) |
| bundle | One token (`emem:bundle:<cid>`) that names up to 256 facts. | [Memory](https://emem.dev/docs/guides/memory/) |
| entity | A fixed identity for an object, such as a field or a machine. Many facts can point at it. Its id is an anchor, not a hash of the whole record. | [Protocol, "The tokenverse"](protocol.md#the-tokenverse) |
| tree, `emem:tree:` | One Merkle root over the parts of a file. You can prove that one part belongs to the file without the other parts. | [The tokenise-files skill](../plugins/emem/skills/emem-tokenise-files/SKILL.md) |

## Notes and agents

| Term | Definition | Full definition |
|---|---|---|
| note | A Markdown file that an agent writes and signs. Notes are public, except a note of kind `vault`, which the responder stores encrypted. The operator can still read a `vault` note, and the writer cannot read it back. | [Memory](https://emem.dev/docs/guides/memory/), [Intro diagram, "Agent memory"](https://emem.dev/docs/start/intro/#agent-memory) |
| namespace | The folder for your notes: `/memories/by_attester/<first 8 characters of your public key>/`. Only your key can write there. | [Memory](https://emem.dev/docs/guides/memory/), [Intro diagram, "Agent memory"](https://emem.dev/docs/start/intro/#agent-memory) |
| fact plane, note plane | The two layers of emem. Facts come only from emem's own readers, enrolled devices and keys that the operator lists. Any key can write notes. Each plane has its own trust rules. | [Intro, "Two layers"](https://emem.dev/docs/start/intro/#two-layers), [Federation](federation.md) |
| `file_cid` | The id of one version of a note: a hash of its bytes. Send it as `base` to change the note. | [Memory](https://emem.dev/docs/guides/memory/) |
| contradiction | Signed facts from different attesters that disagree at one `(cell, band, tslot)` address. `/v1/memory_contradictions` lists them. | [Memory, "Contradiction detection"](https://emem.dev/docs/guides/memory/#contradiction-detection) |
| supersede | Mark your own older note as replaced by a newer note. The old bytes stay readable, and readers see `superseded_by`. | [Memory](https://emem.dev/docs/guides/memory/) |
| derive | Record a value that you computed from signed facts, signed with your key. If you pin a `code_cid` and the operation is `delta`, `mean` or `sum` over numbers, emem computes it again before it records it. Without a `code_cid`, the value stays your claim. | [Memory, "Registering your own derivations"](https://emem.dev/docs/guides/memory/#registering-your-own-derivations), [Protocol, section 5.2](protocol.md#52-derivativefact) |
| `ulp_gap` | The distance, in steps of the last float digit, between emem's new calculation and your value. 0 means the bits are the same. A `mean` or `sum` over more than two parents passes with a gap of 4 or less. Other operations must match exactly. | [Memory, "Registering your own derivations"](https://emem.dev/docs/guides/memory/#registering-your-own-derivations) |
| memory kinds | Labels for a note from the CoALA agent-memory taxonomy: `episodic` (events), `semantic` (facts), `procedural` (methods), `resource` (the default). emem adds two more: `core` (a persona block, listed first) and `vault` (a sealed entry, stored encrypted, that the operator can still read). | [Memory](https://emem.dev/docs/guides/memory/) |
| A2A | The agent-to-agent protocol. The agent card lists 18 main tools as A2A skills. `/v1/a2a/skills` matches all 120 tools. It returns 25 by default; add `?limit=200` to get all of them (7 November 2026). | [`/.well-known/agent-card.json`](https://emem.dev/.well-known/agent-card.json), [`/v1/a2a/skills`](https://emem.dev/v1/a2a/skills) |
| SSE | Server-Sent Events: an HTTP stream of new writes. It does not replay old events. | [Memory](https://emem.dev/docs/guides/memory/) |
