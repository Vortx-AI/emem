# emem docs in this repository

The full emem documentation is at [emem.dev/docs](https://emem.dev/docs/). It has the introduction, the quickstart,
tutorials, research notes and case studies.

This directory holds the pages that every emem node serves under `/docs/`:

- the open protocol: [protocol.md](protocol.md), the whitepapers, [registries.md](registries.md) and
  the [memory standard](standards/memory-v1.md)
- security: [security.md](security.md) and the [threat model](security/threat-model.md)
- running a node: [self-host.md](self-host.md), [operating.md](operators/operating.md), [errors.md](errors.md) and
  [developers/architecture.md](developers/architecture.md)
- the policies a node serves: [privacy](policies/privacy.md), [terms](policies/terms.md), [security](policies/security.md) and [support](policies/support.md)

The pages are built with mdbook (`book.toml`, `theme/`) and baked into the server binary.
