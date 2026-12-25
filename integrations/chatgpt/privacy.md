# Privacy Policy

## emem ChatGPT App

**Effective date:** 2026-08-27. **Last edited:** 2026-12-25.

This page tells how the emem app behaves inside ChatGPT. The full policy for
the hosted responder is at **https://emem.dev/privacy**. Where the two differ,
the full policy is correct.

### What emem does

emem is a shared, verifiable memory of the physical world. It answers
questions about real places with signed facts from open Earth-observation
data, and it returns a receipt with every reading. The app also keeps what
the person chooses in their emem account: saved readings, private notes,
files, watches and handoffs between their agents.

### Signing in

The app needs a signed-in emem account. ChatGPT connects with OAuth. The
person signs in on emem.dev with a passkey, Google, GitHub, their company's
single sign-on, or a link sent by email, and then chooses on a consent page
what the connection may do. emem never receives or keeps a password.

When a person signs in, emem keeps the identity their sign-in method confirms
(a GitHub or Google account id, a single sign-on user id, or the email address
a sign-in link went to), with the verified email address, name and avatar link
the provider gives. For a passkey, emem keeps its public key; the private key
never leaves the device.

### What ChatGPT sends to emem

- An access token for the account, so emem knows which account a call is for.
- The arguments of each tool call: a place name, coordinates, a question, a
  token, and, for the tools that write, the text the AI saves (a note, a
  label, a handoff, a file's text).

### What emem keeps, and for how long

- **The account's content.** Saved items, private notes, files, watches,
  handoffs and their signatures are private to the account. emem does not
  write them to the public log, to search or to any listing. They stay until
  the person deletes them or closes the account.
- **Share links.** `emem_share` and `emem_pack_create` make unlisted links. Anyone
  with a link can open that one item or pack until the person stops sharing
  it. Sharing an item that already has a link replaces the link.
- **Connector activity.** For each call, the account's Activity page records
  the time, the app, the endpoint, the tool, the scopes it used, the outcome,
  how long it took, what it was counted as, and the ids of what it created.
  It never records the question, a file, or the content of an argument. It
  records a place name only when the tool itself resolved one. Rows are kept
  90 days.
- **Server access log.** The method, path, status, duration, user-agent and a
  keyed hash of the IP. MCP calls are POST requests, and this log holds no POST
  bodies. A place name, or the error text of a failed call, can be in another
  service message. The full policy says how long log lines stay. This page said
  30 days until 25 December 2026; no rule enforced that.

### Writes that other people can read

- **World readings.** A tool that reads the world can fetch a reading emem
  did not hold. emem then signs that fact and adds it to its public store.
  The fact comes from a public Earth-observation or weather source, never
  from what the person sent, and it does not say who asked.
- **The shared space.** Public notes, shared identities, aliases and bundles
  kept by the server can be read by anyone. A connection writes there only
  with the `publish` scope, which is off unless the person turns it on at
  consent. A write there is permanent and world-readable.

### Cookies and analytics

The emem.dev pages that sign a person in set a session cookie and short-lived
cookies for a sign-in in progress. emem runs no third-party analytics.
Inside ChatGPT, the app uses OAuth tokens, not cookies.

### Third parties

- **Sign-in:** GitHub, Google, or the identity provider a company sets up for
  single sign-on, under their own policies.
- **Open data:** when a request needs a reading emem does not hold, the
  responder fetches it from public open-data providers on its own behalf. It
  does not send the person's IP to them. https://emem.dev/privacy lists the
  providers.
- **Place names:** when emem's own lists do not settle a name, the name can go
  to Photon, Nominatim or Wikidata, without the account.
- **Hosting:** the server runs at Amazon Web Services in the United States.
- **Web pages:** the app does not search the web. A page captured with
  `emem_web_capture` is fetched by emem itself.

emem does not sell private content, does not share it, and does not use it
to train models.

### Your rights

On emem.dev, Settings, Export gives what the account holds as JSON; the full
policy lists what it leaves out.
Settings, Close the account ends every session, app and API key, and deletes
saved items, notes, files, watches, handoffs, share links, usage counts and
the list of what the apps did. The full policy says what stays, and for how
long, backups included. Anything the account's key signed before still verifies,
because a signature cannot be withdrawn from someone who already holds it.
Send other questions to the contact below.

### Contact

https://emem.dev/support, avijeet@vortx.ai

### Source

https://github.com/Vortx-AI/emem
