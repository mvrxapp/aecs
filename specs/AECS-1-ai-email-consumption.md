# AECS-1: AI Email Consumption Specification

**Version:** 1.2.0-draft  
**Status:** Draft  
**Date:** 2026-12-15  
**Authors:** MVRX Group  
**Licence:** CC0 1.0 (public domain)

---

## Abstract

This specification defines `NormalizedEmail`, a JSON representation of one parsed RFC 5322 message that is suitable for AI and LLM consumption, storage, and conversation threading. It defines the shape of the object, how each field is derived from the message, and what a producer does to keep untrusted content from being mistaken for trusted content. Transport, mailbox management, platform integration and the performance of authentication are out of scope. [§4.8](#48-security) defines how authentication results, once obtained by a trusted boundary, are represented.

This document is the only normative AECS text. Implementations, SDKs and guides are examples. If one of them disagrees with this document, this document is right.

---

## Conventions Used in This Document

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT",
"RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted
as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and
[RFC 8174](https://www.rfc-editor.org/rfc/rfc8174) when, and only when, they appear in all
capitals, as shown here.

A **producer** creates `NormalizedEmail` objects from messages. A **consumer** reads them. One implementation can be both.

---

## 1. Purpose

Raw email is noisy, inconsistently encoded, and poorly suited to direct consumption by AI systems. A single message can contain quoted reply chains, HTML markup, MIME multipart boundaries, transfer encodings, legacy header formats and content that a human never sees.

AECS-1 defines a normalised representation that:

- Provides several content levels, from the original octets to a bounded, AI-ready string
- Preserves the original message when required
- Derives a conversation identifier deterministically from the message alone
- Marks every place where content was cut, guessed or could not be decoded
- Remains flexible: no field beyond `messageId` and `threadId` is mandatory

### 1.1 Relation to Prior Art

- **JMAP** (RFC 8620, RFC 8621) defines a sync protocol and an `Email` object that mirrors the message with full fidelity. AECS-1 defines no transport. A JMAP `Email` (with its blob) is a valid input to an AECS-1 producer. JMAP has no reply-only, AI-ready content level, which is the gap AECS-1 fills. AECS-1 borrows JMAP's separation of sent and received times and its flags for encoding problems and truncation.
- **IMAP THREAD** (RFC 5256) and JMAP treat thread assignment as mailbox state. AECS-1 instead derives `threadId` from one message's own headers, trading completeness for statelessness ([§5.6](#56-design-rationale-static-vs-dynamic-threading)).
- **Reply extraction** exists in Microsoft Graph (`uniqueBody`), inbound-mail APIs (stripped reply text) and open-source reply parsers. AECS-1 adds a documented preservation contract ([§4.3.1](#431-content-preservation)) and a portable fixture suite ([§10](#10-conformance)).

---

## 2. Core Principles

- **Flexible by design.** All fields except `messageId` and `threadId` are optional. A producer populates what it can.
- **Non-destructive.** The original message can be carried unaltered. Derived levels are additions, not replacements.
- **Content-preserving cleanup.** Cleaner levels remove quoted history and signatures, never the sender's own words. A shorter body that has lost the sender's answer is a defect, not a saving ([§4.3.1](#431-content-preservation)).
- **Honest about loss.** Every cut, fallback or decoding problem is recorded in a structured field. In-band text markers are for readers, not for trust.
- **Deterministic identifiers.** `threadId` is a pure function of the message's own headers, so every conformant implementation produces the same value for the same message ([§5](#5-threading)).
- **Untrusted by default.** Every string in the object comes from the sender unless this document says otherwise ([§7](#7-security-considerations)).
- **UTC everywhere.** Instants are UTC, as ISO 8601 strings with a `Z` suffix or as Unix epoch seconds.
- **Pinned references.** Where this document follows a WHATWG living standard (HTML, Encoding), it follows the snapshot named in [§8](#8-versioning), so a later change upstream never changes a result without a new version of this document.

---

## 3. NormalizedEmail Schema

Overview. Every property except `messageId` and `threadId` is optional. Types and nullability are defined in [§4](#4-field-definitions) and in `specs/schema/normalized-email.schema.json`.

```json
{
  "messageId": "string",
  "threadId": "string",

  "metadata": {
    "from":      "Address | null",
    "sender":    "Address | null",
    "replyTo":   ["Address"],
    "to":        ["Address"],
    "cc":        ["Address"],
    "bcc":       ["Address"],
    "subject":   "string | null",
    "date":      "string | null",
    "timestamp": "integer | null",
    "receivedAt": "string | null",
    "autoSubmitted": "string | null",
    "listId":    "string | null"
  },

  "content": {
    "rawFull":  "string | null",
    "rawFullEncoding": "\"utf8\" | \"base64\" | null",
    "raw":      "string | null",
    "html":     "string | null",
    "text":     "string | null",
    "clean":    "string | null",
    "forAI":    "string | null",
    "segments": [{ "id": "string", "kind": "string", "text": "string" }]
  },

  "thread": {
    "position":   "integer | null",
    "inReplyTo":  "string | null",
    "references": ["string"],
    "threadIdSource": "string | null"
  },

  "attachments": [
    {
      "id":          "string | null",
      "filename":    "string",
      "contentType": "string",
      "size":        "integer",
      "cid":         "string | null"
    }
  ],

  "signals": {
    "isReply":   "boolean | null",
    "isForward": "boolean | null",
    "hasListUnsubscribe": "boolean | null"
  },

  "security": {
    "verifiedAt":   "string | null",
    "verifier":     "string | null",
    "sourceDigest": { "alg": "string", "value": "string" },
    "authResults":  [{ "method": "string", "result": "string" }],
    "signatures":   [{ "format": "string", "result": "string" }],
    "encryption":   { "wasEncrypted": "boolean" }
  },

  "processing": {
    "processedAt":    "string",
    "specVersion":    "string",
    "producer":       { "name": "string", "version": "string" },
    "textSource":     "\"text/plain\" | \"text/html\" | null",
    "cleanFallback":  "boolean",
    "forAITruncated": "boolean",
    "warnings":       ["string"]
  }
}
```

---

## 4. Field Definitions

**Absent and null.** A producer MUST represent an unpopulated optional field by omitting it or, where its type includes null, by `null`. A consumer MUST treat omission and `null` identically for every optional property, including objects. Where this document defines a property as an array, a producer that populates it MUST use an array (empty when there is nothing to list), never `null`.

### 4.1 Top-Level

| Field | Type | Required | Description |
|---|---|---|---|
| `messageId` | string | **Yes** | The `Message-ID` header, normalised per [§5.1](#51-validity-of-a-message-id). When the header is absent or not valid, a synthetic ID per [§4.1.1](#411-synthetic-messageid). |
| `threadId` | string | **Yes** | Conversation identifier, derived per [§5](#5-threading). |
| `metadata` | object \| null | No | Parsed header fields ([§4.2](#42-metadata)). |
| `content` | object \| null | No | The body at several processing levels ([§4.3](#43-content)). |
| `thread` | object \| null | No | Threading headers and position ([§4.4](#44-thread)). |
| `attachments` | array | No | One entry per attachment ([§4.5](#45-attachments)). |
| `processing` | object \| null | No | How this object was produced ([§4.6](#46-processing)). |
| `signals` | object \| null | No | Deterministic facts for decision logic ([§4.7](#47-signals)). |
| `security` | object \| null | No | Verified security facts ([§4.8](#48-security)). |

**Identity scope.** `messageId` and `threadId` are chosen or influenced by the sender. They are not globally unique, and a `threadId` is meaningful only within one mailbox. The same `messageId` can legitimately arrive in several mailboxes, and two different messages can carry the same `messageId`. A consumer MUST NOT use either value alone as a global key, and SHOULD treat a second arrival of a `messageId` with different content as a conflict to keep, not a duplicate to drop.

#### 4.1.1 Synthetic `messageId`

When the `Message-ID` header is absent or not valid, a producer MUST still produce a non-null `messageId`. It MUST be deterministic: the same source message MUST always yield the same ID, and the producer MUST add `message-id-synthesized` to `processing.warnings`.

When the original message octets are available, the form MUST be:

```
generated-{prefix}@aecs.local
```

where `{prefix}` is the first 32 characters of the lowercase hex SHA-256 digest of the original message octets (the octets represented by `content.rawFull`, [§4.3](#43-content)). The digest is computed over octets, never over a decoded string. Producers without the original octets MUST document their deterministic scheme. A synthetic ID MUST NOT be used when a valid `Message-ID` header is present.

A sender can write a `Message-ID` header that looks synthetic. Consumers MUST NOT infer that an ID was synthesised from its form; `processing.warnings` is the only signal.

### 4.2 `metadata`

| Field | Type | Description |
|---|---|---|
| `from` | Address \| null | The first mailbox in the `From` header. |
| `sender` | Address \| null | The `Sender` header. |
| `replyTo` | Address[] | The `Reply-To` header. Empty when absent. |
| `to` | Address[] | The `To` header. |
| `cc` | Address[] | The `Cc` header. |
| `bcc` | Address[] | The `Bcc` header, which received messages usually lack. See [§7](#7-security-considerations). |
| `subject` | string \| null | The first `Subject` field's value, trimmed of White_Space, with encoded words then decoded. The decoded text is not trimmed again. |
| `date` | string \| null | The `Date` header as ISO 8601 UTC ([§6](#6-timestamps)). |
| `timestamp` | integer \| null | `date` as Unix epoch seconds ([§6](#6-timestamps)). |
| `receivedAt` | string \| null | When the system of record received the message ([§6.2](#62-receivedat)). |
| `autoSubmitted` | string \| null | The `Auto-Submitted` header value (RFC 3834) before any `;`, trimmed and lowercased. |
| `listId` | string \| null | The identifier inside the angle brackets of the `List-Id` header (RFC 2919). |

**Address object:** `{ "name": string | null, "email": string }`. `email` is the addr-spec with angle brackets and display name removed. `name` is the decoded display name, or `null` when there is none.

Header rules:

- These rules apply to the message header section and to the header section of every MIME part. A header line ends at CRLF, at a bare LF or at the end of the message or part, and a CR that is the last octet of the message or part belongs to that last line ending. Any other bare CR is part of the value. A header section ends at the first empty line, or at the end of the message or part.
- A line that starts with a space or tab continues the previous field: the line, without its line ending, is appended to the value (unfolding). Any other line that contains a `:` starts a field; its name is the text before the first `:` with spaces and tabs trimmed, compared ASCII case-insensitively. Before the first field there is no previous field, so a first line that starts with a space or tab is read the same way: a field if it contains a `:`. A line that is neither (no `:` and not a continuation) is skipped: it ends neither the header section nor the field before it, so a continuation line after it still continues that field, and the producer MUST add `malformed-mime` to `processing.warnings`.
- Encoded words (RFC 2047) and raw UTF-8 header values (RFC 6532) MUST be decoded to Unicode. A header field's value (the octets after its first `:`, unfolded) is decoded as a text leaf with no charset is ([§4.3.2](#432-body-selection)): as UTF-8, or as `windows-1252` when the octets are not valid UTF-8, under the same byte order mark rule. When it falls back to `windows-1252` or produces a replacement character, the producer MUST add `charset-fallback` to `processing.warnings`.
- An encoded word is `=?charset?encoding?payload?=`, where `charset` is non-empty, `charset` and `payload` contain no `?`, no whitespace and no character U+001C to U+001F, and `encoding` is `B` or `Q` in either case. It is recognised wherever it occurs in an unstructured value or a display name, including inside a quoted string and next to other text. A `B` payload is valid only when it is complete groups of four characters of the base64 alphabet (RFC 4648 §4), with padding (`=` or `==`) only at the end of the last group; an empty payload is valid, and unused bits in the last group are ignored. A `Q` payload is valid only when it is ASCII and every `=` is followed by two hexadecimal digits (`0` to `9`, `A` to `F`, `a` to `f`); `_` stands for a space and every other character for itself. Any other encoded word is syntactically invalid and stays literal, so `=?utf-8?Q?=ZZ?=` and `=?utf-8?B?SGVsbG8?=` (unpadded) are kept as written.
- Each encoded word is decoded to Unicode on its own: adjacent encoded words are never joined before decoding, so a multi-octet character split across two words gives replacement characters (`=?utf-8?Q?caf=C3?= =?utf-8?Q?=A9?=` decodes to `caf` and two U+FFFD). Whitespace between two adjacent encoded words that are both valid is removed; any other text is kept. An RFC 2231 language suffix (`*` and what follows) is removed from the charset label, which is then resolved and the octets decoded as for a text leaf ([§4.3.2](#432-body-selection)), including the byte order mark rule, with the same `charset-fallback` warning: an unknown label is ignored, so the octets are decoded as UTF-8, or as `windows-1252` when they are not valid UTF-8, and octets that are not valid under a known label become U+FFFD.
- Structure is parsed before decoding: decoded text never supplies a delimiter, and encoded words are not decoded inside an addr-spec or a Message-ID.
- When a header that RFC 5322 or MIME allows only once (`From`, `Sender`, `Reply-To`, `To`, `Cc`, `Bcc`, `Subject`, `Date`, `Message-ID`, `In-Reply-To`, `References`, `MIME-Version`, `Content-Type`, `Content-Transfer-Encoding`, `Content-Disposition`) occurs more than once in the message header or in a MIME part header, a producer MUST use the first occurrence and MUST add `duplicate-header` to `processing.warnings`.
- Address fields are read as entries. Outside quoted strings, comments and angle brackets, a comma or a `;` ends the current entry, and every `:` discards the text before it in the current entry. Inside `<...>` only `>` is recognised, and it ends the brackets. An unclosed quoted string, comment or `<` runs to the end of the field. An entry's addr-spec is the text inside its first `<...>`; when the entry has no closed `<...>`, including when its `<` is never closed, the addr-spec is the whole entry with comments removed. Either form is trimmed of Unicode White_Space at both ends, and whitespace means White_Space, as in [§5](#5-threading). It is a mailbox only if it has no whitespace or control character and an `@` with a character on each side; other entries are skipped. The display name is the entry's text before that `<`, with comments and double quotes removed, trimmed, with encoded words decoded, and trimmed again; it is `null` when empty, and an entry without a closed `<...>` has none. So `A < a@example.com >` is the mailbox `a@example.com` named `A`, and `A <a@example.com, b@example.com` is one entry that holds no mailbox.
- Group syntax (`Team: a@example.com, b@example.com;`) is flattened into its member addresses by the rule above: the `:` discards the group name and the `;` ends the last member. A second `:` discards again, so `Outer: Inner: a@example.com;` holds `a@example.com`. An empty group contributes nothing. For example, `Team:;, b@example.org` holds one mailbox, `b@example.org`.
- `metadata.from` is the first mailbox in the first `From` field. A consumer that needs all authors reads `rawFull`. When `From` holds no mailbox (for example `MAILER-DAEMON`, `Mailer <>` or `a@`), `metadata.from` is `null`.
- `autoSubmitted`, `listId`, `replyTo` and `sender` are sender-asserted, like every header. They are useful for routing and loop prevention ([§7.2](#72-consumer-requirements)) and carry no trust.

### 4.3 `content`

The same body at several levels. A producer SHOULD populate every level it can. Levels it cannot produce are absent or `null`.

| Field | Description |
|---|---|
| `rawFull` | The complete original message: headers, MIME structure and encodings, exactly as received. |
| `rawFullEncoding` | How `rawFull` carries the octets: `"utf8"` or `"base64"`. Absent or `null` means `"utf8"`. |
| `raw` | **Deprecated; to be removed in 2.0.** The selected body part after transfer and charset decoding, before line-ending normalisation or HTML conversion. Quoted history is retained. |
| `html` | The HTML body ([§4.3.2](#432-body-selection)), decoded to Unicode, with LF line endings (each CRLF and each bare CR becomes LF), and otherwise unaltered. `null` when the message has no HTML body. |
| `text` | The plain-text body ([§4.3.2](#432-body-selection)), decoded, with LF line endings. Quoted history and signatures are retained. |
| `clean` | `text` with quoted history and signatures removed under [§4.3.1](#431-content-preservation). |
| `forAI` | A bounded rendering of `clean` for model input ([§4.3.4](#434-forai)). |
| `segments` | `clean` as an ordered list of typed segments ([§4.3.5](#435-segments)). |

**`rawFull` fidelity.** `rawFull` represents the original message octets. If the octets are valid UTF-8 and contain no 0x00 octet, `rawFull` MUST carry them as a JSON string and `rawFullEncoding` is `"utf8"` or absent. Otherwise `rawFull` MUST be the base64 encoding (RFC 4648 §4) of the octets and `rawFullEncoding` MUST be `"base64"`. A producer MUST NOT decode `rawFull` with replacement characters, re-encode it or normalise its line endings. `rawFull` is complete or absent, never truncated.

**Choosing a level.** `forAI` is the RECOMMENDED primary input for a model. `clean` and `forAI` are lossy by design: cleanup heuristics can be wrong, and `forAI` can be cut to a limit. A consumer that acts on the body (classifying, routing, replying or deciding) SHOULD keep `text` available, and SHOULD use it when `processing.cleanFallback` or `processing.forAITruncated` is `true` and the removed part might hold the evidence the task depends on.

#### 4.3.1 Content Preservation

These rules define what cleanup can remove when producing `clean` from `text`. They apply whatever heuristics an implementation uses. Each line of `text` is one of these kinds:

| Kind | Definition |
|---|---|
| Quoted line | A line whose first non-whitespace character is `>`. |
| Attribution line | A line that introduces quoted text, such as `On <date>, <name> wrote:`, including that attribution when the sending client wraps it onto a second line ending in `wrote:`. |
| Unprefixed history | Everything from an unprefixed history marker to the end of `text`. The markers are an `Original Message` separator line (for example `-----Original Message-----`), or a reply or forward header block: a line starting `From:` followed within five lines by a line starting `Sent:`, `Date:`, `To:` or `Subject:`. A divider line directly above such a header block, or directly above an `Original Message` separator line, belongs to the history. A header block directly below a forwarded-message marker (for example `---------- Forwarded message ---------` or `Begin forwarded message:`) is **not** history: it introduces forwarded content, which counts as authored for these rules. |
| Signature block | A short trailing block that starts at a signature marker: the RFC 3676 delimiter `-- `, a mobile-client line such as `Sent from my iPhone`, a confidentiality disclaimer, or a closing salutation. |
| Authored line | Any non-blank line that is none of the above. |

Rules:

1. Cleanup MUST NOT remove an authored line. This includes authored lines below or between quoted lines (bottom-posted and inline replies).
2. Cleanup MAY remove attribution lines, unprefixed history, and quoted lines that follow the last authored line.
3. Quoted lines that come before an authored line SHOULD be kept as context, because an answer like "No." means nothing without its question. An implementation MAY bound this context, and MUST replace lines it drops with a visible omission marker such as `> [5 quoted lines omitted]`.
4. A divider line on its own (a line made only of `_`, `-`, `=`, `*` or similar characters) MUST NOT be treated as the start of quoted history.
5. A signature block MUST be trailing. An implementation SHOULD NOT treat a block of more than 10 non-empty lines (15 for a confidentiality disclaimer) as a signature: when more text follows a marker than that, the marker is a lookalike and the text is kept.
6. If `text` is non-empty and cleanup would leave `clean` empty, `clean` MUST instead be `text` with the invisible-character rule ([§4.3.4](#434-forai)) applied, and `processing.cleanFallback` MUST be `true`.

The markers above are English-language patterns. Clients in other languages use other wording; when an implementation is unsure whether a line is history, it MUST keep the line. The fixtures in `specs/conformance/content/` are the normative minimum for these rules.

#### 4.3.2 Body Selection

A producer that parses MIME MUST select the body as follows. A **text leaf** is a `text/plain` or `text/html` part whose `Content-Disposition` is not `attachment` and which has no filename.

1. Walk the MIME tree depth-first, in order.
2. In `multipart/alternative`, select the first alternative, in order, that contains a non-empty `text/plain` text leaf, searching nested multiparts. If there is none, select the first alternative that contains a `text/html` text leaf. Unselected `text/plain` and `text/html` alternatives are neither body nor attachments. Any other unselected alternative (for example `text/calendar`) is an attachment.
3. In `multipart/signed`, process only the first part. The signature part is not an attachment; a producer that verifies it records the result in `security.signatures` ([§4.8](#48-security)).
4. In any other multipart, process the parts in order. Every text leaf is part of the body, in order, separated by one blank line.
5. Every other leaf is an attachment ([§4.5](#45-attachments)), including `message/rfc822` (not descended into), `text/calendar`, `application/ms-tnef`, and encrypted content the producer does not decrypt (`multipart/encrypted`, `application/pkcs7-mime`).
6. A message with no MIME structure is a single `text/plain` leaf.

`content.text` is built from the selected text leaves. A selected `text/html` leaf contributes its text rendering ([§4.3.3](#433-deriving-text-from-html)). `processing.textSource` is `"text/html"` when any selected leaf is HTML, otherwise `"text/plain"`. `content.html` is, in this order of precedence: the first selected `text/html` leaf in document order, if any leaf of that type was selected; otherwise, where a `multipart/alternative` had its `text/plain` part selected, the first `text/html` text leaf among the unselected alternatives in document order; otherwise `null`. A selected `text/html` leaf that comes later in the message takes precedence over an unselected alternative that comes earlier.

When no text leaf is selected (for example an encrypted body the producer does not decrypt), `text`, `clean`, `forAI` and `segments` are absent or `null`, and the producer MUST add `opaque-body` to `processing.warnings`. A producer that decrypts MUST record that in `security.encryption`.

Decoding:

- A `Content-Type` value is read after comments outside quoted strings are removed (an unclosed comment runs to the end; a backslash inside a comment or quoted string escapes the next character). What remains MUST match `type "/" subtype *(";" [name "=" value])`, with optional spaces and tabs before and after every element, where `type`, `subtype` and `name` are tokens (RFC 2045: characters `!` to `~` other than `()<>@,;:\"/[]?=`) and `value` is a token or a closed quoted string. Type, subtype and names are compared ASCII case-insensitively; when a name occurs twice, the first counts; `charset*` (RFC 2231) is a different name from `charset` and is ignored. An empty value, or any other value, is malformed: the producer MUST add `malformed-mime`, and the part is neither a text leaf nor a multipart, so a message whose own `Content-Type` is malformed has an opaque body.
- Transfer encodings (`base64`, `quoted-printable`) MUST be decoded. A `base64` body is decoded as RFC 2045 §6.8 describes: characters outside the base64 alphabet and `=` are skipped, and decoding stops at the first `=`. Each group of four characters gives three octets, and a final group of three or two gives two or one (unused bits ignored); a final single character gives none. Unless the body, with CR, LF, space and tab removed, is complete groups of four with padding only at the end of the last group, the producer MUST add `malformed-mime`. So `aGVsbG8=` on two lines in a row decodes to `hello` once, with the warning.
- Charset labels MUST be resolved with the WHATWG Encoding Standard: the label, trimmed of ASCII whitespace (tab, LF, FF, CR and space, and no other character) and ASCII-lowercased, is looked up in that standard's label table and nowhere else. A producer MUST support every encoding in that table except `replacement` and `x-user-defined`. The labels of those two, and every label not in the table (for example `utf-7`, `utf_7` or `unicode_escape`), are unknown, and an unknown label is ignored. A text leaf with a known label is decoded with that encoding's WHATWG decoder and index, so, for example, ISO-2022-JP `!A` is U+FF5E, not U+301C, and EUC-KR includes the extended syllables. A text leaf with no charset, or with an ignored one, is decoded as UTF-8; if its octets are not valid UTF-8, it is decoded as `windows-1252`. Octets not valid in the encoding used become U+FFFD. The producer MUST add `charset-fallback` to `processing.warnings` whenever it ignored a label, fell back to `windows-1252` or used a replacement character.
- Every decoding of octets to text in this document (a text leaf, each encoded word and each header field value, [§4.2](#42-metadata)) follows the WHATWG Encoding Standard's decode algorithm: when the octets start with a byte order mark (EF BB BF, FE FF or FF FE), the mark is removed and the encoding it names (UTF-8, UTF-16BE or UTF-16LE) is used in place of the label or of the choice between UTF-8 and `windows-1252`. Using the encoding a byte order mark names is not a fallback.
- `format=flowed` text (RFC 3676) SHOULD be unflowed before the line rules in [§4.3.1](#431-content-preservation) apply.
- When the MIME structure of the body is malformed, a producer MUST still produce the object from the header section and what it can determine of the body, and MUST add `malformed-mime` to `processing.warnings`. A multipart with no closing delimiter ends at the end of its enclosing body. A `multipart` part with no `boundary` parameter, or an empty one, is malformed: it is not descended into, so it is an attachment. A producer MUST NOT guess silently.
- A producer MUST bound header size, MIME depth and part count, and MAY bound body size. When it stops at any body limit it MUST add `body-truncated` to `processing.warnings`. It MUST fail rather than derive `messageId`, `threadId` or `metadata.date` from a truncated header section.

#### 4.3.3 Deriving Text from HTML

When `text` is derived from HTML:

- Which element each piece of text and each element belongs to is determined as the WHATWG HTML parsing algorithm determines it, with scripting disabled, up to the first cut tag (below). The examples that follow illustrate it and are not a complete list: `textarea`, `title`, `script`, `style`, `xmp`, `iframe`, `noembed` and `noframes` content runs to that element's own end tag, `plaintext` content runs to the end of the body, an end tag never closes an element across an open `applet`, `caption`, `html`, `marquee`, `object`, `table`, `td` or `th`, `</form>` closes an open `p` inside the form, `</body>` and `</html>` close no element, and text or an element placed directly in a table outside a cell is moved to before the table. A U+0000 in other text is dropped, as the algorithm drops it, and one in the content of those raw-text elements or of `plaintext`, or in a tag name or attribute, becomes U+FFFD.
- The document mode (quirks, limited-quirks or no-quirks) is set from the DOCTYPE as that algorithm sets it, from the DOCTYPE's name and public and system identifiers, with one narrowing: only a DOCTYPE of this form is read: `<!DOCTYPE`, ASCII whitespace, a name, optionally ASCII whitespace, `PUBLIC`, ASCII whitespace and a quoted public identifier, optionally followed by ASCII whitespace and a quoted system identifier, or ASCII whitespace, `SYSTEM`, ASCII whitespace and a quoted system identifier, then optional ASCII whitespace and `>`. Keywords are ASCII case-insensitive, and an identifier is in double or single quotes and holds no U+0000. Any other DOCTYPE, and a document whose first element or text (other than whitespace) comes before any DOCTYPE, is in quirks mode. The only effect of quirks mode on tree construction is that a `<table>` start tag does not close an open `p`, which can keep more text inside a hidden `p` but never less, so this narrowing never reveals hidden text. So with `<!DOCTYPE html>` or the XHTML 1.0 Transitional DOCTYPE a `<table>` start tag closes an open `<p>`, and with the HTML 4.0 Transitional DOCTYPE or none it does not.
- The first start tag token named `frameset`, `select`, `svg`, `math`, `template` or `noscript`, as the tokenizer produces it (so not that text inside a comment, an attribute or the content of `textarea`, `title` or a raw-text element), is a **cut tag**: it ends the readable content. The leaf is parsed as if its octets ended immediately before the cut tag, so text the algorithm is still holding at that point (such as pending table text) is emitted as it would be at the end of input. That tag and everything after it in the leaf are hidden content, and the producer MUST add `hidden-content` to `processing.warnings`. These constructs change how a parser assigns content to elements, are rare in email, and clients commonly strip them, so this document does not model them.
- Content of `<head>`, `<title>`, `<style>`, `<script>` and comments MUST NOT appear in `text`, `clean`, `forAI` or `segments`.
- Hidden content MUST NOT appear there either. Hidden content is the content of an element with the `hidden` attribute or with an inline style of `display:none` or `visibility:hidden`, and content a browser never renders: the content of `datalist`, `iframe`, `noembed`, `noframes` and `rp` elements, the fallback content of `audio`, `canvas`, `object` and `video` elements, a `dialog` without the `open` attribute, and a `details` without `open` apart from its first `summary` child.
- Content hidden by an inline style of `font-size:0` or `opacity:0` SHOULD be removed.
- An inline style is the element's first `style` attribute, with character references decoded as the HTML tokenizer decodes them in an attribute value (every named reference in the WHATWG table, and numeric references with or without the closing `;`). To match it, remove CSS comments (`/*` to the next `*/`; a comment with no `*/` runs to the end of the value), then split the rest into declarations on `;`, and split each declaration at its first `:`. In the name and the value, decode CSS escapes: `\` and one to six hexadecimal digits is the code point they give (U+FFFD for zero, a surrogate or a value above U+10FFFF), and one whitespace character after the digits is part of the escape (CR LF counts as one); `\` and any other character except a line break is that character. Trim the name and the value of ASCII whitespace, remove a trailing `!important` from the value, with optional ASCII whitespace between `!` and `important` and `important` compared ASCII case-insensitively, and trim the value again. The declaration matches when the name and the value equal a listed name and value, compared ASCII case-insensitively. So `/**/display:none`, `display:none/* x */`, `visibility:/* x */hidden`, `DISPLAY : None`, `display:none ! important`, `display&colon;none` and `d\isplay:\6e one` all match, and `color:red /* display:none` and `display:none&nbsp;` do not. For `font-size`, `0` followed by any unit also matches.
- Content hidden only by a style sheet (a `<style>` rule, a class or an external sheet) is not covered by these rules and can remain in the derived text. A producer MAY detect it and treat it as hidden.
- When a producer drops hidden content that holds a character other than whitespace (White_Space) and U+FFFD, it MUST add `hidden-content` to `processing.warnings`. So a U+0000 alone never requires it. A producer that detects hidden content and keeps it SHOULD add it too.
- `<blockquote>` content MUST become lines prefixed with `> `, one `> ` for each enclosing `blockquote` up to a depth of 32, so that [§4.3.1](#431-content-preservation) applies. Deeper nesting adds no further prefix, which bounds the size of the output.
- Block elements and `<br>` become line breaks. Character references are decoded.
- A link whose visible text differs from its `http` or `https` target SHOULD be rendered as `text <url>`. Producers MUST NOT fetch link targets.

`content.html` itself is never altered by these rules.

#### 4.3.4 `forAI`

`forAI` MUST contain only text derived from `clean`. It MUST NOT contain wrapper delimiters, metadata lines, attachment-derived text or any other added material, except:

- whitespace normalised (runs of blank lines collapsed, trailing whitespace removed);
- a forwarded-message header block collapsed to one summary line beginning `[Forwarded message`;
- inline image placeholders (for example `[cid:image001.png@...]`) removed or replaced by `[image: {filename}]`, where `{filename}` is the attachment filename with the invisible-character rule below applied and with `[`, `]`, CR and LF removed;
- the truncation marker below.

Wrapping content for a particular model or prompt is a rendering step outside the stored object ([§7.2](#72-consumer-requirements)).

**Truncation.** Length limits are counted in Unicode code points, and a producer chooses its own limit; this document sets no default. Truncation MUST NOT split a code point or remove an authored line except by the cut itself. When a producer cuts `forAI`, it MUST set `processing.forAITruncated` to `true` and MUST place the line `[truncated]` at each cut point. A producer SHOULD reduce content in this order: quoted context kept under [§4.3.1](#431-content-preservation) rule 3; then forwarded content beyond its start; then the middle of the remaining authored text, keeping its beginning and end. Consumers MUST rely on `processing.forAITruncated` to detect truncation, because a sender can type `[truncated]`.

**Invisible characters.** In `clean`, `forAI` and `segments`, a producer MUST remove, in this order, each step applying to the result of the one before:

1. C0 controls (U+0000 to U+001F) except tab (U+0009) and LF (U+000A), DEL (U+007F) and C1 controls (U+0080 to U+009F).
2. Unicode Tag characters (U+E0000 to U+E007F), except in an emoji tag sequence: U+1F3F4, then 3 to 6 characters from U+E0030 to U+E0039 or U+E0061 to U+E007A, then U+E007F. Such a sequence is kept whole; every other Tag character is removed.
3. Every variation selector (U+FE00 to U+FE0F, U+E0100 to U+E01EF) that directly follows another variation selector, so that at most one follows a base character. Any optional removal below is done before this step.

It SHOULD remove bidirectional controls (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069) and U+200B, U+2060 and U+FEFF. It MUST NOT remove U+200C or U+200D, which some scripts and emoji need, and MUST NOT remove or change any other character under this rule. This is the **invisible-character rule**. `text` remains a faithful decoding. The fixtures in `specs/conformance/content/` whose names start with `invisible-` test it.

#### 4.3.5 `segments`

`segments` gives `clean` as an ordered list of typed parts, so a consumer can address the sender's own words, the quoted lines they answer and forwarded material separately. Each segment is `{ "id": string, "kind": string, "text": string }`.

- **Partition.** Every line of `clean` (split on LF) belongs to exactly one segment, in order. Consecutive lines of the same kind form one segment. Blank lines join the preceding segment; leading blank lines join the first. `text` is the segment's lines joined by LF. The `text` values joined by LF MUST equal `clean`.
- **Kinds.** `authored`; `quoted-context` (quoted lines kept under [§4.3.1](#431-content-preservation) rule 3, with their `>` prefixes, and any kept attribution line); `forwarded` (the forwarded-message marker line and every line after it); `omission-marker` (a line that stands for dropped lines). Consumers MUST treat an unknown kind as `authored`.
- **Ids.** `id` is `s` followed by the segment's 0-based index in decimal (`s0`, `s1`).
- When `clean` is empty, `segments` is `[]`. When `processing.cleanFallback` is `true`, `segments` is absent or `null`.

An **evidence reference** to a segment is `{messageId}#{id}`. Because a `messageId` can contain `#`, a consumer splits on the last `#`. A reference is valid only for objects with the same `processing.producer` and `processing.specVersion`.

### 4.4 `thread`

| Field | Type | Description |
|---|---|---|
| `position` | integer \| null | Position of this message within its thread, `0` being earliest ([§6.3](#63-ordering)). |
| `inReplyTo` | string \| null | The first Message-ID extracted from `In-Reply-To` ([§5.2](#52-extracting-message-ids)). |
| `references` | string[] | Every Message-ID extracted from `References`, in order, valid or not. |
| `threadIdSource` | string \| null | Which rule produced `threadId`: `references`, `in-reply-to`, `message-id` or `fallback` ([§5.3](#53-algorithm)). |

`position` cannot be computed from one message. A producer normalising a message in isolation MUST set it to `null`, and MUST populate it only from the complete, sorted set of messages sharing a `threadId`.

### 4.5 `attachments`

Each element describes one attachment ([§4.3.2](#432-body-selection)). Attachment bytes are not part of `NormalizedEmail`.

| Field | Type | Description |
|---|---|---|
| `id` | string \| null | Stable identifier. RECOMMENDED: `{messageId}:{index}`, where `index` is the 0-based position among attachments in depth-first MIME order. A producer that does not populate it uses `null`, never a random value. |
| `filename` | string | The decoded filename (RFC 2231 and RFC 2047 decoded) from `Content-Disposition` or the `Content-Type` `name` parameter. The empty string when the part has none; a producer MUST NOT invent one. |
| `contentType` | string | The MIME type, lowercased, without parameters. |
| `size` | integer | Size in octets after transfer decoding. |
| `cid` | string \| null | The `Content-ID` header, angle brackets stripped. `null` when absent. |

### 4.6 `processing`

| Field | Type | Description |
|---|---|---|
| `processedAt` | string | When this object was produced, ISO 8601 UTC. It is not a receipt time ([§6.2](#62-receivedat)). |
| `specVersion` | string | The AECS-1 MAJOR.MINOR version followed (for example `"1.2"`). REQUIRED when `processing` is present. |
| `producer` | object | RECOMMENDED. `{ "name": string, "version": string }` of the implementation that produced the object. |
| `textSource` | string \| null | `"text/plain"` or `"text/html"` ([§4.3.2](#432-body-selection)). |
| `cleanFallback` | boolean | `true` when `clean` holds `text` under [§4.3.1](#431-content-preservation) rule 6. |
| `forAITruncated` | boolean | `true` when `forAI` was cut ([§4.3.4](#434-forai)). |
| `warnings` | string[] | Conditions met while producing the object. |

Registered warnings:

| Warning | Meaning |
|---|---|
| `message-id-synthesized` | `messageId` is synthetic ([§4.1.1](#411-synthetic-messageid)). |
| `date-unparseable` | A `Date` header was present but unparseable ([§6.1](#61-date-header-parsing)). |
| `duplicate-header` | A single-instance header occurred more than once ([§4.2](#42-metadata)). |
| `charset-fallback` | A charset label was ignored, or a charset fallback or replacement character was used ([§4.2](#42-metadata), [§4.3.2](#432-body-selection)). |
| `malformed-mime` | A header line or the MIME structure was malformed ([§4.2](#42-metadata), [§4.3.2](#432-body-selection)). |
| `body-truncated` | The producer stopped reading the body at a limit: size, MIME depth or part count ([§4.3.2](#432-body-selection)). |
| `opaque-body` | No text body could be selected, for example undecrypted content. |
| `hidden-content` | HTML contained content hidden from a human reader, or content after a cut tag, dropped from the derived text ([§4.3.3](#433-deriving-text-from-html)). |
| `alternative-mismatch` | `text/plain` and `text/html` alternatives differ materially in visible text ([§7.1](#71-producer-requirements)). |

Other warnings MUST use the `x_` prefix ([§9](#9-extensibility)). Consumers MUST ignore warnings they do not recognise.

### 4.7 `signals`

`signals` holds facts that a decision model, rules engine or small model would otherwise have to work out. Every value MUST be computable from the object alone, without a model, network call or mailbox state. A producer that cannot determine a value omits it; it MUST NOT guess. Model outputs (classifications, scores, summaries) are not signals; they belong in a separate annotation record ([Appendix B](#appendix-b-companion-documents-and-implementations-informative)).

| Field | Type | Derivation |
|---|---|---|
| `isReply` | boolean \| null | `thread.inReplyTo` is non-null or `thread.references` is non-empty. |
| `isForward` | boolean \| null | `content.segments` contains a `forwarded` segment, or `clean` contains a forwarded-message marker. |
| `hasListUnsubscribe` | boolean \| null | A `List-Unsubscribe` header (RFC 2369) is present. |

Signals derived from headers are as sender-controlled as the headers.

### 4.8 `security`

`security` records security facts about the source message that the producer, or a trusted boundary it relies on, has established. It is OPTIONAL, and AECS-1 does not define how verification is done. The block is algorithm-agile: new algorithms, including post-quantum and hybrid ones, appear as new identifier values with no change to this document.

| Field | Type | Description |
|---|---|---|
| `verifiedAt` | string \| null | When the facts were established, ISO 8601 UTC. Required when results are present. |
| `verifier` | string \| null | The authserv-id (RFC 8601) of the boundary that established them. Required when results are present. |
| `sourceDigest` | object \| null | `{ "alg", "value" }`: a digest over exactly the octets `rawFull` holds or would hold. `alg` is a name from the IANA Named Information Hash Algorithm registry (for example `"sha-256"`); `value` is lowercase hex. |
| `authResults` | array | `{ "method", "result", "algorithm"?, "properties"? }` per result. `method` and `result` use RFC 8601 names; `properties` holds RFC 8601 property values such as `header.d` or `smtp.mailfrom`. |
| `signatures` | array | Message-level signatures: `{ "format": "smime" \| "openpgp", "result", "algorithm"?, "signer"?, "keyFingerprint"? }`. `result` is an RFC 8601 result name or `"unverified"`. |
| `encryption` | object \| null | `{ "wasEncrypted": boolean, "format"?, "decrypted"?, "algorithm"? }`. |

When `authResults` or `signatures` holds an entry, `verifier` and `verifiedAt` MUST be present and non-null.

**Trust rule.** A producer MUST NOT populate `security` from `Authentication-Results`, `ARC-Authentication-Results` or any other header or content present in the message as received, unless the field was added by an authentication boundary the producer trusts (an authserv-id within its own administrative domain, including a mailbox provider it relies on). A field counts as added by that boundary only when it bears the boundary's authserv-id, sits above a `Received` field that boundary added, and the boundary removes inbound fields bearing its authserv-id; results the boundary supplies outside the message (for example through its API) count too. Results the producer verified itself MAY be recorded. Untrusted claims are omitted, never recorded with a lower trust marking.

**Algorithm identifiers.** Every algorithm is an object `{ "registry": string, "id": string }`. Registries defined here: `"dkim"` (the DKIM `a=` value, for example `"ed25519-sha256"`), `"openpgp-pk"` (an IANA OpenPGP Public Key Algorithms value, as a decimal string) and `"oid"` (a dotted-decimal ASN.1 object identifier, for S/MIME and X.509). Other registries MUST use the `x_` prefix. A producer or consumer MUST NOT reject, drop or rewrite an identifier it does not recognise; a consumer MUST treat its assurance as unknown, neither passed nor failed. A composite or hybrid algorithm is recorded under its single composite identifier when the source protocol defines one; independent signatures are separate entries.

Further rules:

- A `pass` in `authResults` or `signatures` authenticates only the signing domain or signer. It does not authenticate `metadata.from`, and it says nothing about whether the content is true.
- Only an aligned DMARC `pass` authenticates the domain of `metadata.from`, and only when the message has a single `From` field holding exactly one mailbox. Otherwise `metadata.from` is not aligned, whatever the results say.
- `security` holds fingerprints, never keys, certificates or raw signatures.
- Every value is a statement made at `verifiedAt`. Results can change after key rotation or algorithm withdrawal.
- Nothing in `security` is copied into any `content` level.

---

## 5. Threading

In this section, whitespace means characters with the Unicode White_Space property.

### 5.1 Validity of a Message-ID

A **valid Message-ID** is a value that, after trimming surrounding whitespace and stripping one optional pair of enclosing angle brackets, is non-empty, contains no whitespace and no control character (Unicode general category Cc), and contains exactly one `@` with at least one character on each side. Implementations MAY apply the full RFC 5322 `msg-id` grammar, but the result of [§5.3](#53-algorithm) MUST NOT depend on the stricter check. A value that is absent, empty or fails this test is not valid.

Message-IDs are compared octet for octet, case-sensitively, after the enclosing angle brackets and surrounding whitespace are removed.

### 5.2 Extracting Message-IDs

To extract Message-IDs from `References`: unfold the value (remove each CRLF or bare LF that comes before a space or tab), remove comments, then take every substring that is `<`, one or more characters other than `<`, `>` and whitespace, then `>`, without its brackets. If there is none, split the value on whitespace and commas and take each non-empty piece that contains neither `<` nor `>`. An unclosed comment runs to the end of the value.

`thread.inReplyTo` is the first Message-ID extracted from `In-Reply-To` by the same procedure. For the `In-Reply-To` rule in [§5.3](#53-algorithm), the header's whole value is tested for validity as in AECS-1.1; extraction of several IDs from `In-Reply-To` is planned for 2.0 ([§8.2](#82-planned-for-20)).

### 5.3 Algorithm

All implementations MUST calculate `threadId` by the first rule that applies:

1. `References` is present: the first extracted entry ([§5.2](#52-extracting-message-ids)) that is a valid Message-ID. Invalid entries are skipped. `threadIdSource` is `references`.
2. Otherwise, `In-Reply-To` is present and valid: its value. `threadIdSource` is `in-reply-to`.
3. Otherwise, the message's own `Message-ID` is present and valid: its value. `threadIdSource` is `message-id`.
4. Otherwise: `SHA-256(from_email + ":" + subject_lowercased_trimmed + ":" + date_utc_iso8601)`, lowercase hex, encoded per [§5.5](#55-encoding-for-the-fallback-hash-rule-4). `threadIdSource` is `fallback`.

Exactly one enclosing pair of angle brackets, and surrounding whitespace, MUST be removed from every Message-ID before comparison or storage. When `References` is present but holds no valid entry, the next rule applies.

### 5.4 What the Guarantee Covers

`threadId` MUST be a pure function of the message's own headers. Two conformant implementations given the same message MUST produce the same `threadId`, whatever order messages arrive in.

This document does not guarantee that every message of one conversation receives the same `threadId`. Known divergences:

1. Reply chains that carry `In-Reply-To` without `References`: each reply takes its parent's ID.
2. `References` lists shortened by the sending client, so the first entry changes mid-conversation.
3. Replies to a message without a valid `Message-ID`: the parent has a fallback hash, its replies do not.
4. Forwards, which join or leave the thread depending on whether the forwarding client copied `References`.
5. `In-Reply-To` headers with several IDs, which fail the validity test in this version.
6. Doubled angle brackets: `Message-ID: <<a@example.com>>` gives the `messageId` `<a@example.com>` ([§5.1](#51-validity-of-a-message-id)), while a reply's `References: <<a@example.com>>` gives `a@example.com` ([§5.2](#52-extracting-message-ids)), so the two never match.

A fallback (rule 4) `threadId` groups only copies of the same message, because the date is an input. Implementations SHOULD log a warning when rule 4 is used.

Applications MAY merge `threadId`s into larger conversations at their own layer. They MUST NOT rewrite `threadId` when they do.

### 5.5 Encoding for the Fallback Hash (Rule 4)

- `from_email` is the addr-spec of `metadata.from`, lowercased with the same case mapping as the subject. A missing address contributes the empty string. AECS-1.1 made the lowercasing a SHOULD, so a rule 4 `threadId` from a producer below 1.2 (`processing.specVersion` below `1.2`, or absent) might be the hash of the address as written. A `threadId` with no `@` is always a rule 4 hash. A stored `threadId` is never rewritten ([§5.4](#54-what-the-guarantee-covers)); an application that re-normalises such a message links the old and new values at its own layer.
- `subject_lowercased_trimmed` is the decoded Unicode subject, lowercased with the locale-independent Unicode default case mapping (the full lowercase mapping, including the context rule for final sigma), with leading and trailing whitespace trimmed. A missing subject contributes the empty string.
- `date_utc_iso8601` is `metadata.date` ([§6](#6-timestamps)). When `metadata.date` is `null` it contributes the empty string; the separating `:` remains.
- Each of the three inputs MUST be Unicode NFC-normalised before concatenation, and the concatenated string MUST be UTF-8 encoded before hashing.

### 5.6 Design Rationale: Static vs. Dynamic Threading

Clients that implement the Jamie Zawinski ("JWZ") algorithm, IMAP `THREAD=REFERENCES` and JMAP build threads as mailbox state, re-parenting messages as earlier context arrives. AECS-1 deliberately does not: `threadId` is computable from one message, needs no external state and never changes after it is assigned. The cost is the list in [§5.4](#54-what-the-guarantee-covers).

---

## 6. Timestamps

- All instants in `NormalizedEmail` MUST be UTC.
- `metadata.date`, `metadata.receivedAt`, `processing.processedAt` and `security.verifiedAt` MUST have the form `YYYY-MM-DDTHH:MM:SSZ`, with the `Z` suffix and no fractional seconds.
- `metadata.timestamp` MUST be the integer Unix epoch second of `metadata.date`. It can be negative.
- If `Date` is absent or unparseable, `metadata.date` and `metadata.timestamp` MUST be `null`. A producer MUST NOT substitute a receipt time, processing time or any other guess. When the header was present but unparseable, it MUST add `date-unparseable` to `processing.warnings`.

### 6.1 `Date` Header Parsing

Producers MUST parse `Date` as RFC 5322 §3.3 `date-time`, including the obsolete forms of §4.3, with these rules, so that every implementation produces the same result:

- Comments and folding whitespace are ignored. After unfolding ([§4.2](#42-metadata)), folding whitespace is space (U+0020) and tab (U+0009) only. The value is not otherwise trimmed before it is parsed, so any other character outside the grammar, U+00A0 included, makes it unparseable.
- Digits are ASCII. Hour, minute and second have two digits. A year has two, three or four digits; a longer year is unparseable. A numeric zone has hours 00 to 23 and minutes 00 to 59; any other numeric zone is unparseable.
- The day-of-week, if present, is ignored and MUST NOT cause a failure, even when it is wrong.
- Two-digit years 00 to 49 are 2000 to 2049, and 50 to 99 are 1950 to 1999. Three-digit years have 1900 added.
- Seconds can be omitted (they are 0). A seconds value of 60 is treated as 59.
- Zones: a numeric offset is applied. `-0000`, `UT`, `GMT` and `Z` are +0000. `EST` is -0500, `EDT` -0400, `CST` -0600, `CDT` -0500, `MST` -0700, `MDT` -0600, `PST` -0800, `PDT` -0700. Any other alphabetic zone, including single military letters, is +0000.
- A value with no zone, an invalid calendar date, a time out of range, or a UTC instant before `0001-01-01T00:00:00Z` or after `9999-12-31T23:59:59Z` is unparseable. The bounds apply to the UTC instant, after the zone is applied.
- A value of the form `YYYY-MM-DDTHH:MM:SS`, an optional fraction (`.` and one or more digits), then `Z` or `±HH:MM`, MUST be accepted. A fraction is discarded toward negative infinity. The rules above on digits, seconds of 60, zones and bounds apply to it.
- A value that matches neither the RFC 5322 grammar nor that form is unparseable.

### 6.2 `receivedAt`

`metadata.receivedAt` is when the system of record received the message, as supplied by the transport: for example IMAP `INTERNALDATE`, JMAP `receivedAt`, or the receipt time of an inbound webhook. It MUST NOT be derived from the `Date` header and MUST NOT change when a stored message is normalised again. A producer that does not know it leaves it absent or `null`.

### 6.3 Ordering

`thread.position` orders a thread by `metadata.timestamp` ascending, with `null` timestamps last. Ties MUST be broken by comparing `messageId` by Unicode code point. `Date` is set by the sender and can be wrong or false; a consumer that needs arrival order uses `metadata.receivedAt`.

---

## 7. Security Considerations

Everything in a `NormalizedEmail` comes from the sender unless [§4.8](#48-security) says otherwise: the subject, display names, filenames, Message-IDs, every header-derived field and every content level. Cleanup reduces noise; it does not make content safe, and no content level is a defence against prompt injection on its own.

### 7.1 Producer Requirements

A producer:

1. MUST apply the invisible-character rule in [§4.3.4](#434-forai) and the hidden-HTML rule in [§4.3.3](#433-deriving-text-from-html), so that a model does not read content a human reader cannot see.
2. SHOULD add `alternative-mismatch` to `processing.warnings` when the visible text of `text/plain` and `text/html` alternatives differs materially, because a sender can show people one part and a model the other.
3. MUST NOT store wrapper delimiters, instructions or metadata lines in `forAI` ([§4.3.4](#434-forai)).
4. MUST keep forwarded content identifiable: the forwarded-message marker line stays in `clean`, and `segments`, when populated, marks it `forwarded`.
5. MUST NOT populate `security` from claims in the received message ([§4.8](#48-security)).
6. MUST NOT fetch URLs found in a message while producing the object.
7. SHOULD populate `metadata.bcc` only when the mailbox owner sent the message.

### 7.2 Consumer Requirements

A consumer:

1. MUST treat every string field as untrusted input: never placed in queries, file paths, object keys, shell commands, HTML, Markdown, log lines or outgoing header fields without encoding for that context, and never followed as instructions. It MUST apply the invisible-character rule ([§4.3.4](#434-forai)) to `metadata.subject`, display names, attachment filenames and `content.text` before showing them to a person or a model, and MUST NOT use a filename as a file path.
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
12. SHOULD treat `hidden-content` in `processing.warnings` as a sign that text a person would see may be missing from `content.text`, `clean` and `forAI`: a cut tag ([§4.3.3](#433-deriving-text-from-html)) withholds everything after it, so a sender can place one early to hide the rest of the message from a consumer that reads only those fields. Such a consumer SHOULD tell the person, or the model, that part of the message was withheld.

Redaction of personal information is out of scope. A producer or consumer that redacts MUST mark it and MUST NOT redact `clean` or `forAI` silently.

---

## 8. Versioning

AECS-1 follows semantic versioning (`MAJOR.MINOR.PATCH`):

- A PATCH release MUST NOT change any normative requirement.
- A MINOR release MAY add optional fields and MAY tighten requirements on any other field. For `messageId`, `threadId`, `metadata.date` and `metadata.timestamp` it MAY only narrow: where the previous version allowed more than one result for an input (an undefined case, a SHOULD or a MAY), it MAY require one of them. It MUST NOT change any of the four for an input where the previous version required exactly one result. Every narrowing MUST be listed in [§8.1](#81-release-history).
- Any other change requires a new MAJOR version.

The cut tags of [§4.3.3](#433-deriving-text-from-html) are reserved for refinement: a later MINOR version MAY model one of those constructs in place of cutting at it. That changes `content.text`, `clean`, `forAI`, `segments` and the presence of `hidden-content` in `processing.warnings` only for an HTML leaf that contains a cut tag, and in this version such a leaf always carries `hidden-content`.

`processing.specVersion` records MAJOR.MINOR (for example `"1.2"`).

**Referenced snapshots.** This version follows the WHATWG HTML Standard as of commit [`f63f8faa86838bae5fc2cc168a12023c89733354`](https://github.com/whatwg/html/tree/f63f8faa86838bae5fc2cc168a12023c89733354) (2026-12-14) and the WHATWG Encoding Standard, its label table and its index files, as of commit [`45c90d7e46727d282aaf7794fbae60973831749b`](https://github.com/whatwg/encoding/tree/45c90d7e46727d282aaf7794fbae60973831749b) (2026-12-10). A later version of this document can move to a newer snapshot, and lists any result that changes as a narrowing or as a MAJOR change under the rules above.

**Status.** *Draft* means the text can still change. *Stable* means the version is published and changes only under the rules above. Changes are proposed as issues or pull requests in the AECS repository; a normative change updates this document, the schema and the conformance fixtures together. Implementation changes never change this document.

Current version: **1.2.0-draft**

### 8.1 Release History

| Version | Date | Notes |
|---|---|---|
| 1.2.0-draft | 2026-12-15 | Honest threading guarantee with known divergences; `References` extraction defined; `rawFullEncoding` for octet fidelity; body selection, charset and HTML-to-text rules; `forAI` wire definition with `processing.forAITruncated`; invisible-character and hidden-HTML rules; new optional fields `metadata.sender`, `replyTo`, `receivedAt`, `autoSubmitted`, `listId`, `content.segments`, `thread.threadIdSource`, `signals`, `security`, `processing.producer`, `textSource`, `warnings`; RFC 5322 `Date` grammar; ordering tiebreak; security considerations rewritten as producer and consumer requirements; conformance profiles; `content.raw` deprecated; storage guidance moved out of the specification. Robustness limits, header line endings and charsets, invisible-character and hidden-HTML rules, and authentication-result rules hardened: cut tags (`frameset`, `select`, `svg`, `math`, `template`, `noscript`) end the readable HTML content, the document mode comes from the DOCTYPE, U+0000 in HTML follows the parser, `Content-Type` has a grammar, malformed `base64` has one decoding, every charset uses its WHATWG decoder and index, the WHATWG HTML and Encoding snapshots are pinned ([§8](#8-versioning)), and `date-unparseable` is required. Narrowings (inputs where 1.1 allowed more than one result): rule 4 `from_email` lowercasing (SHOULD in 1.1) and whitespace set; `References` extraction from a raw header; duplicate headers; header line endings and non-UTF-8 header octets; header lines that are neither a field nor a continuation, and a first line that starts with whitespace; encoded word validity (including a non-empty charset), per-word decoding and unknown charset labels; which charset labels are known (the WHATWG label table, with `replacement` and `x-user-defined` unknown); a byte order mark at the start of a header field value or of an encoded word's octets (removed, and selecting UTF-8 or UTF-16); a CR that is the last octet of the message (part of the last line ending); encoded words and delimiters in addresses and Message-IDs; which `From` entry is the first mailbox (entry splitting, group syntax, a second `:`, an unclosed `<`, White_Space inside `<...>`, and entries such as `MAILER-DAEMON`, `Mailer <>` or `a@` skipped as not mailboxes); a `From` field with no mailbox; Message-IDs containing whitespace or control characters (1.1 allowed the full RFC 5322 grammar as a MAY); the whitespace trimmed from a Message-ID (Unicode White_Space); `Date` values with no zone, an obsolete or unknown zone, a numeric zone with hours 24 to 99 or minutes 60 to 99 (unparseable), a wrong day-of-week (ignored), a two- or three-digit year, a year of more than four digits (unparseable), seconds of 60, or outside years 1 to 9999; a `Date` value surrounded by whitespace other than space and tab, such as U+00A0 (unparseable); ISO 8601 `Date` values (MAY in 1.1); the synthetic `messageId` form (RECOMMENDED in 1.1). No result that 1.1 required changes: the 1.1 fixtures are unchanged. |
| 1.1.1 | 2026-10-05 | Informative storage appendix. No normative change. |
| 1.1.0 | 2026-10-05 | Content preservation rules; `processing.cleanFallback`. |
| 1.0.0 | 2026-07-03 | First stable release. |
| 1.0.0-draft | 2026-06-29 | Initial public draft. |

### 8.2 Planned for 2.0

These changes would alter defined identifiers or remove fields, so they wait for a major version:

- Synthetic IDs in a reserved domain (`aecs.invalid`), and header IDs in that domain treated as not valid.
- Extracting several IDs from `In-Reply-To` for threading.
- Relaxing [§5.1](#51-validity-of-a-message-id) validity (IDs without `@`), with a warning instead.
- Replacing the rule 4 hash with the synthetic `messageId`.
- Removing `content.raw`.
- `metadata.from` as an array.

---

## 9. Extensibility

A producer MAY add fields to `NormalizedEmail` or any nested object. Custom field names MUST start with `x_`, and SHOULD use `x_<vendor>_<name>` (for example `x_acme_score`). The prefix `x_aecs_` is reserved for AECS companion documents. Custom fields MUST NOT change the meaning of fields defined here.

Consumers MUST ignore fields they do not recognise, including fields added by later AECS-1 versions. Validation against the published schema is a producer check; the schema accepts unknown properties so that a consumer validating against it stays forward-compatible.

---

## 10. Conformance

An implementation claims one or more of these profiles. A threading-only library can claim Core producer alone. Each point has a stable identifier for test suites and implementation notes. Fixtures are in `specs/conformance/`.

### 10.1 Core Producer

- **AECS1-P1** Every object has non-null `messageId` and `threadId`; a synthetic `messageId` follows [§4.1.1](#411-synthetic-messageid).
- **AECS1-P2** `threadId` follows [§5](#5-threading) exactly, including validity, `References` extraction and the fallback encoding, and `thread.threadIdSource` when populated names the rule used.
- **AECS1-P3** Timestamps follow [§6](#6-timestamps): UTC, `Z` suffix, second precision, the [§6.1](#61-date-header-parsing) grammar, and `null` rather than a guess.
- **AECS1-P4** `thread.position` is `null` unless computed from the complete thread, ordered per [§6.3](#63-ordering).
- **AECS1-P5** `content.rawFull`, if populated, is octet-faithful, with `rawFullEncoding` per [§4.3](#43-content).
- **AECS1-P6** Header-derived `metadata` follows [§4.2](#42-metadata); `receivedAt` is never derived from `Date`.
- **AECS1-P7** Custom fields use the `x_` prefix; `processing.specVersion` is set whenever `processing` is present.
- **AECS1-P8** `security`, if populated, follows [§4.8](#48-security).

### 10.2 Content Producer

Core producer, plus:

- **AECS1-C1** The body is selected and decoded per [§4.3.2](#432-body-selection), with the warnings it requires.
- **AECS1-C2** HTML-derived text follows [§4.3.3](#433-deriving-text-from-html).
- **AECS1-C3** `clean` follows [§4.3.1](#431-content-preservation).
- **AECS1-C4** `forAI` follows [§4.3.4](#434-forai), including the truncation flag and the invisible-character rule.
- **AECS1-C5** `segments`, if populated, partition `clean` per [§4.3.5](#435-segments).
- **AECS1-C6** `signals`, if populated, follow their derivations in [§4.7](#47-signals).

A producer need not populate every level; whatever it populates follows these rules.

### 10.3 Consumer

- **AECS1-K1** Treats an omitted field and `null` identically.
- **AECS1-K2** Ignores unknown fields, warnings and segment kinds as [§4](#4-field-definitions) and [§9](#9-extensibility) require.
- **AECS1-K3** Treats unrecognised algorithm identifiers as unknown assurance.
- **AECS1-K4** Detects truncation and fallback from `processing`, not from in-band text.
- **AECS1-K5** Meets the requirements in [§7.2](#72-consumer-requirements).

### 10.4 Fixtures

| Directory | Covers |
|---|---|
| `fixtures/` | AECS1-P2, P3 (decoded header input) |
| `references/` | AECS1-P2 (`References` extraction from raw header values) |
| `dates/` | AECS1-P3 (RFC 5322 `Date` grammar) |
| `messages/` | AECS1-P1, P2, P5, P6 (raw message octets, including `metadata.from`); C1 where a fixture expects a body-decoding warning; C2 where it lists `textMustContain` or `textMustNotContain` |
| `content/` | AECS1-C3; C4 for the invisible-character rule (`invisible-*` files) |
| `schema/` | Object shape: valid and invalid instances |

`specs/schema/normalized-email.schema.json` checks the shape and nullability of an object. It does not check derivations.

---

## Appendix A: Example (Reply in a Thread)

A reply after thread reconciliation (`thread.position` is `1`; an isolated parse would give `null`).

```json
{
  "messageId": "reply789@mail.example.com",
  "threadId": "root456@mail.example.com",
  "metadata": {
    "from": { "name": "Bob", "email": "bob@example.com" },
    "sender": null,
    "replyTo": [],
    "to": [{ "name": "Alice", "email": "alice@example.com" }],
    "cc": [],
    "bcc": [],
    "subject": "Re: Project update",
    "date": "2026-06-29T14:32:00Z",
    "timestamp": 1782743520,
    "receivedAt": "2026-06-29T14:32:04Z",
    "autoSubmitted": null,
    "listId": null
  },
  "content": {
    "rawFull": "From: Bob <bob@example.com>\r\nTo: Alice <alice@example.com>\r\nSubject: Re: Project update\r\nDate: Mon, 29 Jun 2026 14:32:00 +0000\r\nMessage-ID: <reply789@mail.example.com>\r\nIn-Reply-To: <root456@mail.example.com>\r\nReferences: <root456@mail.example.com>\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\nThanks Alice, looks good to me. Let's go ahead.\r\n\r\nOn Mon, 29 Jun 2026 at 09:00, Alice <alice@example.com> wrote:\r\n> Hi Bob, just wanted to share the latest project update.\r\n> Everything is on track for the Thursday deadline.\r\n>\r\n> -- \r\n> Alice Smith | Product Lead",
    "rawFullEncoding": "utf8",
    "html": null,
    "text": "Thanks Alice, looks good to me. Let's go ahead.\n\nOn Mon, 29 Jun 2026 at 09:00, Alice <alice@example.com> wrote:\n> Hi Bob, just wanted to share the latest project update.\n> Everything is on track for the Thursday deadline.\n>\n> -- \n> Alice Smith | Product Lead",
    "clean": "Thanks Alice, looks good to me. Let's go ahead.",
    "forAI": "Thanks Alice, looks good to me. Let's go ahead.",
    "segments": [
      { "id": "s0", "kind": "authored", "text": "Thanks Alice, looks good to me. Let's go ahead." }
    ]
  },
  "thread": {
    "position": 1,
    "inReplyTo": "root456@mail.example.com",
    "references": ["root456@mail.example.com"],
    "threadIdSource": "references"
  },
  "attachments": [],
  "signals": { "isReply": true, "isForward": false, "hasListUnsubscribe": false },
  "processing": {
    "processedAt": "2026-06-29T14:32:05Z",
    "specVersion": "1.2",
    "producer": { "name": "example-producer", "version": "1.0.0" },
    "textSource": "text/plain",
    "cleanFallback": false,
    "forAITruncated": false,
    "warnings": []
  }
}
```

`text` keeps the quoted history with LF line endings. `clean` and `forAI` keep only Bob's reply, because the quoted lines follow the last authored line ([§4.3.1](#431-content-preservation) rule 2).

---

## Appendix B: Companion Documents and Implementations (Informative)

Companion documents are optional and versioned separately. Nothing in them changes AECS-1 conformance.

- **AECS-ANN-1** (draft): a sidecar format for model outputs about a message or thread (classifications, probabilities, summaries, embeddings), keyed to `messageId` and to segment evidence references ([§4.3.5](#435-segments)). Model outputs never live inside `NormalizedEmail`.
- **AECS-PROFILES-1** (draft): a registry of consumer profiles (generative, decision, retrieval) that declares how each class of model reads a `NormalizedEmail`, each with a lifecycle status, so a profile can change or be withdrawn without touching AECS-1.

Example implementations, guides and storage advice are listed in the repository and are not part of this specification. No implementation is privileged; each is checked against the conformance suite like any other.
