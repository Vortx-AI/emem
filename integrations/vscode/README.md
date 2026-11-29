# emem for Visual Studio Code

This extension adds the emem MCP server to Copilot Chat in agent mode. Your agent can then read signed
measurements of the physical world: weather, vegetation, water, terrain, land cover and forest change, by
place and date. It can also keep notes, files and readings in your emem account, and hand another agent a
short token that resolves to the same signed bytes.

## What you get

- **Signed answers.** Every reading comes with an Ed25519 receipt and an `emem:fact:` token. Anyone can check
  it offline at [emem.dev/verify](https://emem.dev/verify), without trusting emem.
- **One memory for every AI you use.** Claude, ChatGPT, Cursor and Copilot read and write the same account.
- **You decide what it may do.** You choose the scopes on emem's consent page, and you can disconnect
  the editor at any time from [emem.dev/account/connect](https://emem.dev/account/connect).

## Set up

1. Install the extension.
2. Open Copilot Chat in agent mode. The editor lists **emem** among its MCP servers.
3. The first time a tool runs, the editor asks you to sign in to emem in the browser. If you have no
   account, you can make one on that page.

The extension holds no key. The editor's own MCP client signs in with OAuth and keeps the token.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `emem.node` | `https://emem.dev` | The node to connect to. Use the address of a node you run yourself to keep everything on your machine or network. |
| `emem.allTools` | `false` | List every tool at once (`/mcp/full`) instead of the core set (`/mcp`). |

## Commands

- **emem: Open my account** opens the connect page, where you see and disconnect your apps.
- **emem: Verify a token in the browser** opens the offline verifier.

## Without the extension

Run **MCP: Add Server** from the Command Palette, choose **HTTP**, paste `https://emem.dev/mcp`, and name it
`emem`.

## Requirements

VS Code 1.101 or later, with GitHub Copilot.

## Licence

Apache-2.0. Source: [github.com/Vortx-AI/emem](https://github.com/Vortx-AI/emem/tree/main/integrations/vscode).
