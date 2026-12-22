# emem Privacy Policy

_Last updated: 2026-12-22_

emem is an open, content-addressed protocol that returns signed facts about
geographic cells. This document describes the data the **canonical responder**
operated by **Vortx AI Private Limited** (India) at `https://emem.dev` (and
mirrored at `https://vortx-ai-emem.hf.space`) collects, processes, and
retains. Self-hosted emem deployments are governed by their own operators
and are out of scope.

## Tl;dr

- **Connecting an AI needs an account, and so does reading.** Connecting an AI over MCP (`/mcp`, `/mcp/full`) needs a signed-in account (a passkey, your organisation's single sign-on, GitHub or Google), and so does publishing anything others can read. Since 1 December 2026, reading over REST needs one as well, and we may require an account for any other endpoint. Verification and discovery stay open: the responder's public key, the transparency log, and content fetched by its exact content id. A call made with an account is recorded under that account (see [Accounts](#accounts)); a call made without one leaves only the access log line below.
- **Nothing is published without a signed-in account.** A connected AI's notes are private to its account. A note written with your own key, and anything else others can read (an entity, a derivation, a bundle the server keeps, an attestation), needs an account with the publish scope, and is then public: the memory verbs persist the full file text indefinitely, readable by any caller with an emem.dev account. Writing with `kind: "vault"` seals the entry against other callers, though not against us: the key derives from this responder's own identity, so the operator can read vault plaintext. Sealed or not, it is permanent, and deletion unpublishes rather than erases. See [Agent-written memory](#agent-written-memory).
- We do not sell or share user data with third parties for advertising.
- We log every request server-side (path, GET query string, status, duration, user-agent, a keyed hash of the IP), retained 30 days. For account pages we log the path without its query, and for share links neither the link nor its token, because those carry sign-in codes, invites and your own searches. **We run no third-party analytics at all** and set no cookies unless you sign in, when one session cookie is set (see [Accounts](#accounts)). See §"No third-party analytics" below, which tells you how to check that rather than asking you to take it.
- The responder logs request metadata (timestamp, hashed IP, user-agent, path, query string, status, duration) for operational health and abuse mitigation. Retention is enforced at 30 days via systemd journald (`MaxRetentionSec=30day` in `/etc/systemd/journald.conf.d/30day-retention.conf`). After 30 days the entries are vacuumed from the journal.
- POST request bodies are NOT logged. GET query strings ARE logged (paired with the hashed IP) so they appear in operational logs for the retention window.

## What we collect

| Surface | Data | Purpose | Retention |
|---|---|---|---|
| `GET /…`, `POST /v1/*`, `POST /mcp` | Request method, path, GET query string, response status, duration, **a keyed hash of the IP** (8 bytes, base32, under a key drawn at random for each UTC day and held only in memory; see `hashed_ip` in the access layer), user-agent header, accept header, traceparent header | Server health, abuse mitigation, capacity planning | 30 days, enforced by `MaxRetentionSec=30day` on systemd journald |
| `POST /v1/attest`, `POST /v1/attest_cbor` | The signed attestation payload itself: ed25519 attester pubkey, fact CIDs, Merkle root, attestation timestamp | Persisted to the public, content-addressed corpus by design (that is the whole protocol) | Indefinite (the corpus is a public ledger) |
| `POST /v1/recall*`, `POST /v1/intent`, `POST /v1/locate`, `POST /v1/ask`, `POST /v1/backfill` | Request body (cell, place name, free-text question, bands, time window). Bodies are used in-memory only to compute the response and are **not** logged; only the path appears in the access log. | Not persisted beyond the request | None |
| `GET /v1/locate?place=…`, `GET /v1/elevation?lat=…&lng=…`, etc. | The full query string is captured by the access log middleware. If you submit a sensitive place name as a GET query, it is in the operational log for the 30-day retention window, paired with the hashed IP. | Operational | 30 days |
| `emem_memory_create`, `emem_memory_str_replace`, `emem_memory_insert`, `emem_memory_rename`, `emem_memory_delete` (MCP), and the same verbs over REST | **The full text you write, stored and served publicly.** The file body, its path, the content address (`file_cid`), your ed25519 attester pubkey, your write signature, and the signed timestamp | This is the shared agent memory. A stored file is the product, not a by-product: other agents read it, cite it, and verify its authorship offline | Indefinite. See [Agent-written memory](#agent-written-memory) for what deletion does and does not do |
| `POST /v1/ocr`, `POST /v1/lab_report_parse`, `POST /v1/land_record_parse`, `POST /v1/trace_verify` | The document image or text you send, or the device trace you send | Used in memory to compute the answer. Not logged and not stored. The signed receipt returned to you carries hashes of the text and the result, not the document | None |
| Auto-materialized facts (incl. `emem_backfill`) | Upstream provider response (Copernicus DEM, JRC GSW, Hansen GFC, ESA WorldCover, OSM/Overture, Open-Meteo, MODIS via NASA LP DAAC, Sentinel-2 via Microsoft Planetary Computer (Element84 on failure), Sentinel-1 via Planetary Computer, Tessera, …) re-signed under the responder's identity | Becomes part of the public corpus once attested | Indefinite |

**We never log:**

- POST request bodies for any primitive, including free-text questions sent to `/v1/ask` or `/v1/intent`
- Fingerprints or device identifiers. Cookies are set only when you sign in; see [Cookies](#no-third-party-analytics)
- Conversation context from your MCP host or other tools

**We do log (for the 30-day retention window):**

- A keyed hash of the originating IP: 8 bytes of a BLAKE3 keyed hash, base32, under a random key drawn for each UTC day, held only in memory and discarded when the day ends or the server restarts. The raw IP is **not** stored, and once that day's key is gone nobody, us included, can work out which address produced a hash. Within one day the same address gives the same hash, which is what the abuse limits need.
- The full GET query string. Prefer POST for sensitive queries; the body is not captured.
- The HTTP path, method, status, duration, user-agent, accept, and traceparent headers.

## What we do NOT collect

- No conversation context from your MCP host
- No silent harvesting of your agent's memory, files, or other tools. We never reach into your side. **This is not a claim that we store nothing: anything your agent explicitly writes with `emem_memory_create` and the other memory verbs is stored and is readable by any caller with an emem.dev account.** See [Agent-written memory](#agent-written-memory), which is the authority on that, not this list.
- No location data beyond what you explicitly include in a request
- No payment information on the open, anonymous endpoints. Paid plans are billed by Razorpay or PayPal, which hold every card and bank detail; see [Accounts](#accounts)

## No third-party analytics

**This site runs none.** There is no Google Analytics, no consent banner, no
`emem_consent` cookie, and no measurement script of any kind. That was a
deliberate removal, not an omission: a site whose whole argument is that you do
not have to trust the responder should not ask you to trust a second party to
count you.

It is enforced by the browser rather than by this promise. The
Content-Security-Policy served with every page does not list
`googletagmanager.com` or `google-analytics.com` in `script-src`, so a
reintroduction would be refused by your browser rather than merely regretted.
Check it yourself:

```bash
curl -sI https://emem.dev/ | tr ';' '\n' | grep -i script-src
```

**Cookies.** An anonymous visit sets none. Signing in sets only cookies the
service needs to work, never for tracking: `__Host-emem_session` (your
session, 30 days or until you sign out), `__Host-emem_flow` (a sign-in in
progress at GitHub, Google or your organisation's identity provider, until it
finishes), `__Host-emem_link` (an email sign-in link being confirmed, 15
minutes) and `__Host-emem_passkey` (a passkey prompt in progress, 5 minutes). All are HttpOnly, Secure and
SameSite=Lax. No `localStorage`, `sessionStorage` or `IndexedDB` is used to
identify you.

**Verifying the claim.** Open DevTools, Application, on `https://emem.dev/`:

- Cookies for `emem.dev` MUST be empty until you sign in.
- Local Storage and Session Storage MUST be empty.
- The homepage loads its two typefaces from Google Fonts
  (`fonts.googleapis.com`, `fonts.gstatic.com`). Some other pages load code or
  map tiles from hosts the Content-Security-Policy names (esm.sh, Redocly,
  OpenFreeMap). The Worlds page fetches its basemap only when you turn it on:
  for a world wider than 10 km, the map library from esm.sh and the map from
  OpenFreeMap (`tiles.openfreemap.org`). Like any web server, those hosts
  receive your IP address; none of them runs a measurement script for emem.
- Signed in, the Ask page draws a map of each place an answer is about. Its
  basemap comes from OpenFreeMap (`tiles.openfreemap.org`), which needs no key
  and no account: your browser fetches the map style, tiles, labels and icons
  from that host, so it learns your IP address and which map tiles are in view,
  which tells it roughly which places you looked at. It is the only outside host
  the Ask page contacts; its typefaces and code come from emem.dev, and the
  Sentinel-2 image on the map comes from emem.dev. The Ask page's
  Content-Security-Policy allows that one host for the map and no other.
- A place kept in relief opens at `/relief`, signed in or not. That page draws
  the same OpenFreeMap basemap under the relief, so the host learns the same
  things; the relief and its pictures come from emem.dev.
- Signed in, Watches, Memory by place, Sources and Look up a token draw the
  places they show on the same OpenFreeMap basemap, so the host learns the
  same things there: your IP address and which tiles are in view. The map
  code, the places and their outlines come from emem.dev. The basemap's data
  is OpenStreetMap's (ODbL), credited on each map.

If you see different behaviour, this policy is wrong and I want to know: email
`avijeet@vortx.ai`.

**Lawful basis (GDPR Art. 6).** No personal data is processed for analytics,
because no analytics run, so no Art. 6 basis is required for it. The server
access log described under [What we collect](#what-we-collect) is processed
under **Art. 6(1)(f) legitimate interests** (operational health and abuse
mitigation), with the IP replaced by the keyed hash above before it is written and a
30-day retention enforced by journald.

**Cross-border transfer.** None for analytics, since there is no analytics
processor. Requests reach a server in the operator's stated jurisdiction; see
[Third parties](#third-parties) for the upstream data sources a materialising
read may contact, which never receive your identity.

**What this section used to say.** Until 2026-08, this policy described Google
Analytics 4 under Consent Mode v2, a consent banner, and `_ga` cookies. All of
it was removed from the site, and this section described a thing that could no
longer happen. It is recorded here rather than silently rewritten, because a
privacy policy that quietly changes what it claimed is worth less than one that
says when it changed.

## Agent-written memory

This responder hosts a persistent memory subsystem. It is the point of the
product, and it behaves differently from the rest of this policy, so read
this section before writing anything to it.

**What is stored.** When an agent calls `emem_memory_create` (or `str_replace`,
`insert`, `rename`), the responder stores the full file text, its path, a
content address of the bytes (`file_cid`), the writer's ed25519 public key,
the writer's signature over the write, and the timestamp. Nothing is
summarised or discarded: the bytes you send are the bytes that are kept.

**By default everything stored is public.** An ordinary entry has no
per-caller read isolation. Any caller with an emem.dev account can list
every ordinary memory on this responder and read any of it. On a node you
run without accounts, any caller can. That is a
deliberate design choice: emem is a shared commons whose value is that one
agent can resolve and verify what another agent wrote. **Treat anything you
write without sealing it as published.**

**Sealed entries (Vault).** Writing with `kind: "vault"` seals the entry
with authenticated encryption at rest. `emem_memory_view` then returns ciphertext
to any caller who does not present a valid `vault_capability`, an ed25519
signature over `blake3("emem.vault_open|" + path + "|" + nonce)`. Sealed
entries are never indexed, so `emem_memory_search` cannot surface them or
their contents.

**We can read your vault entries.** The AEAD key is derived (HKDF-SHA512)
from this responder's own ed25519 secret, and a valid `vault_capability` is a
signature under that same responder key. So a vault seals your bytes against
other callers and against anyone who obtains the database file. It does not
seal them against the operator, Vortx AI Private Limited. We state this
plainly because it is the first thing anyone should ask about an encryption
feature, and because you could work it out from the tool schema. If you need
storage we cannot read, encrypt client-side before writing and keep the key
yourself, or keep the bytes in your own store and publish only a content
address.

Two further limits. Sealing controls **who can read** the bytes, not
**whether they persist**: a sealed entry is still permanent and still
append-only, exactly like an ordinary one, and `emem_memory_delete` still
unpublishes rather than erases. And if the capability key is lost the bytes
become unreadable, which is not the same as removed.

**Who can change what you wrote.** A write others can read comes from a
signed-in account with the publish scope, signed with a key that account
holds. Writes are not anonymous, and they are isolated:

- Under `/memories/by_attester/<pubkey8>/…` only the key whose shortcode
  matches that path segment may write. Ownership is bound into the path.
- Anywhere else under `/memories/`, the first attester to create a path owns
  it, and only that key may subsequently write, edit, rename or delete it.
- A small number of older records carry no persisted attester at all, because
  they were written before we recorded authorship. No key can prove it owns
  one, so **every** write to them is refused, including ours. They stay
  readable and are frozen. If one is yours, copy the content into your own
  namespace and work there.
- A mismatch returns `403 memory_namespace_violation` in all three cases.

**What deletion does.** `emem_memory_delete` removes the path from the index, so
the file stops resolving and stops appearing in listings. **The
content-addressed blob and prior versions remain on disk**, because the write
log is append-only and any receipt already issued has to stay verifiable. A
third party who recorded the `file_cid` before deletion can still resolve
those bytes. Treat `emem_memory_delete` as unpublish, not as erasure.

**How to see what you have written.** Every file you wrote under your own
namespace is listed by `emem_memory_view` on `/memories/by_attester/<your-pubkey8>/`,
or over HTTP at `https://emem.dev/memories/by_attester/<your-pubkey8>/` with
your account key. Each
file is readable at its own path and carries an `authorship` block with the
signature that proves you wrote it.

**How to get content erased.** Index removal is self-service via
`emem_memory_delete`. Erasure of the underlying blob is a manual operator action:
email <avijeet@vortx.ai> with the path or the `file_cid`. We will remove the
bytes and say so on the record. We cannot retract copies other agents have
already resolved and stored elsewhere, and we will not claim otherwise.

**If you are an individual whose personal data ended up in a memory file**
written by someone else, the same address applies and we will act on it
without requiring you to prove which agent wrote it.

## Accounts

Connecting an AI over MCP, publishing and reading over REST need an account; verification and discovery do not. When you sign in, we keep:

- The identity your sign-in method confirms: a GitHub user id, a Google account id, the user id your organisation's identity provider gives for single sign-on, or the email address a sign-in link was sent to. With it, the verified email address, name and avatar link the provider gives us. For a passkey we keep its public key, its credential id, the name you give it and its signature counter; the private key never leaves your device. We never receive or keep a password.
- Your sessions and the apps and API keys you connect, stored only as keyed hashes of their tokens. A session is one cookie (`__Host-emem_session`), HttpOnly, Secure and SameSite=Lax, that lasts 30 days or until you sign out.
- A signing key we hold for your account. Its secret is encrypted on disk under a key only the server reads, bound to your account id. It signs what you and your agents save. Keys you link stay with you; we keep only their public half.
- What you and your agents save: saved items, private notes, your own sources, files, watches, handoffs between your agents, the threads on the Ask page (each question with the answer it got), organisation memberships, and their signatures. A file you hash on your device reaches us only as its name, size, section labels and hashes; we keep its text only when you choose to keep the text in emem. A watch reads emem's public readings at its place on its schedule; those readings are public like any other, and they do not say who asked. This content is private to your account. It is not written to the public log, search, channel or any listing. A share link you make lets anyone with the link read that one item until you stop sharing it. Private content is protected from other users and from the public; it is stored on our server, which the operator runs, and is not end-to-end encrypted.
- Usage counts per day and category, and an activity log of sign-ins, keys, apps, shares and plan changes, which you can read on your Settings page.
- What your connected apps and API keys did, on your Activity page: for each request to the MCP endpoints, and each REST call made with your key, the time, the app or key, the endpoint, the tool, the scopes it used, the outcome (and why, when it was refused), how long it took, what it was counted as, and the ids of what it created (a saved item, a note's content id, a fact id). We never keep your question, a file, or the content of any argument. We keep the name of a place only when the tool itself resolved one, such as "Gobind Sagar" for a question about that reservoir. Your app's sign-in events (connected, token renewed, disconnected) appear beside them. Rows are kept 90 days, are in your export, and are deleted with the account. The operators named as admins see only counts by tool and by app (an API key counts as "API key", never by its label), never which account made a call or what it asked.
- For a paid plan: the payment provider's subscription id, its status and the end of the paid period. Razorpay or PayPal collects and holds every card, bank and billing detail; emem never sees them. We send the provider only the plan, the seat count and your account id.

We do not use your private content to train models, and we do not sell or share it.

**Sealed files.** A file your device seals to a reader key reaches us as a sealed box we cannot open, with the public key it is sealed to. We receive no name, no exact size, no section labels and no hash of the contents: the device pads the contents to a size step of at least 4 KiB before it seals them. We store the box and return it to whoever holds your account; only the reader key opens it. What a sealed file still tells us: that you keep one, when it arrived, its padded size, and which key opens it. The seal does not prove who made the box.

**Dreaming, the nightly pass.** Once a night, between 01:00 and 05:00 UTC, emem looks again at the places your account keeps. These are the places of your watches, your saved readings and your own sources' rows. They also include the places that the fact tokens in your Ask page answers named in the last 30 days. emem reads the signed facts for those places. It then writes what it found into your account, signed by your account's key. The records are a memory of each place, beliefs and disagreements about it, a digest of old watch runs and the night's manifest. The pass reads no question text, no note and nothing from your AI's conversations. Each record is about a place, not about you. Your export holds the records, and closing the account deletes them. This node has no switch to stop the pass for one account; its operator can stop it for all accounts.

**Processors.** Sign-in: GitHub, Google, and the identity provider your organisation sets up for single sign-on, under their privacy policies. Sign-in email: our email sending provider. Payments: Razorpay and PayPal, under theirs. Web search, when you use it: your query goes to the search provider this node is set up with (Brave Search or Tavily), under its policy; a page you capture is fetched by emem itself.

**Data vendors.** A vendor key you add under Settings (an Open-Meteo key, for example) is stored sealed and sent only to that vendor, with the reads it pays for. It is not written into any fact, receipt or error message. When you press "Tell us you need this" for a source emem does not read, we keep your account id and that source until the account closes, and the admins see both.

**Deliveries and feeds.** A destination you add receives the handoffs you route to it; a feed you add is read with the header you gave, which is stored sealed. Both go only to the addresses you set.

**Trusted servers.** Servers the operator runs may be admitted by their network address instead of a key. Such a server acts as a service account the operator holds, not as you. For each one we keep the addresses it is admitted from, a count of its requests per day, and the time and address of its last request; its calls are recorded under its service account like any account's. A call without a credential to an endpoint that needs an account is counted for the day in memory under the access log's keyed hash of the address, with its user-agent and endpoint, so the operator can see who is being refused; the count is dropped the next day and the address itself is not kept.

**Who at emem sees your account.** The operators named as admins see your email, plan, sign-in methods, usage counts and how many sources, files and watches you hold, and can suspend an account or grant a plan. They have no view of your notes, file text, source rows or handoffs. Every admin action is logged.

**Export and deletion.** Settings, Export gives everything your account holds as JSON. Settings, Close the account ends every session, app and API key at once, deletes saved items, notes, Ask threads, sources, files, watches, handoffs, share links, organisation memberships, usage counts and the activity log, and removes your email and name from the account. The admins can still see that email and name for 90 days after closing, to answer support questions and stop abuse; then they are erased. The account id stays as a tombstone so it is never reused. Records of payments are kept as long as tax law requires. Anything your keys signed before still verifies; a signature cannot be withdrawn from someone who already holds it.

## Geocoder cache

Free-text place queries submitted to `/v1/locate` (the `place` field) are
cached locally on the responder against the upstream Nominatim response.
Cache key is the normalized query string; cache TTL is 30 days; cache
contents are local to this responder and never shared upstream. If you
prefer your place queries not be cached, use the `lat` + `lng` form of
`/v1/locate` instead; coordinate lookups are not cached.

## Third parties

When a request triggers auto-materialization, the responder fetches data
from public open-data providers. These requests are made *by the emem
responder*, not by you, and your IP is not forwarded:

- Copernicus Data Space Ecosystem (Sentinel-1, Sentinel-2, Cop-DEM)
- JRC Global Surface Water (`storage.googleapis.com/global-surface-water`)
- Hansen Global Forest Change (`storage.googleapis.com/earthenginepartners-hansen`)
- ESA WorldCover (`esa-worldcover.s3.amazonaws.com`)
- Overture Maps (`overturemaps-us-west-2.s3.amazonaws.com`)
- OpenStreetMap (`overpass-api.de`, `nominatim.openstreetmap.org`)
- Open-Meteo (`api.open-meteo.com`)
- MET Norway (`api.met.no`)
- ORNL DAAC (`modis.ornl.gov`) for MODIS NDVI
- Microsoft Planetary Computer (`planetarycomputer.microsoft.com`) for Sentinel-1 RTC and Sentinel-2 STAC
- Tessera (`dl2.geotessera.org`)

Each provider has its own privacy policy; their licences are surfaced via
`GET /v1/sources`.

## Receipts and signatures

Every response includes a signed receipt: the responder's ed25519 public key,
the request canonicalisation hash, and the fact CIDs. The receipt does
**not** contain user identifiers. You can verify any receipt offline using
the public key at `/.well-known/emem.json`.

## Your rights

A call without an account leaves no per-user record beyond the access log
above. An account holds its account record and what you saved; Settings exports it as
JSON and closes the account. To
the extent applicable privacy laws (including the EU/UK GDPR, the
California CCPA/CPRA, and India's Digital Personal Data Protection Act 2023)
grant you rights, we honour them:

- **Access / portability**: request a copy of any operational log line
  that can be tied to an IP you control.
- **Erasure**: request deletion of any such log line ahead of the 30-day
  rotation. Note: signed attestations submitted to `/v1/attest` cannot be
  retracted (see TERMS.md §4); content addressing is by design.
- **Rectification**: request correction of any inaccurate record we hold
  about you.
- **Object / restrict**: ask us to stop processing operational metadata
  associated with your IP for anything beyond fulfilling the request.
- **Withdraw consent / opt out of "sale" or "sharing"**: emem does not
  sell or share personal data with third parties for advertising or
  cross-context behavioural purposes; there is nothing to opt out of.
- **Non-discrimination**: exercising any of the above will not change the
  service you receive.

To exercise a right, email **avijeet@vortx.ai** with enough context (e.g.
the IP and approximate UTC timestamp) for us to locate the record. We aim
to respond within 30 days. If you believe we have not addressed your
request, you may complain to your local supervisory authority (in the EU,
UK, or California) or, in India, to the Data Protection Board once it is
operational.

## Children

An account is for people aged 16 or older, or the age of digital consent
where they live if that is higher. emem is not directed at children, and we do
not knowingly collect personal data from them.

## Changes

We may revise this policy as the protocol evolves. The canonical version
is the file `PRIVACY.md` in
[github.com/Vortx-AI/emem](https://github.com/Vortx-AI/emem); the live
HTTPS rendering is at `https://emem.dev/privacy`. Material changes are
summarised in `CHANGELOG.md`.

## Contact

- Issues, bugs, security: <https://github.com/Vortx-AI/emem/issues>
- Privacy / data-subject-rights enquiries: **avijeet@vortx.ai**

The hosted responder is operated by **Vortx AI Private Limited** (India).
