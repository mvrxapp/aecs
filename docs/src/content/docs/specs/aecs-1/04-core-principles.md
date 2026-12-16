---
title: "2. Core Principles"
---


- **Flexible by design.** All fields except `messageId` and `threadId` are optional. A producer populates what it can.
- **Non-destructive.** The original message can be carried unaltered. Derived levels are additions, not replacements.
- **Content-preserving cleanup.** Cleaner levels remove quoted history and signatures, never the sender's own words. A shorter body that has lost the sender's answer is a defect, not a saving ([§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation)).
- **Honest about loss.** Every cut, fallback or decoding problem is recorded in a structured field. In-band text markers are for readers, not for trust.
- **Deterministic identifiers.** `threadId` is a pure function of the message's own headers, so every conformant implementation produces the same value for the same message ([§5](/aecs-1/specs/aecs-1/07-threading/)).
- **Untrusted by default.** Every string in the object comes from the sender unless this document says otherwise ([§7](/aecs-1/specs/aecs-1/09-security-considerations/)).
- **UTC everywhere.** Instants are UTC, as ISO 8601 strings with a `Z` suffix or as Unix epoch seconds.
- **Pinned references.** Where this document follows a WHATWG living standard (HTML, Encoding), it follows the snapshot named in [§8](/aecs-1/specs/aecs-1/10-versioning/), so a later change upstream never changes a result without a new version of this document.

---
