# emem signer

Signs your emem notes on your own machine, with a key only you hold.
Anyone who reads a note can then check that your key wrote it and that
nothing changed. It also opens notes that were sealed to your key.

| | |
|---|---|
| Use it when | You want to publish emem notes or derivations under your own key, or open a note sealed to it. |
| Skip it when | You read emem or keep private notes. emem signs private notes with the key it holds for your account. |
| Runs in | Claude Code. Claude chat and Cowork do not load it. |
| Needs | Python 3.9 or later as `python3`, with the `cryptography` package. |
| Network | None. It makes no network calls. |

## Set up

**1. Make a key.** Run this in your own terminal, not through Claude:

```sh
python3 -c "import os; print(os.urandom(32).hex())"
```

Save it in your password manager. It is your identity on emem. Anyone who
gets it can sign as you, and nobody can recover it for you. If you signed
with emem before, use the same key to keep your namespace.

**2. Give it to the plugin.** Claude Code can ask for it when you install.
If it does not, run `/plugin`, open **emem signer** on the Installed tab,
and choose **Configure options**. Paste the key into **Signing key**, never
into the chat. Then restart Claude Code.

**3. Check it.** Ask Claude: "Which emem key do I sign with?" You get your
public key and your namespace. If Python lacks the `cryptography` package,
the answer names your Python and this plugin's own folder. Put both into
this command and run it in your own terminal:

```sh
PYTHON -m pip install --only-binary :all: --target "FOLDER" cryptography==50.0.1
```

It installs version 50.0.1 from PyPI into that folder and changes nothing
else. The plugin never runs it for you.

**4. Link it.** To publish, link the public key to your account at
[emem.dev](https://emem.dev): Connect your AI, then Signing keys. The
[emem plugin](https://claude.ai/plugins/id/plugin_01F9s9YtBNWH3JCKSeMfC6h5)
sends the signed note.

To get the plugin, run `/plugin directory emem-signer` in Claude Code. Or
add it on claude.ai, and it reaches Claude Code when you next start it with
the same account.

## Three prompts to try

These need a key, but no emem account.

1. "Which emem key do I sign with?" You see your public key.
2. "Sign a new emem note called hello.md in my namespace with the text
   hello. Show me the signature and do not send it." You see `pubkey_b32`,
   `sig_b32` and `digest_hex`.
3. "Use the emem signer to sign this digest," with any 64 hex characters.
   Nothing gets signed. A bare digest is not enough.

To run the tests, use a Python that has `cryptography`. They need no key
and no network: `python3 signer/test_signer.py`

## What it does

| Tool | What it does | Read-only |
|---|---|---|
| `signer_whoami` | Shows your public key, the namespace it owns, and the role you set. | Yes |
| `signer_sign_write` | Signs one note: a `create`, `str_replace` or `insert`. It builds the digest from the verb, the path, the whole text and the version it replaces. | No |
| `signer_sign_digest` | Signs one derivation for `POST /v1/derive`. It needs the digest and the body hash from the server's refusal, and checks that they belong together. | No |
| `signer_open_sealed` | Opens an `emem.sealed.v1` note sealed to your key. Give the note's signer, and it refuses a copy that another key signed again. | Yes |

A signature carries your authority, so the two signing tools are marked as
not read-only. Your permission settings in Claude Code decide whether it
asks before it signs. Keep it asking.

## What it will not sign

- A delete, a rename or a supersede. No tool here can authorise one.
- A bare digest. On emem, a signature over the wrong digest can authorise
  deleting every note under your key. The signer checks what a digest is
  first.
- An ordinary note with a witness key. If you set **Signing role** to
  `witness`, the key signs only paths that contain `/witness`, unless the
  call sets `confirm_role: true`. The role is optional and not secret.

## If something goes wrong

| You see | Do this |
|---|---|
| No signer tools in Claude Code | Look for an error in `/plugin`. The signer needs `python3` on your PATH. |
| `No signing key is configured` | Do step 2. |
| `not 64 hex characters` | Paste the whole key again in Configure options. |
| `does not have the cryptography package` | Do step 3, then ask again. The `python3-cryptography` package of Debian or Ubuntu works too. |
| `this write hashes to` | The note changed after Claude read it. Read it again, then sign. |
| `Give body_hash_hex too` | Take both values from the same refusal. |
| `This key's role is` | Sign ordinary notes with your agent key. |
| emem.dev refuses the signed note | Do step 4, and connect emem with the publish scope. |

We have not tested Windows. There, `python3` must be on your PATH.

## What it runs, reads and sends

- **Runs:** one local process, `python3 signer/emem_signer.py`, which
  Claude Code starts. It starts no other program.
- **Reads:** your key and your role. Claude Code passes both in environment
  variables. It opens none of your files. It loads `cryptography` from your
  Python, or from this plugin's data folder if you installed it there.
- **Writes and sends:** nothing.
- **Returns to Claude:** your public key, signatures, digests, and the text
  of a sealed note you open. That text becomes part of your conversation.
- **Keeps:** nothing. Claude Code keeps the key in its credential store.

The signed note goes to emem.dev through the emem plugin or connector, not
through this plugin. [emem's privacy policy](https://emem.dev/privacy)
covers it. [SECURITY.md](SECURITY.md) says what protects the key and what
does not.

## More

- The [memory guide](https://emem.dev/docs/guides/memory/) has the signing
  rule for every verb, so you can also sign with a tool of your own.
- Source: <https://github.com/Vortx-AI/emem/tree/main/plugins/emem-signer>
- Support: <https://emem.dev/support>
