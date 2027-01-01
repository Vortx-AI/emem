# emem Privacy Policy

_Last updated: 2026-12-29_

emem is an open, content-addressed protocol that returns signed facts about
geographic cells. This document describes the data the **canonical responder**
operated by **Vortx AI Private Limited** (India) at `https://emem.dev`
collects, processes, and retains. [Where our servers are](#where-our-servers-are)
also names our second public node. Self-hosted emem deployments are governed by their own operators
and are out of scope.

## Tl;dr

- **Connecting an AI needs an account, and so does reading.** Connecting an AI over MCP (`/mcp`, `/mcp/full`) needs a signed-in account (a passkey, an email link, your organisation's single sign-on, GitHub or Google), and so does publishing anything others can read. Since 1 December 2026, reading over REST needs one as well, and we may require an account for any other endpoint. Verification and discovery stay open: the responder's public key, the transparency log, and content fetched by its exact content id. A call made with an account is recorded under that account (see [Accounts](#accounts)); a call made without one leaves only the access log line below.
- **Nothing is published without a signed-in account.** A connected AI's notes are private to its account. A note written with your own key, and anything else others can read (an entity, a derivation, a bundle the server keeps, an attestation), needs an account with the publish scope, and is then public: the memory verbs persist the full file text indefinitely, readable by any caller with an emem.dev account. Writing with `kind: "vault"` seals the entry against other callers, though not against us: the key derives from this responder's own identity, so the operator can read vault plaintext. Sealed or not, it is permanent, and deletion unpublishes rather than erases. See [Agent-written memory](#agent-written-memory).
- We do not sell or share user data with third parties for advertising.
- We log every request server-side (path, GET query string, status, duration, user-agent, a keyed hash of the IP). [The access log](#the-access-log) says how long the lines stay. For account pages we log the path without its query, and for share links neither the link nor its token, because those carry sign-in codes, invites and your own searches. **We run no third-party analytics at all** and set no cookies unless you sign in, when one session cookie is set (see [Accounts](#accounts)). See §"No third-party analytics" below, which tells you how to check that rather than asking you to take it.
- The responder logs request metadata (timestamp, hashed IP, user-agent, path, query string, status, duration) for operational health and abuse mitigation.
- The access log holds no POST request bodies. GET query strings ARE logged (paired with the hashed IP). Some other service messages can hold words from a request; see [The access log](#the-access-log).

## What we collect

| Surface | Data | Purpose | Retention |
|---|---|---|---|
| `GET /…`, `POST /v1/*`, `POST /mcp` | Request method, path, GET query string, response status, duration, **a keyed hash of the IP** (8 bytes, base32, under a key drawn at random for each UTC day and held only in memory), user-agent header, accept header, traceparent header | Server health, abuse mitigation, capacity planning | See [The access log](#the-access-log) |
| `POST /v1/attest`, `POST /v1/attest_cbor` | The signed attestation payload itself: ed25519 attester pubkey, fact CIDs, Merkle root, attestation timestamp | Persisted to the public, content-addressed corpus by design (that is the whole protocol) | Indefinite (the corpus is a public ledger) |
| `POST /v1/recall*`, `POST /v1/intent`, `POST /v1/locate`, `POST /v1/ask`, `POST /v1/backfill` | Request body (cell, place name, free-text question, bands, time window). Bodies are used to compute the response and are **not** in the access log; only the path is. For other service messages, see [The access log](#the-access-log). | Computing the answer | A typed place name: see [Geocoder cache](#geocoder-cache). The question behind a `context_id`: 30 minutes, in memory. With an account, see [Accounts](#accounts) |
| The steps of an answer from `POST /v1/ask` and `emem_ask` (`emem:state:` addresses) | For each step after the first: the topics, the bands, the recipes, the computed values, and the ids of the facts it used, which lead to the place. Also the address of the step before it. Not the words of your question, not your account. The first step holds your words and the place: it is in the answer only and we do not store it. Records made before this row was in the notice can also hold the words of a question; we are removing those records. A removed one no longer opens. Its bytes can stay in unused space of the database file until that space is used again, and for up to 7 days after the removal we keep a copy that only the operator can open | Anyone who has the address of a step can read it again with `GET /v1/state/{cid}` and check it | No end date. A question you choose not to keep, and an encrypted one, leaves no such record |
| `GET /v1/locate?place=…`, `GET /v1/elevation?lat=…&lng=…`, etc. | The full query string is captured by the access log middleware. If you submit a sensitive place name as a GET query, it is in the access log, paired with the hashed IP. | Operational | See [The access log](#the-access-log) |
| `emem_memory_create`, `emem_memory_str_replace`, `emem_memory_insert`, `emem_memory_rename`, `emem_memory_delete` (MCP), and the same verbs over REST | **The full text you write, stored and served publicly.** The file body, its path, the content address (`file_cid`), your ed25519 attester pubkey, your write signature, and the signed timestamp | This is the shared agent memory. A stored file is the product, not a by-product: other agents read it, cite it, and verify its authorship offline | Indefinite. See [Agent-written memory](#agent-written-memory) for what deletion does and does not do |
| `POST /v1/ocr`, `POST /v1/lab_report_parse`, `POST /v1/land_record_parse`, `POST /v1/trace_verify` | The document image or text you send, or the device trace you send | Used in memory to compute the answer. Not logged and not stored. The signed receipt returned to you carries hashes of the text and the result, not the document | None |
| `POST /v1/guard/verdict`, `emem_guard_verdict` | The text you send to be checked | Used in memory to compare its citations and numbers with signed records. A place name in it can go to an outside geocoder (see [Third parties](#third-parties)) | The text: none. If your organisation keeps a list of checks, one row without the text: see [Accounts](#accounts) |
| Auto-materialized facts (incl. `emem_backfill`) | Upstream provider response (Copernicus DEM, JRC GSW, Hansen GFC, ESA WorldCover, OSM/Overture, Open-Meteo, MODIS via Microsoft Planetary Computer or ORNL DAAC, Sentinel-2 via Microsoft Planetary Computer (Element84 on failure), Sentinel-1 via Planetary Computer, …) re-signed under the responder's identity | Becomes part of the public corpus once attested | Indefinite |

**We never log:**

- POST request bodies in the access log, including free-text questions sent to `/v1/ask` or `/v1/intent`
- Fingerprints or device identifiers. Cookies are set only when you sign in; see [Cookies](#no-third-party-analytics)
- Conversation context from your MCP host or other tools

**We do log:**

- A keyed hash of the originating IP: 8 bytes of a BLAKE3 keyed hash, base32, under a random key drawn for each UTC day, held only in memory and discarded when the day ends or the server restarts. The raw IP is **not** stored, and once that day's key is gone nobody, us included, can work out which address produced a hash. Within one day the same address gives the same hash, which is what the abuse limits need.
- The full GET query string. Prefer POST for sensitive queries; the body is not captured.
- The HTTP path, method, status, duration, user-agent, accept, and traceparent headers.

## The access log

**How long it is kept.** The lines are in three places on our server. The system journal deletes lines after 30 days, or sooner when it is full. The system's text log starts a new file each day, and a file is deleted when it is 30 days old, so a line can stay there for about 31 days. Its files from before 25 December 2026 hold up to a week each; the last of them goes by 22 January 2027, and until then a line can be up to 37 days old. The running program's own output has no limit in days: it goes when that program is restarted or replaced, which each release does.

**Finding one line.** The hash of your address can be matched only on the same UTC day, and only until the server restarts, because the key is then gone. After that we cannot tell which lines are yours, and we do not delete single lines.

**Words you sent.** The access log line holds no POST body. Other service messages can hold words from a request. We know of two: a place name, when a search is answered from the outlines of administrative areas, and the error text of a tool call that failed, which can repeat what was sent. These two do not hold your account or the hash of your address. They are kept in the same log files.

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
- Local Storage and Session Storage MUST be empty until you sign in or choose
  a colour theme.
- Signed in, the app keeps some things in this browser only: your colour theme
  and page choices, your marks in Review, whether you encrypt your questions, the
  key this browser uses for encrypted questions, and, for files, the keys that open
  your sealed files, the owner tags this device has seen, and the words of files
  emem cannot read, encrypted, so you can search them here. The keys and those words
  are not sent to emem. Removing a file on this device deletes its words here;
  its id and owner tag stay, so a swapped copy is noticed. Signing out removes none
  of this: on a shared computer, someone who can use your browser profile can reach
  it. Clearing the site's
  data deletes all of it, the keys too, so save the recovery file first.
- The website, the docs and the pages that the server itself makes, the sign-in
  page among them, load their typefaces from emem.dev. (Changed on 28 December
  2026: before, some of the server's pages loaded them from Google Fonts.) Some
  other pages load code or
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
- Signed in, Map and its 3D view, Watches, Memory by place, Sources and Look up a token draw the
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
mitigation), with the IP replaced by the keyed hash above before it is written. The lines are
kept as [The access log](#the-access-log) says.

**Cross-border transfer.** None for analytics, since there is no analytics
processor. Using emem sends your data to the United States: see
[Where our servers are](#where-our-servers-are). See
[Third parties](#third-parties) for the upstream data sources a materialising
read may contact, which never receive your identity.

**What this section used to say.** Until 2026-08, this policy described Google
Analytics 4 under Consent Mode v2, a consent banner, and `_ga` cookies. All of
it was removed from the site, and this section described a thing that could no
longer happen. It is recorded here rather than silently rewritten, because a
privacy policy that quietly changes what it claimed is worth less than one that
says when it changed.

## Where our servers are

| Place | What runs there | Your data |
|---|---|---|
| United States (Northern Virginia) | emem.dev, on one server rented from Amazon Web Services | Every account, and everything you store in emem. The copies we make of the accounts are on the same server |
| European Union (Stockholm) | eudr.dev, our separate product for the EU Deforestation Regulation, on its own server at Amazon Web Services | No emem account, and nothing you store in your emem account |

**There is no choice of region.** emem.dev keeps accounts and what they hold in the United States, for every
customer and on every plan. A server of ours in another place does not change that.

Our second public node, `https://vortx-ai-emem.hf.space`, runs at Hugging Face. It signs with its own key. Hugging Face
receives your IP address and your request when you use it.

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
- What you and your agents save: saved items, private notes, your own sources, files, watches, handoffs between your agents, the threads on the Ask page (each question with the answer it got), organisation memberships, and their signatures. A file you hash on your device reaches us only as its name, size, section labels and hashes; we keep its text only when you choose to keep the text in emem. A watch reads emem's public readings at its place on its schedule; those readings are public like any other, and they do not say who asked. A map file or CSV you open under Watched places is read by your browser and is not uploaded: we receive the point of each place you choose to read, the outline of an area when you choose to read across it, and also the name of a place when you start a watch there. This content is private to your account. It is not written to the public log, search, channel or any listing. A share link you make lets anyone with the link read that one item until you stop sharing it. Private content is protected from other users and from the public; it is stored on our server, which the operator runs, and is not end-to-end encrypted. A sealed file is the one exception (see below).
- Your private forecast decks, the forecasts you commit to them and their scores. They are on no board, list or feed. emem's public log gets one salted entry at a time for everybody's private forecasts together. It does not show how many there were, your name, the place or the forecast. Forecasts made before this change have an entry each. Deleting a deck or closing the account deletes the forecasts and their scores; the fingerprints stay in the log.
- Usage counts per day and category, and an activity log of sign-ins, keys, apps, shares and plan changes, which you can read on your Settings page.
- What your connected apps and API keys did, on your Activity page: for each request to the MCP endpoints, and each REST call made with your key, the time, the app or key, the endpoint, the tool, the scopes it used, the outcome (and why, when it was refused), how long it took, what it was counted as, and the ids of what it created (a saved item, a note's content id, a fact id). We never keep your question, a file, or the content of any argument. We keep the name of a place only when the tool itself resolved one, such as "Gobind Sagar" for a question about that reservoir. Your app's sign-in events (connected, token renewed, disconnected) appear beside them. Rows are kept 90 days, are in your export, and are deleted with the account. The operators named as admins see only counts by tool and by app (an API key counts as "API key", never by its label), never which account made a call or what it asked.
- When an organisation you belong to turns on its claim guard and your agent checks an answer with your key: a row on the organisation's list with the time, which check ran, the outcome, the token of the public emem reading, and our signature. The row never holds the text, the prompt or your name. The organisation's owners and admins read the list; its Organisation page tells every member what it holds. A token names a place, and in a small organisation a time can point to a person. We also keep the last day your agents used that guard and show it only in a count; your export has it, and it is deleted when you leave. Rows are kept 90 days and are deleted with the organisation or when an admin turns the list off.
- For a paid plan: the payment provider's subscription id, its status and the end of the paid period. Razorpay or PayPal collects and holds every card, bank and billing detail; emem never sees them. We send the provider only the plan, the seat count and your account id.

We do not use your private content to train models, and we do not sell or share it.

**Sealed files.** A file your device seals to a reader key reaches us as a sealed box we cannot open, with the public key it is sealed to. We receive no name, no exact size, no section labels and no hash of the contents: the device pads the contents to a size step of at least 4 KiB before it seals them. We also receive an id the device chose and an owner tag, a check value we cannot make or verify; with it your device does not open a box that you did not seal for that file, unless you read the warning and open it anyway. We store the box and return it to whoever holds your account; only the reader key opens it. What a sealed file still tells us: that you keep one, when it arrived, when it is fetched, its padded size (within about 6 %), and which key opens it. The seal alone does not prove who made the box; the owner tag does, on your own devices. A file sealed before owner tags has none, and its page says so. Records made before 21 December 2026 also held the exact size and the hash of each section; the server replaces them with the new kind when it starts. The page that seals the file comes from emem, so you trust emem to serve honest code. A sealed note or a sealed copy of an Ask thread is such a file, name included; we cannot tell it from any other. Notes and threads that you did not seal are readable to us. When you seal one that we already hold, we keep the readable one until you delete it. After that, a backup made before can hold it for some time, and deleted bytes can stay in our database file until their space is used again. Saved readings, files and place memories made from a thread stay, and an AI model may have read a question when you asked it. From the time and the size we can tell which sealed file was that note or thread, but not what is in it. When you search your notes and have sealed ones, the words stay on your device unless you tick the box that sends them to us for the readable notes.

**Messages from your devices (preview).** A device you add in Files can send a sealed message: numbers computed from a picture, a short text, or a list of numbers. emem holds the key that opens these messages, so emem reads what is in them. A separate program holds that key and works on the computed numbers; the server that keeps your files receives the answer, with the picture's width and height, or the text or list itself. For a picture we receive the computed numbers, the picture's width and height, and the device's own time; we do not receive the picture, but much of a picture can be worked out from such numbers. We keep the answer, the text or the list as a file in your account, with the device's public key, the name you gave it, and the size and hash of the message. For 48 hours and 10 minutes we also hold the answer under the hash of the message, so that the same message sent again gets the same answer; it goes when you remove the file. The numbers computed from a picture are not kept after the answer. The encryption is what keeps them from others; splitting the model gives no privacy. This encryption is not yet reviewed by an outside expert, so do not send secrets. You add and remove devices on the website only, signed in. Removing a device stops it from sending at once, and Files says "being removed" until the rest below is done; a message that is on its way in that moment can still pass. The list of your devices, with the public keys of removed ones, stays until you close the account; your export holds it, and closing the account deletes it. What stays after that, for a device that no other account holds: its public key, on a list of devices to forget, and a small file with the highest message number it used, whose name is a keyed hash of that key. They keep an old message from being used again. emem deletes both within an hour after the last key that opened a message of this device has ended, at most ten days after closing or removal, or as soon after that as the program that opens messages runs again. The activity log of a closed account, which holds the first eight characters of the key, goes with the rest of that log. Backups keep these records as long as they keep everything else.

**Encrypted questions in Ask (preview).** When you choose Encrypt, your browser seals the question to a key that emem holds, so emem opens and reads it to answer you. The words of the question and of the answer go into no thread, search, activity list or log, and to no AI model. We count the question against your plan like any other read. Unless you choose Held readings only, emem asks its data sources about the coordinates, and a new reading of the place joins the public signed record, without your question or your account. We keep the answer for 48 hours and 10 minutes, sealed to a key that only the page has, or until you delete it. The browser that asks joins the list of your devices, with its public key, the time of its last message and how many it sent. On the way, the size shows whether a sealed picture went beside the question, and very long answers show roughly how long they are. This encryption is not yet reviewed by an outside expert, so do not send secrets.

**Dreaming, the nightly pass.** emem has paused this pass for now (since December 2026): no pass runs, and what earlier passes wrote stays in your account. When it runs, it works like this. Once a night, between 01:00 and 05:00 UTC, emem looks again at the places your account keeps. These are the places of your watches, your saved readings and your own sources' rows. They also include the places that the fact tokens in your Ask page answers named in the last 30 days. emem reads the signed facts for those places. It then writes what it found into your account, signed by your account's key. The records are a memory of each place, beliefs and disagreements about it, a digest of old watch runs and the night's manifest. The pass reads no question text, no note and nothing from your AI's conversations. Each record is about a place, not about you. Your export holds the records, and closing the account deletes them. You can turn the pass off for your account under Settings, Dreaming; what earlier nights wrote stays until you close the account. The node's operator can stop it for all accounts.

**Processors.** Hosting: Amazon Web Services runs the server that holds what the service stores. Language model: Gemma, on Amazon Bedrock in the United States. It is asked only when a request wants text written by a model: an answer with `model` set or a reasoning call sends your question and the readings found for it, and `/v1/explain` sends the place and the signed answer. The text of an explanation is kept on our server, without your account, so that the same explanation is not written twice; no time limit is set. A public note addressed to emem's own agent is read by the same model to write the reply. Vision model: a picture you send in an agent-to-agent (A2A) message goes, with your question, to a separate model service that we choose, which can run on another server. By default the model is NVIDIA Cosmos3-Edge. If you send the address of a picture, emem first reads the picture from that address. Sign-in: GitHub, Google, and the identity provider your organisation sets up for single sign-on, under their privacy policies. Sign-in email and emails about places: our email sending provider. Payments: Razorpay and PayPal, under theirs. Web search, when you use it: your query goes to one search provider, under its policy. That is the provider whose key you added under Settings (Brave Search, Tavily, Exa or SerpApi, which asks Google), or, if you added none, the one this node is set up with (Brave Search or Tavily); a page you capture is fetched by emem itself.

**Data vendors.** A vendor key you add under Settings (an Open-Meteo key, for example) is stored sealed and sent only to that vendor, with the reads it pays for. It is not written into any fact, receipt or error message. When you press "Tell us you need this" for a source emem does not read, we keep your account id and that source until the account closes, and the admins see both.

**Deliveries and feeds.** A destination you add receives the handoffs you route to it; a feed you add is read with the header you gave, which is stored sealed. Both go only to the addresses you set.

**Emails about places.** On a watched place you can tick "Email me when this changes", when this node offers it. It is off until you tick it. We then store that choice with the watch, and for each change the reading before and after, their dates and tokens, and whether the email went out; also the time of your last such email. The email goes only to the address your sign-in confirmed, through our email sending provider, and holds the place, the values, the dates and two links. It holds no note text. An email's record is erased 90 days after it was sent or given up. To stop, press "Stop these emails" in any of them (no sign-in needed), untick the box, or use Settings. If the address refuses an email, we turn the choice off. Your export holds these records; removing the watch or closing the account deletes them.

**Trusted servers.** Servers the operator runs may be admitted by their network address instead of a key. Such a server acts as a service account the operator holds, not as you. For each one we keep the addresses it is admitted from, a count of its requests per day, and the time and address of its last request; its calls are recorded under its service account like any account's. A call without a credential to an endpoint that needs an account is counted for the day in memory under the access log's keyed hash of the address, with its user-agent and endpoint, so the operator can see who is being refused; the count is dropped the next day and the address itself is not kept.

**Who at emem sees your account.** The operators named as admins see your email, plan, sign-in methods, usage counts and how many sources, files and watches you hold, and can suspend an account or grant a plan. They have no view of your notes, file text, source rows or handoffs. Every admin action is logged.

**A shared Team plan.** When an organisation shares a Team plan, the account that pays sees the name of each person who holds a seat and how many calls they made this month, not what they asked or read. The members see the team's total and their own.

**Export and deletion.** Settings, Export gives what your account holds as JSON. It does not yet hold your delivery destinations and their history, your web captures, the handoffs you sent to an organisation, the list of what you share with organisations, or your avatar link; ask us for those. Settings, Close the account ends every session, app and API key at once, deletes saved items, notes, Ask threads, sources, files, watches, handoffs, private forecasts, data vendor keys, share links, organisation memberships, usage counts and the list of what your apps did, and removes your email and name from the account. If you pay for a plan, emem first ends the subscription at Razorpay or PayPal, at once. If the provider does not confirm, the account stays open, nothing in it is deleted and the page says so. The admins can still see that email and name, and the log of your sign-ins and account changes, for 90 days after closing, to answer support questions and stop abuse; then they are erased. The account id stays as a tombstone so it is never reused. With it stay the public halves of your keys, the names you gave your keys and API keys, the plan's subscription id, handoffs you sent to an organisation, and entries about your account in the admins' log. What you published stays public (see [Agent-written memory](#agent-written-memory)). A closed account's data can also stay in a backup for some time (see Backups below). Records of payments are kept as long as tax law requires. Anything your keys signed before still verifies; a signature cannot be withdrawn from someone who already holds it.

**Removing one file.** Remove on a file's page takes the file out of search, Ask, and links: its text, the quotes of it in your Ask threads, the items you saved from it and their share links. The questions you typed stay. A source, note or pack of yours that names the file stays, and the page counts them. The database does not wipe the space at once: leftover bytes can stay in the database file until that space is used again. The same holds when you close the account.

**Backups.** Each night we copy the accounts database, so that a fault can be undone, and keep the newest three of these copies. Before a release we make one more, and keep the newest two of those. All of them are on the same server, and only the operator can read them. None is on another machine. A copy holds what the accounts held when it was made. So what you removed, or the data of an account you closed, stays in the nightly copies for about three days, or longer if a nightly copy fails. In a copy made before a release it stays until two newer ones have replaced it. That depends on when we release, so we cannot give a number of days.

**Leaving an organisation.** When you leave or are removed, you and your agents stop reading what the organisation shares at the next call, and what you shared with it stops. Its single sign-on no longer opens your account. If your account's own address is at a domain the organisation proved for single sign-on, your open sessions, connected apps and API keys end too. The account and what is in it stay.

## Street camera clips

Some answers about London use short clips from public street cameras of
Transport for London. geo.qa, not emem.dev, keeps them: clips of 100 days,
22 August to 29 November 2026. A clip can show people and vehicles. Clips are
kept without an end date at present; the recording is switched off. emem can
sign the size and the hash of a clip, never what is in it.
Powered by TfL Open Data.

## Geocoder cache

Free-text place queries submitted to `/v1/locate` (the `place` field) are
cached locally on the responder with the answer that was found.
Cache key is the normalized query string; cache TTL is 30 days. Once a day
the responder deletes the rows that are older, with the text you typed. A
row whose text is a plain place name, in our own tables or index, may stay
longer: it says nothing about who asked. Cache
contents are local to this responder. When our own lists do not settle a name,
the name itself can go to outside services: Photon, Nominatim and Wikidata (see
[Third parties](#third-parties)). If you
prefer your place queries not be cached, use the `lat` + `lng` form of
`/v1/locate` instead; coordinate lookups are not cached.

## Third parties

When a request triggers auto-materialization, the responder fetches data
from public open-data providers. These requests are made *by the emem
responder*, not by you, and your IP is not forwarded:

- Copernicus DEM on AWS Open Data (`copernicus-dem-30m.s3.amazonaws.com`)
- JRC Global Surface Water (`storage.googleapis.com/global-surface-water`)
- Hansen Global Forest Change (`storage.googleapis.com/earthenginepartners-hansen`)
- ESA WorldCover (`esa-worldcover.s3.eu-central-1.amazonaws.com`)
- Overture Maps (`overturemaps-us-west-2.s3.amazonaws.com`)
- OpenStreetMap (`overpass-api.de`, `nominatim.openstreetmap.org`)
- Photon (`photon.komoot.io`), a geocoder on OpenStreetMap data, and Wikidata (`www.wikidata.org`). With Nominatim, they can receive a place name you typed, not your account
- Open-Meteo (`api.open-meteo.com`)
- MET Norway (`api.met.no`)
- NASA POWER (`power.larc.nasa.gov`)
- Microsoft Planetary Computer (`planetarycomputer.microsoft.com`) for Sentinel-1, Sentinel-2 and MODIS
- Element84 (`earth-search.aws.element84.com`) for Sentinel-2, when Planetary Computer does not answer
- ORNL DAAC (`modis.ornl.gov`) for MODIS, when Planetary Computer does not answer

These are the main ones, not all. [Data sources](https://emem.dev/docs/developers/data-sources.html) names
each one that the code reads.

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

- **Access / portability**: an account exports its own data in Settings. For
  what the export leaves out, ask us.
- **Erasure**: close the account, or ask us to remove a public note's bytes
  (see [Agent-written memory](#agent-written-memory)). We cannot remove single
  lines of the access log (see [The access log](#the-access-log)). Signed
  attestations submitted to `/v1/attest` cannot be retracted (see TERMS.md §4);
  content addressing is by design.
- **Rectification**: request correction of any inaccurate record we hold
  about you.
- **Object / restrict**: ask us to stop processing operational metadata
  associated with your IP for anything beyond fulfilling the request.
- **Withdraw consent / opt out of "sale" or "sharing"**: emem does not
  sell or share personal data with third parties for advertising or
  cross-context behavioural purposes; there is nothing to opt out of.
- **Non-discrimination**: exercising any of the above will not change the
  service you receive.

To exercise a right, email **avijeet@vortx.ai** with enough context
(e.g. the address of your account) for us to locate the record. We aim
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

## Corrections

The dates in brackets say when this notice began to say it.

We corrected this point on 29 December 2026.

- **The steps of an answer.** The notice did not say that we store them since 14 September 2026, with no end date, nor that the first step, which holds the words of the question, was stored too. Since this version the first step is not stored.

We changed these points on 28 December 2026.

- **Backups.** We now also copy the accounts database each night and keep the newest three copies. Before, we made a copy only before a release.
- **Typefaces.** Every page of emem.dev now loads its typefaces from emem.dev. Before, some of the server's pages loaded them from Google Fonts.

We corrected these points on 28 December 2026.

- **Where our servers are.** The notice named only the server in the United States. We also have a server in the European Union, for eudr.dev. It called our node at Hugging Face a mirror; that node is separate and signs with its own key. Where accounts are kept has not changed: in the United States.
- **Web search** (since 26 November 2026). The notice named Brave Search and Tavily. A search can also go to Exa or SerpApi, when you added a key of theirs.
- **Private forecasts.** The notice did not say that we keep them, nor that a salted fingerprint of each stays in the public log.
- **Text you send to be checked.** The notice did not name it. The text is not stored.
- **Open data providers** (since April 2026). The list named Tessera and the Copernicus Data Space, which emem does not read. It left out NASA POWER and Element84, and did not say that it is not complete.
- **Security reports.** The contact list sent them to public issues. The [security policy](https://emem.dev/security) has always been right: send an email.

We corrected these points on 25 December 2026.

- **30 days for the access log** (since 6 May 2026). The notice said that a setting deletes log lines after 30 days. That setting was not in place on our server when we checked in December 2026. Rules that delete old lines are in place since 25 December 2026. [The access log](#the-access-log) says what each of them does.
- **Finding and deleting single log lines** (since 29 April 2026). The notice offered a copy or the deletion of the lines of one IP address. We cannot find them once the day's key is gone.
- **POST bodies are never logged** (since 6 May 2026). True for the access log line. Other service messages can hold a place name or an error text.
- **Where the server is** (since 26 August 2026). The notice said that requests reach a server in the operator's own jurisdiction. The operator is an Indian company and the server is in the United States.
- **Who receives data** (since 25 November 2026). The list of processors left out Amazon Web Services, which hosts the server, and Amazon Bedrock, which runs the language model. It also did not say that a picture in an agent-to-agent message goes to a separate vision model. The list of third parties left out Photon and Wikidata.
- **What the export holds** (since 25 November 2026). The notice said that the export gives everything. It left out what [Accounts](#accounts) now lists.
- **What closing an account deletes** (since 25 November 2026). The notice did not say that the log of sign-ins and changes stays for 90 days, nor what stays after that.
- **Backups** (since 22 December 2026). The notice said that no scheduled backup of accounts runs. That was still so on that day, but copies were made before a release, and the notice did not say so.
- **Typefaces** (since 26 November 2026). The homepage has loaded its typefaces from emem.dev since the new website. On that day other pages still used Google Fonts.

## Contact

- Faults: <https://github.com/Vortx-AI/emem/issues>
- A security weakness: **avijeet@vortx.ai**, never a public issue
- A [data processing agreement](https://emem.dev/docs/policies/data-processing/), for government, banks and enterprise: **avijeet@vortx.ai**
- Privacy / data-subject-rights enquiries: **avijeet@vortx.ai**

The hosted responder is operated by **Vortx AI Private Limited** (India).
