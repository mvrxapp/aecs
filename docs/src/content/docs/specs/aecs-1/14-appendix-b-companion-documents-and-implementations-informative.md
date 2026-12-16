---
title: "Appendix B: Companion Documents and Implementations (Informative)"
---


Companion documents are optional and versioned separately. Nothing in them changes AECS-1 conformance.

- **AECS-ANN-1** (draft): a sidecar format for model outputs about a message or thread (classifications, probabilities, summaries, embeddings), keyed to `messageId` and to segment evidence references ([§4.3.5](/aecs-1/specs/aecs-1/06-field-definitions/#435-segments)). Model outputs never live inside `NormalizedEmail`.
- **AECS-PROFILES-1** (draft): a registry of consumer profiles (generative, decision, retrieval) that declares how each class of model reads a `NormalizedEmail`, each with a lifecycle status, so a profile can change or be withdrawn without touching AECS-1.

Example implementations, guides and storage advice are listed in the repository and are not part of this specification. No implementation is privileged; each is checked against the conformance suite like any other.
