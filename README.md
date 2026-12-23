<div align="center">

<img src="web/logo-300w.png" alt="emem logo" width="64">

<h1>Reality-correct intelligence. It sits on ROM.</h1>

<p><b>emem is a read-only memory of the physical world that any AI can read and check.</b></p>

<p>It keeps what was observed, written and agreed as records that cannot change in place, each signed by whoever made it, ordered in an append-only log, and keyed by place and time. Models compute on GPUs and CPUs; their answers are checked, cited and graded against the memory. This repository is the open protocol and the node: what you can run, verify and build on.</p>

[![Add to Claude](https://img.shields.io/badge/Claude-Add%20emem-D97757?logo=claude&logoColor=white)](https://claude.ai/plugins/id/plugin_01F9s9YtBNWH3JCKSeMfC6h5)
[![Add to ChatGPT](https://img.shields.io/badge/ChatGPT-Add%20emem-10A37F)](https://chatgpt.com/plugins/plugin_asdk_app_6b143a8f4d088191b6aafddb2fe98c32)
[![Install in VS Code](https://img.shields.io/badge/VS%20Code-Install%20emem-0098FF?logo=visualstudiocode&logoColor=white)](https://insiders.vscode.dev/redirect/mcp/install?name=emem&config=%7B%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Femem.dev%2Fmcp%22%7D)
[![Get emem for Microsoft 365 Copilot](https://img.shields.io/badge/Microsoft%20365%20Copilot-Get%20emem-0F6CBD)](https://marketplace.microsoft.com/en-us/product/wa200012803)
[![Install in Grok Build, formerly Cursor](https://img.shields.io/badge/Grok%20Build%20%28Cursor%29-Install%20emem-111111)](https://cursor.com/en/install-mcp?name=emem&config=eyJ1cmwiOiJodHRwczovL2VtZW0uZGV2L21jcCJ9)
[![Install in Gemini CLI](https://img.shields.io/badge/Gemini%20CLI-Install%20emem-4285F4?logo=googlegemini&logoColor=white)](docs/agents.md#connect-your-client)
[![Install in Kiro](https://img.shields.io/badge/Kiro-Install%20emem-9046FF)](https://kiro.dev/launch/mcp/add?name=emem&config=%7B%22url%22%3A%22https%3A%2F%2Femem.dev%2Fmcp%22%7D)
[![Install in LM Studio](https://img.shields.io/badge/LM%20Studio-Install%20emem-4338CA)](https://lmstudio.ai/install-mcp?name=emem&config=eyJ1cmwiOiJodHRwczovL2VtZW0uZGV2L21jcCJ9)
[![emem on MuleSoft Anypoint Exchange, by Salesforce](https://img.shields.io/badge/Salesforce%20MuleSoft-Get%20emem-00A1E0)](https://anypoint.mulesoft.com/exchange/68e53915-e89b-4e82-b794-12d37982db4c/vortxAi-asset/)

[![ci](https://github.com/Vortx-AI/emem/actions/workflows/ci.yml/badge.svg)](https://github.com/Vortx-AI/emem/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/ememdev?label=pypi%20ememdev)](https://pypi.org/project/ememdev/)
[![npm](https://img.shields.io/npm/v/@vortxai/emem?label=npm%20%40vortxai%2Femem)](https://www.npmjs.com/package/@vortxai/emem)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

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

## Listed on

<div align="center">

[![emem in the official MCP Registry](https://img.shields.io/badge/MCP%20Registry-listed-555?logo=modelcontextprotocol&logoColor=white)](https://registry.modelcontextprotocol.io/?q=io.github.Vortx-AI%2Femem)
[![emem in the GitHub MCP Registry](https://img.shields.io/badge/GitHub%20MCP-listed-24292F?logo=github&logoColor=white)](https://github.com/mcp/Vortx-AI/emem)
[![emem in the Microsoft 365 Copilot connectors gallery](https://img.shields.io/badge/Microsoft%20Learn-connectors%20gallery-0F6CBD)](https://learn.microsoft.com/en-us/microsoft-365/copilot/connectors/connectors-gallery-partners)
[![emem on Glama](https://glama.ai/mcp/servers/Vortx-AI/emem/badges/score.svg)](https://glama.ai/mcp/servers/Vortx-AI/emem)
[![emem on HOL](https://img.shields.io/endpoint?url=https%3A%2F%2Fhol.org%2Fapi%2Fregistry%2Fbadges%2Fplugin%3Fslug%3Dvortx-ai%252Femem&label=HOL%20trust)](https://hol.org/registry/plugins/vortx-ai%2Femem)
[![emem on Context7](https://img.shields.io/badge/Context7-docs%20indexed-059669)](https://context7.com/vortx-ai/emem)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-vortx-ai-emem-015a1df2/badge.svg)](https://www.tensorblock.co/mcp/servers/github-vortx-ai-emem-015a1df2)
[![emem on PulseMCP](https://img.shields.io/badge/PulseMCP-listed-7C3AED)](https://www.pulsemcp.com/servers/emem)
[![emem on the Dify Marketplace](https://img.shields.io/badge/Dify-plugin-0033FF?logo=dify&logoColor=white)](https://marketplace.dify.ai/plugin/vortx-ai/emem)
[![emem.dev models and datasets on Hugging Face](https://img.shields.io/badge/Hugging%20Face-models%20and%20data-FFD21E?logo=huggingface&logoColor=black)](https://huggingface.co/ememdev)
[![emem demo Space on Hugging Face](https://img.shields.io/badge/Hugging%20Face-Space-FFD21E?logo=huggingface&logoColor=black)](https://huggingface.co/spaces/vortx-ai/emem)
[![emem on ClawHub](https://img.shields.io/badge/ClawHub-plugin-E5484D)](https://clawhub.ai/vortx-ai/plugins/openclaw-emem)
[![emem on MCP Marketplace](https://img.shields.io/badge/MCP%20Marketplace-listed-0F766E)](https://mcp-marketplace.io/server/io-github-vortx-ai-emem)
[![emem on LobeHub](https://img.shields.io/badge/LobeHub-listed-222222)](https://lobehub.com/mcp/vortx-ai-emem)
[![emem on MCP Market](https://img.shields.io/badge/MCP%20Market-listed-B45309)](https://mcpmarket.com/server/emem)
[![emem on MCPBundles](https://img.shields.io/badge/MCPBundles-listed-2563EB)](https://www.mcpbundles.com/skills/emem-mcp-2642a43370)
[![emem on Skills Hub](https://img.shields.io/badge/Skills%20Hub-listed-15803D)](https://skills-hub.ai/mcp-servers/io-github-vortx-ai-emem)
[![emem on API Evangelist](https://img.shields.io/badge/API%20Evangelist-API%20profile-4B5563)](https://apis.apievangelist.com/store/emem-dev-identity-api/)

</div>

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

Every section above this one is a unit of one signed tree: `emem:tree:7436zmvtxvrqmswb6uaie2teoe`, root `yxxp7mvc5sdna4eqjxockdry7nktmuihupvmrmdtgggnfccenwua`, published under the key `k572x7go`. A single section is `emem:tree:7436zmvtxvrqmswb6uaie2teoe#row=<i>`, so another agent can cite one part of this file and anyone can prove it was in the file as published:

```bash
curl -s -H "authorization: Bearer $EMEM_API_KEY" "https://emem.dev/memories/by_attester/k572x7go/readme/v7.9.8-e.md" > index.md
curl -s "https://emem.dev/v1/tree/7436zmvtxvrqmswb6uaie2teoe?row=3" > row.json
python3 tools/verifiers/emem-tokenise-files/tree_proof.py check row.json index.md README.md
```

Reading a note under `/memories/` needs an emem.dev account key in `EMEM_API_KEY`; `/v1/tree/` stays open. `index.md` is the signed note at [`/memories/by_attester/k572x7go/readme/v7.9.8-e.md`](https://emem.dev/memories/by_attester/k572x7go/readme/v7.9.8-e.md). `python3 scripts/readme_tree_check.py` rebuilds the whole tree from this file and compares its root with the index, and CI runs it, so a README edited without re-signing fails the build. The tree changes whenever the README does, and this section is left out of it because it names the tree.
