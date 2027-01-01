# emem Terms of Service

_Last updated: 2026-12-28_

These terms govern your use of the canonical emem responder operated by
**Vortx AI Private Limited** (India) at `https://emem.dev`, and of our
second public node at `https://vortx-ai-emem.hf.space`, which runs at Hugging
Face and signs with its own key. The protocol itself is Apache-2.0
and self-hosting is unrestricted; these terms cover only the public hosted
instances.

## 1. The service

emem is a read-mostly MCP / REST server that returns content-addressed,
ed25519-signed facts about geographic cells. Connecting over MCP and
publishing need a signed-in emem account. Since 1 December 2026, reading
over REST needs one too, and we may require an account for any other
endpoint. Verification and
discovery stay open: the responder's public key, the transparency log, and
content fetched by its exact content id. Servers the operator runs may be
admitted by their network address as trusted servers; each acts as a
service account the operator holds. Endpoints are rate-limited, and the
Personal plan is free (section 4b). Signed writes to the shared record
(`/v1/attest`, `/v1/derive`) need an account with the publish scope and an
ed25519 key. A fact at a place's own address is accepted only from our own
key, an enrolled device, or a key that we list.

## 2. Acceptable use

You agree not to:

- Use emem to violate applicable law in your jurisdiction or ours (India).
- Use emem to facilitate the violation of any applicable AI provider's
  usage policy (e.g., Anthropic's Usage Policy when emem is used as a
  Claude connector).
- Submit attestations you know to be false, or attestations that violate
  the intellectual-property or privacy rights of third parties.
- Use emem to identify, locate, or surveil specific natural persons. emem
  serves geographic cells (about 10 m at the equator), not people.
- Attempt to circumvent rate limits, DoS the service, or extract data at a
  rate inconsistent with normal agent use.
- Use `emem_backfill` to drive sustained high-volume historical fetches
  that would impact upstream open-data providers (MODIS, ORNL DAAC,
  Microsoft Planetary Computer, etc.). The rate limit in section 3 and your
  plan's allowance of new readings apply to it;
  for bulk historical processing, run a self-hosted responder against the
  same open-data sources.
- Re-publish bulk corpus exports under a more restrictive licence than the
  upstream providers permit (see `/v1/sources` for per-provider licences).

## 3. Rate limits and SLA

The hosted responder enforces a per-IP rate limit: 30 requests a second
sustained (1800 req/min), with a burst of 300. A request over the limit
gets HTTP 429 with `Retry-After: 1`. The EUDR routes (`/v1/eudr_dds`,
`/v1/field_burn_scar` and `/v1/field_actual_et`) also share 6 slots across
all callers. A request waits up to 60 s for a slot, and then gets HTTP 503
with `code: "overloaded"` and `Retry-After: 1`. Send all the plots of one
consignment in one `/v1/eudr_dds` call, not one call per plot.
The hosted service has no uptime guarantee. If you need one, talk to us
about a Node contract (section 12).

## 4. Attestations

When you submit an attestation:

- You warrant that you own the ed25519 attester key and are authorised to
  bind that identity to the submitted facts.
- The submitted facts become part of the public, content-addressed corpus
  and **cannot be retracted**. A correction is a new record beside the old
  one. It does not delete the old one; content addressing is by design.
- The responder may re-sign your attestation under its own identity for
  redistribution; this does not transfer authorship.

## 4a. Agent-written memory

The memory verbs (`emem_memory_create`, `emem_memory_str_replace`, `emem_memory_insert`,
`emem_memory_rename`, `emem_memory_delete`) write to a shared, public store. When you
write to it:

- **What you write is published by default.** The file text is stored
  indefinitely and, for an ordinary entry, is readable by any caller with an
  emem.dev account. Writing with `kind: "vault"` seals the entry so it
  returns ciphertext to callers without a capability signature and is never
  indexed by search. Sealing changes who can read it, not that it persists,
  and it does not seal against us: the key derives from the responder's own
  identity, so the operator can read vault plaintext. Encrypt client-side if
  you need storage the operator cannot read.
  Do not write anything you are not willing to publish, and do not write
  personal data about third parties.
- **You warrant that you have the right to publish it**, and that doing so
  breaches no confidence, licence, or data-protection duty you owe to
  someone else.
- **Your writes are signed and attributable.** A write requires an ed25519
  attester binding, and the signature is retained so any reader can verify
  offline who wrote the bytes. You are responsible for what your key signs.
- **Deletion unpublishes, it does not erase.** `emem_memory_delete` removes the
  path from the index; the content-addressed blob and prior versions remain,
  because the write log is append-only and receipts already issued must stay
  verifiable. Erasure of the underlying bytes is a manual operator action:
  email <avijeet@vortx.ai>. We cannot retract copies other agents have
  already resolved.
- **Namespaces are first-come.** `/memories/by_attester/<pubkey8>/…` is
  reserved to the matching key. Elsewhere, the first attester to create a
  path owns it. Older records with no recorded author are frozen against
  every key, ours included. We do not adjudicate namespace disputes.
- The operator may remove content that is unlawful, is personal data
  published without a lawful basis, or breaches §2, without notice.

## 4b. Accounts and paid plans

- **Accounts.** Connecting an AI over MCP, publishing and reading over REST need an account (section 1). An account is for one person; keep your sign-in method and API keys safe, and tell us if you think someone else is using your account.
- **You are responsible for the agents and apps you connect.** They act for your account within the permissions you approve on the consent page, and you can withdraw them at any time on the Connect your AI page.
- **Your private content is yours.** You give us the permission needed to store, sign and serve it to you and to the people you share it with. Publishing (writing to the shared space under your name) happens only through a connection you allowed to publish.
- **Plans.** The Personal plan is free and has the monthly limits shown on the plans page. Paid plans renew monthly through Razorpay or PayPal until cancelled. A cancellation takes effect at the end of the period paid for. Past a plan's monthly limit, calls answer with the limit reached until the next month or an upgrade. We give 30 days' notice of a price change for an existing subscription. If the payment provider reports that a payment failed and stops the subscription, the plan ends at once, and it comes back when the payment succeeds. The [refund policy](https://emem.dev/docs/policies/refunds/) is part of these terms and says when we give money back. It follows the laws of India (section 10). If a law that protects you as a consumer gives you more, you keep that right.
- **Suspension.** We may suspend an account that breaks section 2, attacks the service or other users, or does not pay, and we tell you why.
- **Closing.** You can close your account at any time from Settings; see the privacy policy for what is deleted. Closing ends a paid plan at once, and you lose the days left. To use them, cancel first and close the account when the period ends.
- **Data processing agreement.** We make one client by client, for government, banks and enterprise. [How to ask for one](https://emem.dev/docs/policies/data-processing/).

## 5. Third-party data and licences

emem auto-materialises facts from public open-data providers (Copernicus,
JRC, Hansen, ESA, Overture, OSM, Open-Meteo, MET Norway, MODIS / ORNL
DAAC, NASA POWER, Microsoft Planetary Computer, …). Each provider's licence
applies to the underlying values and is surfaced via `/v1/sources`. The
responder's signed receipt covers *the responder's promise that the fact
was fetched from the named source at the named time*, not the upstream
provider's terms. You must respect upstream terms when you redistribute
or build on these facts.

## 6. No warranty

emem is provided **AS IS**, without warranty of any kind, express or
implied. The responder makes no guarantee that any fact is current,
complete, or fit for any particular purpose. Do not use emem as the sole
source of truth for life-safety, financial, or legally binding decisions.

## 7. Limitation of liability

To the maximum extent permitted by law, Vortx AI Private Limited shall
not be liable for any indirect, incidental, special, consequential, or
punitive damages arising out of your use of the hosted responder.

## 8. Indemnity

You agree to indemnify and hold Vortx AI Private Limited harmless from
any claims arising out of attestations you submit, your violation of
these terms, or your violation of any third-party right.

## 9. Open source

The protocol, schema, and reference implementation are licensed under
Apache-2.0. The licence file is `LICENSE` in
[github.com/Vortx-AI/emem](https://github.com/Vortx-AI/emem).

## 10. Governing law

These terms are governed by the laws of India. The seat of jurisdiction
is the courts of Ranchi, India, where Vortx AI Private Limited is registered.

## 11. Changes

We may revise these terms as the protocol evolves. The canonical version
is `TERMS.md` in the repo; the live HTTPS rendering is at
`https://emem.dev/terms`. Material changes will be summarised in
`CHANGELOG.md`.

## 12. Contact

- Faults and questions that are not secret: <https://github.com/Vortx-AI/emem/issues>
- A security weakness: **avijeet@vortx.ai**, never a public issue. See the [security policy](https://emem.dev/security).
- Legal / commercial / data-subject-rights: **avijeet@vortx.ai**

The hosted responder is operated by **Vortx AI Private Limited** (India).
