---
title: "Appendix C: Versioning"
---


The SDK follows semantic versioning independently from the AECS-1 spec.

- `@mvrx/aecs` `0.x`: follows the AECS-1 1.2 draft (parser, threading, content levels); 1.1.1 is the stable AECS-1 release
- `@mvrx/aecs` `1.0.0`: released when the full SDK surface in this document is stable

The AECS-1 version an object follows is stamped in `processing.specVersion` (`"1.2"` by
default; override with the `specVersion` parse option).

### Release History

| Version | Date | Notes |
|---|---|---|
| 0.6.0-draft | 2026-12-15 | No longer a specification (formerly "AECS-SDK-1"); describes the example implementation as it follows the AECS-1 1.2 draft. [§3.2](/aecs-1/guides/typescript-sdk/03-core-api/#32-normalizedemail) adds `rawFullEncoding`, `threadIdSource`, `producer`, `warnings` and `x_attachmentErrors`; `forAI` is derived only from `clean` and never wrapped, so wrappers and attachment text apply only when rendering with `email.forAI()`. `processing.specVersion` is `"1.2"`. |
| 0.5.0-draft | 2026-10-05 | [§3.7](/aecs-1/guides/typescript-sdk/03-core-api/#37-storage--d1init--d1store) storage now follows [AECS-1 Appendix C](/aecs-1/guides/storage/): a small hot `aecs_messages` row (with `forai`) separate from `aecs_bodies`, side tables for participants, references and thread summaries, mailbox-scoped SHA-256 keys, `content.html` moved to R2, optional FTS5 search, and idempotent writes. The schema and statements are published as tested files in `examples/storage/`. [§3.8](/aecs-1/guides/typescript-sdk/03-core-api/#38-query-api) notes which tiers each query reads. |
| 0.4.0-draft | 2026-10-05 | Added [§6.3](/aecs-1/guides/typescript-sdk/06-ai-provider-interface/#63-decision-models-typed-answers) Decision Models: the typed `DecisionProvider` interface, connectors for TypeSafe Jev and Cloudflare Clef (System One wire format), a text-LLM adapter used until the OpenAI Decisions API publishes a schema, and `decideEmail()`. Implemented in `@mvrx/aecs/decisions`. No normative AECS-1 text changed. |
| 0.3.1-draft | 2026-10-05 | Synced to [AECS-1 v1.1.0](/aecs-1/specs/aecs-1/00-overview/) (content preservation). [§4](/aecs-1/guides/typescript-sdk/04-content-levels/) now describes the default cleaner accurately: authored lines after quotes are kept, quoted context is bounded, dividers are not quote boundaries, signature removal is size-limited, and an empty result falls back to `text`. Removed the incorrect claim that content is retained "when confidence is low". `processing.specVersion` is `"1.1"`; adds `processing.cleanFallback`. A custom `cleaner` now receives the full `text` instead of quote-stripped text. |
| 0.3.0-draft | 2026-07-03 | Synced to [AECS-1 v1.0.0 (Final, 2026-07-03)](/aecs-1/specs/aecs-1/00-overview/). Added the Implementation Status note (near the top of this document) and `Status: Roadmap` banners on every section that specifies a module not yet implemented in `@mvrx/aecs`, roadmap annotations on the [§2.2](/aecs-1/guides/typescript-sdk/02-installation-setup/#22-cloudflare-workers--full-setup) setup bindings and [§13](/aecs-1/guides/typescript-sdk/13-examples/)–[§14](/aecs-1/guides/typescript-sdk/14-extensibility/) examples/extensibility, plus a [§11](/aecs-1/guides/typescript-sdk/11-security-best-practices/) cross-reference to AECS-1 [§7](/aecs-1/specs/aecs-1/09-security-considerations/)'s security guidance. No normative algorithm text changed. |
| 0.2.0-draft | 2026-06-29 | Prior draft, written before AECS-1 was finalized. |
