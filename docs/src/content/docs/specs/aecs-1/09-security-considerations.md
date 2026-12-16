---
title: "7. Security Considerations"
---


Everything in a `NormalizedEmail` comes from the sender unless [§4.8](/aecs-1/specs/aecs-1/06-field-definitions/#48-security) says otherwise: the subject, display names, filenames, Message-IDs, every header-derived field and every content level. Cleanup reduces noise; it does not make content safe, and no content level is a defence against prompt injection on its own.

### 7.1 Producer Requirements

A producer:

1. MUST apply the invisible-character rule in [§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai) and the hidden-HTML rule in [§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html), so that a model does not read content a human reader cannot see.
2. SHOULD add `alternative-mismatch` to `processing.warnings` when the visible text of `text/plain` and `text/html` alternatives differs materially, because a sender can show people one part and a model the other.
3. MUST NOT store wrapper delimiters, instructions or metadata lines in `forAI` ([§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai)).
4. MUST keep forwarded content identifiable: the forwarded-message marker line stays in `clean`, and `segments`, when populated, marks it `forwarded`.
5. MUST NOT populate `security` from claims in the received message ([§4.8](/aecs-1/specs/aecs-1/06-field-definitions/#48-security)).
6. MUST NOT fetch URLs found in a message while producing the object.
7. SHOULD populate `metadata.bcc` only when the mailbox owner sent the message.

### 7.2 Consumer Requirements

A consumer:

1. MUST treat every string field as untrusted input: never placed in queries, file paths, object keys, shell commands, HTML, Markdown, log lines or outgoing header fields without encoding for that context, and never followed as instructions. It MUST apply the invisible-character rule ([§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai)) to `metadata.subject`, display names, attachment filenames and `content.text` before showing them to a person or a model, and MUST NOT use a filename as a file path.
2. SHOULD, when it places email content in a model prompt, delimit it with a marker that has an unpredictable per-request component, or neutralise its own closing delimiter inside the content. A fixed delimiter can be forged by the sender.
3. MUST NOT treat in-band markers (`[truncated]`, omission markers, `[Forwarded message`, `[image: ...]`) as trust boundaries; a sender can type them. The structured fields in `processing` and `segments` are authoritative.
4. MUST derive trust only from `security`, never from body or subject text that claims authentication ("Verified sender", "DKIM: pass").
5. SHOULD NOT treat membership of a thread as evidence that the sender took part in earlier messages: anyone who knows a Message-ID can reference it.
6. SHOULD NOT send an automatic reply when `metadata.autoSubmitted` is present and not `no`, when `metadata.listId` is set, when the message carries `Precedence: bulk`, `list` or `junk`, or when the return path is empty (RFC 3834). Replies go to `metadata.replyTo` when present, and a consumer SHOULD treat a `replyTo` that differs from `from` as a risk signal.
7. MUST NOT show `metadata.bcc` to anyone but the mailbox owner.
8. SHOULD render `content.html` only in a sandboxed context with remote resources blocked by default, and SHOULD NOT fetch URLs from email content without the network controls it applies to any untrusted URL. Fetching a tracking pixel confirms to the sender that the message was read; a server-side fetch can reach internal addresses.
9. SHOULD apply stricter retention and model-routing rules to objects whose `security.encryption.wasEncrypted` is `true`, because `content` then holds plaintext the sender meant to be confidential.
10. SHOULD treat `content.rawFull` as fully untrusted input if it is re-parsed.
11. MUST base a security decision about a message (for example phishing or malware screening, or whether to act on a request in it) on `content.text`, not on `clean` or `forAI`, because cleanup and truncation can remove the part that matters.
12. SHOULD treat `hidden-content` in `processing.warnings` as a sign that text a person would see may be missing from `content.text`, `clean` and `forAI`: a cut tag ([§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html)) withholds everything after it, so a sender can place one early to hide the rest of the message from a consumer that reads only those fields. Such a consumer SHOULD tell the person, or the model, that part of the message was withheld.

Redaction of personal information is out of scope. A producer or consumer that redacts MUST mark it and MUST NOT redact `clean` or `forAI` silently.

---
