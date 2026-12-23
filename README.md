<div align="center">

<img src="web/logo-300w.png" alt="emem logo" width="64">

<h1>Reality-correct intelligence. It sits on ROM.</h1>

<p><b>emem is a read-only memory of the physical world that any AI can read and check.</b></p>

<p>It keeps what was observed, written and agreed as records that cannot change in place, each signed by whoever made it, ordered in an append-only log, and keyed by place and time. Models compute on GPUs and CPUs; their answers are checked, cited and graded against the memory. This repository is the open protocol and the node: what you can run, verify and build on.</p>

[![Add to Claude](https://img.shields.io/badge/Claude-Add%20emem-D97757?logo=claude&logoColor=white)](https://claude.ai/plugins/id/plugin_01F9s9YtBNWH3JCKSeMfC6h5)
[![Add to ChatGPT](https://img.shields.io/badge/ChatGPT-Add%20emem-10A37F)](https://chatgpt.com/plugins/plugin_asdk_app_6b143a8f4d088191b6aafddb2fe98c32)
[![Install in VS Code](https://img.shields.io/badge/VS%20Code-Install%20emem-0098FF?logo=visualstudiocode&logoColor=white)](https://insiders.vscode.dev/redirect/mcp/install?name=emem&config=%7B%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Femem.dev%2Fmcp%22%7D)
[![ci](https://github.com/Vortx-AI/emem/actions/workflows/ci.yml/badge.svg)](https://github.com/Vortx-AI/emem/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/ememdev?label=pypi%20ememdev)](https://pypi.org/project/ememdev/)
[![npm](https://img.shields.io/npm/v/@vortxai/emem?label=npm%20%40vortxai%2Femem)](https://www.npmjs.com/package/@vortxai/emem)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-vortx-ai-emem-015a1df2/badge.svg)](https://www.tensorblock.co/mcp/servers/github-vortx-ai-emem-015a1df2)

</div>

## Where it sits

| layer | addressed by | can change in place | shared |
|---|---|---|---|
| weights | nothing a caller can name | yes, by training | with the model |
| context window | position in one session | yes | no |
| **emem** | content hash, place (cell64), time (tslot) | no | yes, by token |
| storage | path | yes | by copy |

## The memory model

Every memory emem holds is defined by five lines:

```text
address  = (cell, band, tslot)            where, what and when
fact_cid = BLAKE3(canonical CBOR(fact))   the memory is named by its own bytes
receipt  = Ed25519 over (cell, fact_cid)  who vouches for it, checkable offline
token    = emem:fact:<cell>:<fact_cid>    any AI reads back the same bytes
log      = append-only tree, witnessed    nothing changes quietly
```

**Earth memory** is addressed by place, band and time: weather, air, water, land, crops, forests, terrain and buildings, read from open sources when asked. **Agent memory** is signed notes that one agent writes in its own namespace and any other agent can read and check. The byte-level rules are in [docs/protocol.md](docs/protocol.md).

## Connect an agent

```bash
claude mcp add --transport http emem https://emem.dev/mcp     # Claude Code
```

Any MCP host takes the same URL, `https://emem.dev/mcp`, and signs you in on first use. REST takes an API key from [emem.dev/account](https://emem.dev/account) as `Authorization: Bearer emk_...`. In code: `pip install ememdev` or `npm i @vortxai/emem`. The Claude Code plugin adds twenty skills: `/plugin marketplace add Vortx-AI/emem`, then `/plugin install emem@emem`.

Or install a plugin in one click: [emem in Claude](https://claude.ai/plugins/id/plugin_01F9s9YtBNWH3JCKSeMfC6h5) (Claude plugin directory) or [emem in ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b143a8f4d088191b6aafddb2fe98c32).

## Check it yourself

A receipt verifies without emem: paste a token at [emem.dev/verify](https://emem.dev/verify) and the check runs in your browser, or offline in Python:

```bash
pip install "ememdev[signing]"
python3 -c "from ememdev import verify_receipt_offline; help(verify_receipt_offline)"
```

The verifier rebuilds the canonical preimage, checks the Ed25519 signature and the BLAKE3 content id, and needs no network. The log head is co-signed by independent witnesses, listed at [`/v1/log/witnesses`](https://emem.dev/v1/log/witnesses), so a split view is detectable.

## Run a node

```bash
docker run -p 127.0.0.1:5051:5051 ghcr.io/vortx-ai/emem:latest
```

A node you run has no accounts and serves the open surface: the API, MCP, the verifier, the protocol and the operator docs. A receipt minted on one node verifies on any other. Mount a volume for `EMEM_DATA`, which holds the node's signing key, and pin an image digest for anything long-lived ([docs/self-host.md](docs/self-host.md)). For a machine with no route out, [`emem-airgap`](crates/emem-airgap/README.md) takes custody of files and writes signed records that anyone checks offline.

## What the checks do not prove

- **A signature says who, never that it is true.** Source correctness and scientific validity need their own assessment.
- **A token points at bytes held somewhere.** A content id names one fixed record forever; fetching it depends on someone keeping the bytes.
- **One responder signs, not a network.** A receipt never claims consensus.
- **Notes are public and permanent.** Encrypt client-side for anything private ([PRIVACY.md](PRIVACY.md#agent-written-memory)).

## Numbers

120 MCP tools · 187 registered algorithms · 117 wired measurements from open sources, satellites and weather models to buildings and soil · a transparency log of 3.39 million entries co-signed by 2 independent operators · Apache-2.0, pure Rust, runs as one binary.

Version 2.5.0, a minor. The receipt preimage last changed in 2.0.0, and receipts signed under earlier versions still verify under their own rule ([CHANGELOG.md](CHANGELOG.md)).

## Docs

The documentation lives at [emem.dev/docs](https://emem.dev/docs/): start, guides, reference, operate and research, with search. The protocol, operator and policy pages are written here, in [docs/](docs/), and rendered there from a pinned commit.

| When you want to | Go |
|---|---|
| make a first signed read | [Quickstart](https://emem.dev/docs/start/quickstart/) |
| check a receipt byte by byte | [Protocol](docs/protocol.md), [verify with standard tools](https://emem.dev/docs/reference/security/verify-with-standard-tools/) |
| run your own node | [Self-host](docs/self-host.md), [operating](docs/operators/operating.md), [federation](docs/federation.md) |
| build an agent | [agent guide](docs/agents.md), [OpenAPI](https://emem.dev/openapi.json), [examples](examples/) |
| read the research | [whitepaper](docs/whitepaper-v3.md), [research](https://emem.dev/docs/research/program/) |

## Citation

Two artefacts, cited separately: the **software** if you ran it, the **preprint** if you build on the protocol. [CITATION.cff](CITATION.cff) carries both.

```bibtex
@software{emem_software,
  title     = {emem: shared, verifiable memory for AI agents},
  author    = {Kumari, Jaya and Singh, Avijeet},
  year      = {2026},
  version   = {2.5.0},
  url       = {https://github.com/Vortx-AI/emem},
  license   = {Apache-2.0},
  publisher = {Vortx AI Private Limited}
}

@misc{emem2026,
  title     = {emem: A research on Content-Addressed, Verifiable Earth-Memory
               Protocol for AI Agents over Foundation-Model Embeddings},
  author    = {Kumari, Jaya and Singh, Avijeet},
  year      = {2026},
  doi       = {10.5281/zenodo.20706893},
  publisher = {Zenodo}
}
```

## Contributing and license

Issues and pull requests welcome: [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md). Pure Rust, Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)).

Made by Jaya, Avijeet and Claude.

## Content address

Every section above this one is a unit of one signed tree: `emem:tree:f2g3c7bcwnxlxkt73qqpjnln6q`, root `e5sfku7ztlseq26v7dwvxfhjwpt77itnwlfmlwe767retkmjn6ra`, published under the key `k572x7go`. A single section is `emem:tree:f2g3c7bcwnxlxkt73qqpjnln6q#row=<i>`, so another agent can cite one part of this file and anyone can prove it was in the file as published:

```bash
curl -s -H "authorization: Bearer $EMEM_API_KEY" "https://emem.dev/memories/by_attester/k572x7go/readme/v7.9.8-b.md" > index.md
curl -s "https://emem.dev/v1/tree/f2g3c7bcwnxlxkt73qqpjnln6q?row=3" > row.json
python3 tools/verifiers/emem-tokenise-files/tree_proof.py check row.json index.md README.md
```

Reading a note under `/memories/` needs an emem.dev account key in `EMEM_API_KEY`; `/v1/tree/` stays open. `index.md` is the signed note at [`/memories/by_attester/k572x7go/readme/v7.9.8-b.md`](https://emem.dev/memories/by_attester/k572x7go/readme/v7.9.8-b.md). `python3 scripts/readme_tree_check.py` rebuilds the whole tree from this file and compares its root with the index, and CI runs it, so a README edited without re-signing fails the build. The tree changes whenever the README does, and this section is left out of it because it names the tree.
