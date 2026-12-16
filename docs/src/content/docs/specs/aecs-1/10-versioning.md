---
title: "8. Versioning"
---


AECS-1 follows semantic versioning (`MAJOR.MINOR.PATCH`):

- A PATCH release MUST NOT change any normative requirement.
- A MINOR release MAY add optional fields and MAY tighten requirements on any other field. For `messageId`, `threadId`, `metadata.date` and `metadata.timestamp` it MAY only narrow: where the previous version allowed more than one result for an input (an undefined case, a SHOULD or a MAY), it MAY require one of them. It MUST NOT change any of the four for an input where the previous version required exactly one result. Every narrowing MUST be listed in [§8.1](/aecs-1/specs/aecs-1/10-versioning/#81-release-history).
- Any other change requires a new MAJOR version.

The cut tags of [§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html) are reserved for refinement: a later MINOR version MAY model one of those constructs in place of cutting at it. That changes `content.text`, `clean`, `forAI`, `segments` and the presence of `hidden-content` in `processing.warnings` only for an HTML leaf that contains a cut tag, and in this version such a leaf always carries `hidden-content`.

`processing.specVersion` records MAJOR.MINOR (for example `"1.2"`).

**Referenced snapshots.** This version follows the WHATWG HTML Standard as of commit [`f63f8faa86838bae5fc2cc168a12023c89733354`](https://github.com/whatwg/html/tree/f63f8faa86838bae5fc2cc168a12023c89733354) (2026-12-14) and the WHATWG Encoding Standard, its label table and its index files, as of commit [`45c90d7e46727d282aaf7794fbae60973831749b`](https://github.com/whatwg/encoding/tree/45c90d7e46727d282aaf7794fbae60973831749b) (2026-12-10). A later version of this document can move to a newer snapshot, and lists any result that changes as a narrowing or as a MAJOR change under the rules above.

**Status.** *Draft* means the text can still change. *Stable* means the version is published and changes only under the rules above. Changes are proposed as issues or pull requests in the AECS repository; a normative change updates this document, the schema and the conformance fixtures together. Implementation changes never change this document.

Current version: **1.2.0-draft**

### 8.1 Release History

| Version | Date | Notes |
|---|---|---|
| 1.2.0-draft | 2026-12-15 | Honest threading guarantee with known divergences; `References` extraction defined; `rawFullEncoding` for octet fidelity; body selection, charset and HTML-to-text rules; `forAI` wire definition with `processing.forAITruncated`; invisible-character and hidden-HTML rules; new optional fields `metadata.sender`, `replyTo`, `receivedAt`, `autoSubmitted`, `listId`, `content.segments`, `thread.threadIdSource`, `signals`, `security`, `processing.producer`, `textSource`, `warnings`; RFC 5322 `Date` grammar; ordering tiebreak; security considerations rewritten as producer and consumer requirements; conformance profiles; `content.raw` deprecated; storage guidance moved out of the specification. Robustness limits, header line endings and charsets, invisible-character and hidden-HTML rules, and authentication-result rules hardened: cut tags (`frameset`, `select`, `svg`, `math`, `template`, `noscript`) end the readable HTML content, the document mode comes from the DOCTYPE, U+0000 in HTML follows the parser, `Content-Type` has a grammar, malformed `base64` has one decoding, every charset uses its WHATWG decoder and index, the WHATWG HTML and Encoding snapshots are pinned ([§8](/aecs-1/specs/aecs-1/10-versioning/)), and `date-unparseable` is required. Narrowings (inputs where 1.1 allowed more than one result): rule 4 `from_email` lowercasing (SHOULD in 1.1) and whitespace set; `References` extraction from a raw header; duplicate headers; header line endings and non-UTF-8 header octets; header lines that are neither a field nor a continuation, and a first line that starts with whitespace; encoded word validity (including a non-empty charset), per-word decoding and unknown charset labels; which charset labels are known (the WHATWG label table, with `replacement` and `x-user-defined` unknown); a byte order mark at the start of a header field value or of an encoded word's octets (removed, and selecting UTF-8 or UTF-16); a CR that is the last octet of the message (part of the last line ending); encoded words and delimiters in addresses and Message-IDs; which `From` entry is the first mailbox (entry splitting, group syntax, a second `:`, an unclosed `<`, White_Space inside `<...>`, and entries such as `MAILER-DAEMON`, `Mailer <>` or `a@` skipped as not mailboxes); a `From` field with no mailbox; Message-IDs containing whitespace or control characters (1.1 allowed the full RFC 5322 grammar as a MAY); the whitespace trimmed from a Message-ID (Unicode White_Space); `Date` values with no zone, an obsolete or unknown zone, a numeric zone with hours 24 to 99 or minutes 60 to 99 (unparseable), a wrong day-of-week (ignored), a two- or three-digit year, a year of more than four digits (unparseable), seconds of 60, or outside years 1 to 9999; a `Date` value surrounded by whitespace other than space and tab, such as U+00A0 (unparseable); ISO 8601 `Date` values (MAY in 1.1); the synthetic `messageId` form (RECOMMENDED in 1.1). No result that 1.1 required changes: the 1.1 fixtures are unchanged. |
| 1.1.1 | 2026-10-05 | Informative storage appendix. No normative change. |
| 1.1.0 | 2026-10-05 | Content preservation rules; `processing.cleanFallback`. |
| 1.0.0 | 2026-07-03 | First stable release. |
| 1.0.0-draft | 2026-06-29 | Initial public draft. |

### 8.2 Planned for 2.0

These changes would alter defined identifiers or remove fields, so they wait for a major version:

- Synthetic IDs in a reserved domain (`aecs.invalid`), and header IDs in that domain treated as not valid.
- Extracting several IDs from `In-Reply-To` for threading.
- Relaxing [§5.1](/aecs-1/specs/aecs-1/07-threading/#51-validity-of-a-message-id) validity (IDs without `@`), with a warning instead.
- Replacing the rule 4 hash with the synthetic `messageId`.
- Removing `content.raw`.
- `metadata.from` as an array.

---
