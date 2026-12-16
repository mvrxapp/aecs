---
title: "5. Threading"
---


In this section, whitespace means characters with the Unicode White_Space property.

### 5.1 Validity of a Message-ID

A **valid Message-ID** is a value that, after trimming surrounding whitespace and stripping one optional pair of enclosing angle brackets, is non-empty, contains no whitespace and no control character (Unicode general category Cc), and contains exactly one `@` with at least one character on each side. Implementations MAY apply the full RFC 5322 `msg-id` grammar, but the result of [§5.3](/aecs-1/specs/aecs-1/07-threading/#53-algorithm) MUST NOT depend on the stricter check. A value that is absent, empty or fails this test is not valid.

Message-IDs are compared octet for octet, case-sensitively, after the enclosing angle brackets and surrounding whitespace are removed.

### 5.2 Extracting Message-IDs

To extract Message-IDs from `References`: unfold the value (remove each CRLF or bare LF that comes before a space or tab), remove comments, then take every substring that is `<`, one or more characters other than `<`, `>` and whitespace, then `>`, without its brackets. If there is none, split the value on whitespace and commas and take each non-empty piece that contains neither `<` nor `>`. An unclosed comment runs to the end of the value.

`thread.inReplyTo` is the first Message-ID extracted from `In-Reply-To` by the same procedure. For the `In-Reply-To` rule in [§5.3](/aecs-1/specs/aecs-1/07-threading/#53-algorithm), the header's whole value is tested for validity as in AECS-1.1; extraction of several IDs from `In-Reply-To` is planned for 2.0 ([§8.2](/aecs-1/specs/aecs-1/10-versioning/#82-planned-for-20)).

### 5.3 Algorithm

All implementations MUST calculate `threadId` by the first rule that applies:

1. `References` is present: the first extracted entry ([§5.2](/aecs-1/specs/aecs-1/07-threading/#52-extracting-message-ids)) that is a valid Message-ID. Invalid entries are skipped. `threadIdSource` is `references`.
2. Otherwise, `In-Reply-To` is present and valid: its value. `threadIdSource` is `in-reply-to`.
3. Otherwise, the message's own `Message-ID` is present and valid: its value. `threadIdSource` is `message-id`.
4. Otherwise: `SHA-256(from_email + ":" + subject_lowercased_trimmed + ":" + date_utc_iso8601)`, lowercase hex, encoded per [§5.5](/aecs-1/specs/aecs-1/07-threading/#55-encoding-for-the-fallback-hash-rule-4). `threadIdSource` is `fallback`.

Exactly one enclosing pair of angle brackets, and surrounding whitespace, MUST be removed from every Message-ID before comparison or storage. When `References` is present but holds no valid entry, the next rule applies.

### 5.4 What the Guarantee Covers

`threadId` MUST be a pure function of the message's own headers. Two conformant implementations given the same message MUST produce the same `threadId`, whatever order messages arrive in.

This document does not guarantee that every message of one conversation receives the same `threadId`. Known divergences:

1. Reply chains that carry `In-Reply-To` without `References`: each reply takes its parent's ID.
2. `References` lists shortened by the sending client, so the first entry changes mid-conversation.
3. Replies to a message without a valid `Message-ID`: the parent has a fallback hash, its replies do not.
4. Forwards, which join or leave the thread depending on whether the forwarding client copied `References`.
5. `In-Reply-To` headers with several IDs, which fail the validity test in this version.
6. Doubled angle brackets: `Message-ID: <<a@example.com>>` gives the `messageId` `<a@example.com>` ([§5.1](/aecs-1/specs/aecs-1/07-threading/#51-validity-of-a-message-id)), while a reply's `References: <<a@example.com>>` gives `a@example.com` ([§5.2](/aecs-1/specs/aecs-1/07-threading/#52-extracting-message-ids)), so the two never match.

A fallback (rule 4) `threadId` groups only copies of the same message, because the date is an input. Implementations SHOULD log a warning when rule 4 is used.

Applications MAY merge `threadId`s into larger conversations at their own layer. They MUST NOT rewrite `threadId` when they do.

### 5.5 Encoding for the Fallback Hash (Rule 4)

- `from_email` is the addr-spec of `metadata.from`, lowercased with the same case mapping as the subject. A missing address contributes the empty string. AECS-1.1 made the lowercasing a SHOULD, so a rule 4 `threadId` from a producer below 1.2 (`processing.specVersion` below `1.2`, or absent) might be the hash of the address as written. A `threadId` with no `@` is always a rule 4 hash. A stored `threadId` is never rewritten ([§5.4](/aecs-1/specs/aecs-1/07-threading/#54-what-the-guarantee-covers)); an application that re-normalises such a message links the old and new values at its own layer.
- `subject_lowercased_trimmed` is the decoded Unicode subject, lowercased with the locale-independent Unicode default case mapping (the full lowercase mapping, including the context rule for final sigma), with leading and trailing whitespace trimmed. A missing subject contributes the empty string.
- `date_utc_iso8601` is `metadata.date` ([§6](/aecs-1/specs/aecs-1/08-timestamps/)). When `metadata.date` is `null` it contributes the empty string; the separating `:` remains.
- Each of the three inputs MUST be Unicode NFC-normalised before concatenation, and the concatenated string MUST be UTF-8 encoded before hashing.

### 5.6 Design Rationale: Static vs. Dynamic Threading

Clients that implement the Jamie Zawinski ("JWZ") algorithm, IMAP `THREAD=REFERENCES` and JMAP build threads as mailbox state, re-parenting messages as earlier context arrives. AECS-1 deliberately does not: `threadId` is computable from one message, needs no external state and never changes after it is assigned. The cost is the list in [§5.4](/aecs-1/specs/aecs-1/07-threading/#54-what-the-guarantee-covers).

---
