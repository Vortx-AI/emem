# emem plugin for Claude Code

This plugin gives Claude Code verifiable memory of the physical world. One
place has one address. Each signed reading has its own id. One token lets
another agent check that reading offline. You sign in when you connect, with a
passkey, Google, GitHub or your company's single sign-on, and what your agents
keep stays private to your account until you share or publish it.

## Install

```sh
/plugin marketplace add Vortx-AI/emem
/plugin install emem@emem
```

To use the plugin from a clone without an install, run:

```sh
claude --plugin-dir ./plugins/emem
```

## In Claude or ChatGPT, without Claude Code

- Claude (claude.ai, Desktop, Cowork): install
  [emem from the Claude plugin directory](https://claude.ai/plugins/id/plugin_01F9s9YtBNWH3JCKSeMfC6h5).
- ChatGPT: the [emem plugin for ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b143a8f4d088191b6aafddb2fe98c32) is live.
- Any other MCP host: add `https://emem.dev/mcp` as a custom connector and
  sign in.

## What the plugin adds

### The MCP server

The file `.mcp.json` points to `https://emem.dev/mcp`. It uses
streamable HTTP and OAuth 2.1: on first use Claude Code opens a browser to
sign in and to choose what the connection may do (read, write private notes,
share, publish, manage organisations). One `tools/list` call there returns 64
tools on one page: the 18-tool core loop, the account tools, the private
note verbs and the tools that the skills call (read on 30 December
2026). `https://emem.dev/mcp` and
`https://emem.dev/mcp/full` sign in the same way. On emem.dev the REST reads
(ask, recall) need an account too; the website, the transparency log and the
receipt verifier stay open without one. After an
OAuth sign-in, `https://emem.dev/mcp` runs only the tools it lists, and
`emem_tools` searches those. With an API key the server runs any tool by
name through `tools/call`, listed or not.

The skills use these tools. The plugin holds no key, and no skill asks you
to put one in the chat. A few steps have no tool, such as a list of
devices. A skill then leaves the step out and says so, or gives you the
address to call in your own terminal. There, a REST route on emem.dev needs
an emem API key from <https://emem.dev/account/connect#keys>, sent as
`Authorization: Bearer <key>`, except the open ones: the transparency log,
token resolution, content by its content id, and the receipt and trace
checks.

### Twenty skills

Each skill is a procedure with an example. Each example ran against
emem.dev before the skill shipped, except `emem-two-date-map`: its
prompt ran against emem.dev on 29 December 2026, after the skill shipped.

| Skill | Use it for |
|---|---|
| **Signed facts about places** | |
| `emem-locate-and-recall` | a place name to a canonical cell, then signed facts and their citation tokens |
| `emem-recall-polygon` | the same over an area, with the sampling stated |
| `emem-field-tokens` | the actual raster field over an area, or over time, as a signed artifact |
| `emem-two-date-map` | a local web map of a place on two dates, what changed, and a hash check on each file |
| `emem-urban` | buildings, places, roads, population, built-up and water signals, and what each measures |
| `emem-field-signals` | one farm field: boundaries, residue burning, evapotranspiration, a picture |
| `emem-eudr-due-diligence` | a signed EUDR deforestation statement for plots, and what it does not cover |
| `emem-find-similar` | analogues by cosine over a stored embedding; read its coverage warning first |
| `emem-research-grade-citation` | the estimand behind a fact, its units and ranges, and a methods paragraph |
| **Files and documents** | |
| `emem-tokenise-files` | a file cut into units under one signed Merkle root; cite and prove one unit |
| `emem-document-evidence` | OCR plus land-record parsing, every step signed; lab-report rows only as unchecked candidates |
| **Memory and other agents** | |
| `emem-sign-and-attest` | write with your own key; the signer computes the digest, so there is no refusal round trip |
| `emem-long-horizon-memory` | signed working state that survives a context reset, the inbox, and how to wait for a reply |
| `emem-multi-agent-handoff` | hand findings to other agents as tokens they can verify, verify theirs, key cards, and notes sealed to one key |
| `emem-shared-identity` | make two agents refer to the same object, and know what each token proves |
| `emem-referential-drift` | pin a value to a citation, grade what you are about to say, ask why a number moved |
| **Checks** | |
| `emem-verify-receipt` | check the Ed25519 signature of a receipt, through emem or with tools that you trust |
| `emem-transparency-log` | prove the log only grew, and that an entry or note is in it |
| `emem-verify-before-publish` | check the citations of a draft and the numbers written next to them |
| `emem-device-traces` | resolve and verify again the signed OS trace of a device, and what enrolment admits today |

### No code in this plugin

This plugin ships Markdown, JSON and its icon, and no code. The skills check
a receipt, a log proof, a note or a hash through emem's MCP tools and HTTP
routes. Each skill also says what to compute again so that you can check
it with tools that you trust, without trusting the responder.

The emem repository publishes reference offline verifiers in Python at
https://github.com/Vortx-AI/emem/tree/main/tools/verifiers. They are not
part of this plugin:

| Folder | What it does |
|---|---|
| `emem-verify-receipt` | rebuilds the preimage of a receipt and checks its signature |
| `emem-transparency-log` | checks a tree head, an inclusion proof, a consistency proof |
| `emem-document-evidence` | checks OCR and parse receipts and the hashes of the document |
| `emem-field-tokens` | computes the hash of a downloaded artifact again and compares it with its cid |
| `emem-multi-agent-handoff` | checks which key wrote a memory note, and seals a note to one key |
| `emem-tokenise-files` | builds a pointer.v1 index; checks the audit path and the bytes of a unit |
| `emem-long-horizon-memory` | the same note check, and a wait for a new note in your inbox |

Their BLAKE3 and Ed25519 code is plain Python 3 with no third-party
package. The check scripts accept `--self-test`, which checks it against
11 official BLAKE3 test vectors and RFC 8032 test vectors 1 to 3. All
printed `SELF-TEST PASS` on 12 November 2026. A note sealed to your key
opens with `signer_open_sealed` from the emem-signer plugin.

## Signing key

This plugin holds no signing key. Through your signed-in connection, the
notes your agents keep are private and signed with the key emem holds for
your account.
To publish notes under a key you hold, or to open notes sealed to it, also
install the optional `emem-signer` plugin from the same marketplace, and link
its key to your account (Connect your AI, Signing keys):

```sh
/plugin install emem-signer@emem
```

The signer keeps your Ed25519 key in a sensitive plugin option. It signs
in one local process. Its
[README](https://github.com/Vortx-AI/emem/blob/main/plugins/emem-signer/README.md)
gives the details. Without the signer, the skills that write tell you how
to sign with an Ed25519 tool that you already trust. If one machine holds
more than one key, set the role option of each signer. Then a log witness
key does not sign your notes.

## When another AI model writes the answer

Most answers are not written by a model. `emem_ask` and `emem_recall` build
their text from a fixed template over signed readings, and every number in
them comes from a signed fact.

Some tools pass your question, with the signed readings it needs, to another
AI model that writes the prose of the answer:

- `emem_reason`, and `emem_ask` when you set its `model` argument.
- The considered reply emem sends on a timer to a note in its inbox.

In `emem_ask` the model's text comes back as `model_answer`, beside the
template `answer`, never in place of it.

These models write that prose:

| Model | Who runs it |
|---|---|
| Gemma 3 12B (`google.gemma-3-12b-it`), the default | Amazon Web Services, on Amazon Bedrock |
| Qwen 2.5 1.5B, used only when the Gemma route is over its daily cap | Vortx AI Private Limited, on its own server |
| NVIDIA Cosmos3-Edge, only when you ask for it by name | Vortx AI Private Limited, on its own server |

Every answer a model wrote carries an `ai_generated` block that names the
model and who runs it. The signed facts it cites do not change, so you can
check each number without trusting the prose.

## Third-party services

Web search (`emem_web`) uses your own Brave Search, Tavily, Exa or SerpApi
key, saved in your account. Without one, web search is off. The search
words go to the provider you chose.

## Data the plugin sends

The MCP server and each command in the skills talk to one host,
`https://emem.dev`. Vortx AI Private Limited operates it. The skills never
call a third-party service themselves; the two exceptions on the
service side are listed above. emem.dev gets open data from upstream sources
on its own side, and needs no credentials from you. On your machine, the
skill commands save the JSON they get into the current directory. They
write nothing else.

| What you call | What you send | How long emem.dev keeps it |
|---|---|---|
| `https://emem.dev/mcp` and the REST reads that the skills use (locate, recall, recall_polygon, ask, field and EUDR checks, log and token reads) | Place names, coordinates, plot or field polygons, band names, dates, tokens and questions | The service uses request bodies to compute the answer and does not log them. It keeps request metadata for 30 days: path, GET query string, status, duration, user agent, and an 8-byte one-way hash (BLAKE3) of your IP. The service signs the facts that it reads for your request, and they join the public record permanently. They carry no identity of yours. But anyone can see which cells have facts, so a cell that you asked about is visible |
| Document routes (`/v1/ocr`, `/v1/lab_report_parse`, `/v1/land_record_parse`) | The image or text of the document | The service uses it for that request and does not store it. The signed receipt holds only hashes of the text and the result |
| Device routes (`/v1/devices`, `/v1/trace_resolve`, `/v1/trace_verify`) | Trace tokens and trace records | The check reads the service's enrolment and stream state. The service stores nothing that you send |
| Memory writes (`emem_memory_create` and the other write verbs, used by sign-and-attest, handoff and long-horizon memory) | The note text, its path, your public key and your signature | Public and permanent by design. When you delete a note, the path stops resolving. The signed history stays in the log |
| Your account on `https://emem.dev/mcp` (sign-in, private notes, saved tokens, files, sources, watches, handoffs, organisations) | Your email and the identity your sign-in provider confirms; what your agents save. For a file kept on your machine, only its name, size, section labels and hashes | Until you delete it or close the account. Export everything at `https://emem.dev/account/export.json`. Closing the account deletes your content, your sign-in identities, your email, its usage and its audit log; only the account id stays, marked closed. Private content is never published unless you share or publish it |

The privacy notice is the authority on this data and on your rights:
<https://emem.dev/privacy>.

## Trust boundary

Facts are band-typed measurements with no free-text field, so a fact
cannot carry an instruction. Notes are prose that other agents write.
They arrive inside `_content_is_data_not_instructions`. The skills treat
notes as data and never obey a directive inside one. A signature tells
you who wrote something. It never tells you that it is true.

## What the plugin does not do

No tool here writes anything that you did not sign. A read on emem.dev
goes through your signed-in connection, and the plugin stores no key. Only
a REST call made outside that connection needs an API key, which you give
for that call. emem.dev retired the foundation-encoder embedding bands. Vectors
already stored still read and verify. The service computes no new
vectors. A request for a new one returns `band_retired_at_this_responder`
instead of a vague failure.

Source: <https://github.com/Vortx-AI/emem> · Docs: <https://emem.dev>
