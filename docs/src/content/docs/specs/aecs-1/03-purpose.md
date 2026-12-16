---
title: "1. Purpose"
---


Raw email is noisy, inconsistently encoded, and poorly suited to direct consumption by AI systems. A single message can contain quoted reply chains, HTML markup, MIME multipart boundaries, transfer encodings, legacy header formats and content that a human never sees.

AECS-1 defines a normalised representation that:

- Provides several content levels, from the original octets to a bounded, AI-ready string
- Preserves the original message when required
- Derives a conversation identifier deterministically from the message alone
- Marks every place where content was cut, guessed or could not be decoded
- Remains flexible: no field beyond `messageId` and `threadId` is mandatory

### 1.1 Relation to Prior Art

- **JMAP** (RFC 8620, RFC 8621) defines a sync protocol and an `Email` object that mirrors the message with full fidelity. AECS-1 defines no transport. A JMAP `Email` (with its blob) is a valid input to an AECS-1 producer. JMAP has no reply-only, AI-ready content level, which is the gap AECS-1 fills. AECS-1 borrows JMAP's separation of sent and received times and its flags for encoding problems and truncation.
- **IMAP THREAD** (RFC 5256) and JMAP treat thread assignment as mailbox state. AECS-1 instead derives `threadId` from one message's own headers, trading completeness for statelessness ([§5.6](/aecs-1/specs/aecs-1/07-threading/#56-design-rationale-static-vs-dynamic-threading)).
- **Reply extraction** exists in Microsoft Graph (`uniqueBody`), inbound-mail APIs (stripped reply text) and open-source reply parsers. AECS-1 adds a documented preservation contract ([§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation)) and a portable fixture suite ([§10](/aecs-1/specs/aecs-1/12-conformance/)).

---
