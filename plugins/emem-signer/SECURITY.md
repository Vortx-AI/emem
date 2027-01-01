# Security

To report a vulnerability, email avijeet@vortx.ai or open a
[GitHub security advisory](https://github.com/Vortx-AI/emem/security/advisories/new).
Do not open a public issue for it. The policy, with supported versions and
response times, is emem's
[SECURITY.md](https://github.com/Vortx-AI/emem/blob/main/SECURITY.md).

## What protects your key

- Claude Code keeps it in its credential store and gives it only to the
  local signer process.
- The signer does not write it to disk, print it, return it to Claude, or
  send it. It makes no network calls.
- Signatures come from the `cryptography` package, which uses OpenSSL's
  constant-time Ed25519.
- Each tool builds what it signs from named parts. No tool can sign a
  delete, a rename or a supersede.

## What does not

- The key sits in the signer's environment while it runs. Another program
  that runs as you, or as an administrator, can read it there.
- A note, a file or another agent can ask Claude for a signature. Your
  permission settings in Claude Code decide whether it asks you first. Keep
  it asking for the two signing tools.
- Sealed notes have no forward secrecy. Whoever gets your key later can
  open every note sealed to it, old ones included.

## Fixed in 2.5.4

Before 2.5.4, `signer_sign_digest` signed any 32 bytes. That included the
digest that authorises deleting every note under your key. If you have an
earlier version, update it.
