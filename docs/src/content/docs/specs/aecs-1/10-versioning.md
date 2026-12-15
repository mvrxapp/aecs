---
title: "8. Versioning"
---


AECS-1 follows semantic versioning (`MAJOR.MINOR.PATCH`):

- A PATCH release MUST NOT change any normative requirement.
- A MINOR release MAY add optional fields and MAY tighten requirements on optional content levels. It MUST NOT change `messageId`, `threadId`, `metadata.date` or `metadata.timestamp` for any input whose result the previous version defined.
- Any other change requires a new MAJOR version.

`processing.specVersion` records MAJOR.MINOR (for example `"1.2"`).

**Status.** *Draft* means the text may still change. *Stable* means the version is published and changes only under the rules above. Changes are proposed as issues or pull requests in the AECS repository; a normative change updates this document, the schema and the conformance fixtures together. Implementation changes never change this document.

Current version: **1.2.0-draft**

### 8.1 Release History

| Version | Date | Notes |
|---|---|---|
| 1.2.0-draft | 2026-12-15 | Honest threading guarantee with known divergences; `References` extraction defined; `rawFullEncoding` for octet fidelity; body selection, charset and HTML-to-text rules; `forAI` wire definition with `processing.forAITruncated`; invisible-character and hidden-HTML rules; new optional fields `metadata.sender`, `replyTo`, `receivedAt`, `autoSubmitted`, `listId`, `content.segments`, `thread.threadIdSource`, `signals`, `security`, `processing.producer`, `textSource`, `warnings`; RFC 5322 `Date` grammar; ordering tiebreak; security considerations rewritten as producer and consumer requirements; conformance profiles; `content.raw` deprecated; storage guidance moved out of the specification. `metadata.date` and `metadata.timestamp` change only for inputs 1.1 left undefined (no zone, obsolete zones, two-digit years). |
| 1.1.1 | 2026-10-05 | Informative storage appendix. No normative change. |
| 1.1.0 | 2026-10-05 | Content preservation rules; `processing.cleanFallback`. |
| 1.0.0 | 2026-07-03 | First stable release. |
| 1.0.0-draft | 2026-06-29 | Initial public draft. |

### 8.2 Planned for 2.0

These changes would alter defined identifiers or remove fields, so they wait for a major version:

- Synthetic IDs in a reserved domain (`aecs.invalid`), and header IDs in that domain treated as not valid.
- Extracting several IDs from `In-Reply-To` for threading.
- Relaxing [§5.1](/aecs/specs/aecs-1/07-threading/#51-validity-of-a-message-id) validity (IDs without `@`), with a warning instead.
- Replacing the rule 4 hash with the synthetic `messageId`.
- Removing `content.raw`.
- `metadata.from` as an array.

---
