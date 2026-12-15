# AECS Specifications

AECS-1 is the only normative AECS document. Companion documents are optional, versioned
separately, and never change AECS-1 conformance. Implementations, SDKs and guides live
outside this directory and are examples: if one disagrees with AECS-1, AECS-1 is right.

| Document | Status | Description |
|---|---|---|
| [AECS-1](./AECS-1-ai-email-consumption.md) | **1.2.0 Draft** (1.1.1 is the current stable release) | AI Email Consumption Specification: the `NormalizedEmail` object |
| [AECS-ANN-1](./AECS-ANN-1-annotations.md) | Draft outline | Annotations sidecar: model outputs about a message, kept outside it |
| [AECS-PROFILES-1](./AECS-PROFILES-1-consumer-profiles.md) | Draft outline | Consumer profiles registry ([`profiles/registry.json`](./profiles/registry.json)) |

The TypeScript SDK and Cloudflare material that was published here as "AECS-SDK-1" is an
implementation guide, not a specification. It now lives at
[`../guides/typescript-sdk-and-cloudflare.md`](../guides/typescript-sdk-and-cloudflare.md).

## Machine-checkable artefacts

- [`schema/normalized-email.schema.json`](./schema/normalized-email.schema.json): JSON Schema (draft 2020-12) for the shape of a `NormalizedEmail`. It accepts unknown properties so consumers stay forward-compatible (AECS-1 §9).
- [`conformance/`](./conformance/): fixtures mapped to the conformance points in AECS-1 §10, a driver contract so any language can run them, and an independent checker (`verify.py`).
- PDF: build with `node specs/publication/build-aecs-1-pdf.mjs`. A PDF is published with each stable release, not with drafts.
