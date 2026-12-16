---
title: "4. Field Definitions"
---


**Absent and null.** A producer MUST represent an unpopulated optional field by omitting it or, where its type includes null, by `null`. A consumer MUST treat omission and `null` identically for every optional property, including objects. Where this document defines a property as an array, a producer that populates it MUST use an array (empty when there is nothing to list), never `null`.

### 4.1 Top-Level

| Field | Type | Required | Description |
|---|---|---|---|
| `messageId` | string | **Yes** | The `Message-ID` header, normalised per [§5.1](/aecs-1/specs/aecs-1/07-threading/#51-validity-of-a-message-id). When the header is absent or not valid, a synthetic ID per [§4.1.1](/aecs-1/specs/aecs-1/06-field-definitions/#411-synthetic-messageid). |
| `threadId` | string | **Yes** | Conversation identifier, derived per [§5](/aecs-1/specs/aecs-1/07-threading/). |
| `metadata` | object \| null | No | Parsed header fields ([§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata)). |
| `content` | object \| null | No | The body at several processing levels ([§4.3](/aecs-1/specs/aecs-1/06-field-definitions/#43-content)). |
| `thread` | object \| null | No | Threading headers and position ([§4.4](/aecs-1/specs/aecs-1/06-field-definitions/#44-thread)). |
| `attachments` | array | No | One entry per attachment ([§4.5](/aecs-1/specs/aecs-1/06-field-definitions/#45-attachments)). |
| `processing` | object \| null | No | How this object was produced ([§4.6](/aecs-1/specs/aecs-1/06-field-definitions/#46-processing)). |
| `signals` | object \| null | No | Deterministic facts for decision logic ([§4.7](/aecs-1/specs/aecs-1/06-field-definitions/#47-signals)). |
| `security` | object \| null | No | Verified security facts ([§4.8](/aecs-1/specs/aecs-1/06-field-definitions/#48-security)). |

**Identity scope.** `messageId` and `threadId` are chosen or influenced by the sender. They are not globally unique, and a `threadId` is meaningful only within one mailbox. The same `messageId` can legitimately arrive in several mailboxes, and two different messages can carry the same `messageId`. A consumer MUST NOT use either value alone as a global key, and SHOULD treat a second arrival of a `messageId` with different content as a conflict to keep, not a duplicate to drop.

#### 4.1.1 Synthetic `messageId`

When the `Message-ID` header is absent or not valid, a producer MUST still produce a non-null `messageId`. It MUST be deterministic: the same source message MUST always yield the same ID, and the producer MUST add `message-id-synthesized` to `processing.warnings`.

When the original message octets are available, the form MUST be:

```
generated-{prefix}@aecs.local
```

where `{prefix}` is the first 32 characters of the lowercase hex SHA-256 digest of the original message octets (the octets represented by `content.rawFull`, [§4.3](/aecs-1/specs/aecs-1/06-field-definitions/#43-content)). The digest is computed over octets, never over a decoded string. Producers without the original octets MUST document their deterministic scheme. A synthetic ID MUST NOT be used when a valid `Message-ID` header is present.

A sender can write a `Message-ID` header that looks synthetic. Consumers MUST NOT infer that an ID was synthesised from its form; `processing.warnings` is the only signal.

### 4.2 `metadata`

| Field | Type | Description |
|---|---|---|
| `from` | Address \| null | The first mailbox in the `From` header. |
| `sender` | Address \| null | The `Sender` header. |
| `replyTo` | Address[] | The `Reply-To` header. Empty when absent. |
| `to` | Address[] | The `To` header. |
| `cc` | Address[] | The `Cc` header. |
| `bcc` | Address[] | The `Bcc` header, which received messages usually lack. See [§7](/aecs-1/specs/aecs-1/09-security-considerations/). |
| `subject` | string \| null | The first `Subject` field's value, trimmed of White_Space, with encoded words then decoded. The decoded text is not trimmed again. |
| `date` | string \| null | The `Date` header as ISO 8601 UTC ([§6](/aecs-1/specs/aecs-1/08-timestamps/)). |
| `timestamp` | integer \| null | `date` as Unix epoch seconds ([§6](/aecs-1/specs/aecs-1/08-timestamps/)). |
| `receivedAt` | string \| null | When the system of record received the message ([§6.2](/aecs-1/specs/aecs-1/08-timestamps/#62-receivedat)). |
| `autoSubmitted` | string \| null | The `Auto-Submitted` header value (RFC 3834) before any `;`, trimmed and lowercased. |
| `listId` | string \| null | The identifier inside the angle brackets of the `List-Id` header (RFC 2919). |

**Address object:** `{ "name": string | null, "email": string }`. `email` is the addr-spec with angle brackets and display name removed. `name` is the decoded display name, or `null` when there is none.

Header rules:

- These rules apply to the message header section and to the header section of every MIME part. A header line ends at CRLF, at a bare LF or at the end of the message or part, and a CR that is the last octet of the message or part belongs to that last line ending. Any other bare CR is part of the value. A header section ends at the first empty line, or at the end of the message or part.
- A line that starts with a space or tab continues the previous field: the line, without its line ending, is appended to the value (unfolding). Any other line that contains a `:` starts a field; its name is the text before the first `:` with spaces and tabs trimmed, compared ASCII case-insensitively. Before the first field there is no previous field, so a first line that starts with a space or tab is read the same way: a field if it contains a `:`. A line that is neither (no `:` and not a continuation) is skipped: it ends neither the header section nor the field before it, so a continuation line after it still continues that field, and the producer MUST add `malformed-mime` to `processing.warnings`.
- Encoded words (RFC 2047) and raw UTF-8 header values (RFC 6532) MUST be decoded to Unicode. A header field's value (the octets after its first `:`, unfolded) is decoded as a text leaf with no charset is ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)): as UTF-8, or as `windows-1252` when the octets are not valid UTF-8, under the same byte order mark rule. When it falls back to `windows-1252` or produces a replacement character, the producer MUST add `charset-fallback` to `processing.warnings`.
- An encoded word is `=?charset?encoding?payload?=`, where `charset` is non-empty, `charset` and `payload` contain no `?`, no whitespace and no character U+001C to U+001F, and `encoding` is `B` or `Q` in either case. It is recognised wherever it occurs in an unstructured value or a display name, including inside a quoted string and next to other text. A `B` payload is valid only when it is complete groups of four characters of the base64 alphabet (RFC 4648 §4), with padding (`=` or `==`) only at the end of the last group; an empty payload is valid, and unused bits in the last group are ignored. A `Q` payload is valid only when it is ASCII and every `=` is followed by two hexadecimal digits (`0` to `9`, `A` to `F`, `a` to `f`); `_` stands for a space and every other character for itself. Any other encoded word is syntactically invalid and stays literal, so `=?utf-8?Q?=ZZ?=` and `=?utf-8?B?SGVsbG8?=` (unpadded) are kept as written.
- Each encoded word is decoded to Unicode on its own: adjacent encoded words are never joined before decoding, so a multi-octet character split across two words gives replacement characters (`=?utf-8?Q?caf=C3?= =?utf-8?Q?=A9?=` decodes to `caf` and two U+FFFD). Whitespace between two adjacent encoded words that are both valid is removed; any other text is kept. An RFC 2231 language suffix (`*` and what follows) is removed from the charset label, which is then resolved and the octets decoded as for a text leaf ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)), including the byte order mark rule, with the same `charset-fallback` warning: an unknown label is ignored, so the octets are decoded as UTF-8, or as `windows-1252` when they are not valid UTF-8, and octets that are not valid under a known label become U+FFFD.
- Structure is parsed before decoding: decoded text never supplies a delimiter, and encoded words are not decoded inside an addr-spec or a Message-ID.
- When a header that RFC 5322 or MIME allows only once (`From`, `Sender`, `Reply-To`, `To`, `Cc`, `Bcc`, `Subject`, `Date`, `Message-ID`, `In-Reply-To`, `References`, `MIME-Version`, `Content-Type`, `Content-Transfer-Encoding`, `Content-Disposition`) occurs more than once in the message header or in a MIME part header, a producer MUST use the first occurrence and MUST add `duplicate-header` to `processing.warnings`.
- Address fields are read as entries. Outside quoted strings, comments and angle brackets, a comma or a `;` ends the current entry, and every `:` discards the text before it in the current entry. Inside `<...>` only `>` is recognised, and it ends the brackets. An unclosed quoted string, comment or `<` runs to the end of the field. An entry's addr-spec is the text inside its first `<...>`; when the entry has no closed `<...>`, including when its `<` is never closed, the addr-spec is the whole entry with comments removed. Either form is trimmed of Unicode White_Space at both ends, and whitespace means White_Space, as in [§5](/aecs-1/specs/aecs-1/07-threading/). It is a mailbox only if it has no whitespace or control character and an `@` with a character on each side; other entries are skipped. The display name is the entry's text before that `<`, with comments and double quotes removed, trimmed, with encoded words decoded, and trimmed again; it is `null` when empty, and an entry without a closed `<...>` has none. So `A < a@example.com >` is the mailbox `a@example.com` named `A`, and `A <a@example.com, b@example.com` is one entry that holds no mailbox.
- Group syntax (`Team: a@example.com, b@example.com;`) is flattened into its member addresses by the rule above: the `:` discards the group name and the `;` ends the last member. A second `:` discards again, so `Outer: Inner: a@example.com;` holds `a@example.com`. An empty group contributes nothing. For example, `Team:;, b@example.org` holds one mailbox, `b@example.org`.
- `metadata.from` is the first mailbox in the first `From` field. A consumer that needs all authors reads `rawFull`. When `From` holds no mailbox (for example `MAILER-DAEMON`, `Mailer <>` or `a@`), `metadata.from` is `null`.
- `autoSubmitted`, `listId`, `replyTo` and `sender` are sender-asserted, like every header. They are useful for routing and loop prevention ([§7.2](/aecs-1/specs/aecs-1/09-security-considerations/#72-consumer-requirements)) and carry no trust.

### 4.3 `content`

The same body at several levels. A producer SHOULD populate every level it can. Levels it cannot produce are absent or `null`.

| Field | Description |
|---|---|
| `rawFull` | The complete original message: headers, MIME structure and encodings, exactly as received. |
| `rawFullEncoding` | How `rawFull` carries the octets: `"utf8"` or `"base64"`. Absent or `null` means `"utf8"`. |
| `raw` | **Deprecated; to be removed in 2.0.** The selected body part after transfer and charset decoding, before line-ending normalisation or HTML conversion. Quoted history is retained. |
| `html` | The HTML body ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)), decoded to Unicode, with LF line endings (each CRLF and each bare CR becomes LF), and otherwise unaltered. `null` when the message has no HTML body. |
| `text` | The plain-text body ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)), decoded, with LF line endings. Quoted history and signatures are retained. |
| `clean` | `text` with quoted history and signatures removed under [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation). |
| `forAI` | A bounded rendering of `clean` for model input ([§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai)). |
| `segments` | `clean` as an ordered list of typed segments ([§4.3.5](/aecs-1/specs/aecs-1/06-field-definitions/#435-segments)). |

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
6. If `text` is non-empty and cleanup would leave `clean` empty, `clean` MUST instead be `text` with the invisible-character rule ([§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai)) applied, and `processing.cleanFallback` MUST be `true`.

The markers above are English-language patterns. Clients in other languages use other wording; when an implementation is unsure whether a line is history, it MUST keep the line. The fixtures in `specs/conformance/content/` are the normative minimum for these rules.

#### 4.3.2 Body Selection

A producer that parses MIME MUST select the body as follows. A **text leaf** is a `text/plain` or `text/html` part whose `Content-Disposition` is not `attachment` and which has no filename.

1. Walk the MIME tree depth-first, in order.
2. In `multipart/alternative`, select the first alternative, in order, that contains a non-empty `text/plain` text leaf, searching nested multiparts. If there is none, select the first alternative that contains a `text/html` text leaf. Unselected `text/plain` and `text/html` alternatives are neither body nor attachments. Any other unselected alternative (for example `text/calendar`) is an attachment.
3. In `multipart/signed`, process only the first part. The signature part is not an attachment; a producer that verifies it records the result in `security.signatures` ([§4.8](/aecs-1/specs/aecs-1/06-field-definitions/#48-security)).
4. In any other multipart, process the parts in order. Every text leaf is part of the body, in order, separated by one blank line.
5. Every other leaf is an attachment ([§4.5](/aecs-1/specs/aecs-1/06-field-definitions/#45-attachments)), including `message/rfc822` (not descended into), `text/calendar`, `application/ms-tnef`, and encrypted content the producer does not decrypt (`multipart/encrypted`, `application/pkcs7-mime`).
6. A message with no MIME structure is a single `text/plain` leaf.

`content.text` is built from the selected text leaves. A selected `text/html` leaf contributes its text rendering ([§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html)). `processing.textSource` is `"text/html"` when any selected leaf is HTML, otherwise `"text/plain"`. `content.html` is, in this order of precedence: the first selected `text/html` leaf in document order, if any leaf of that type was selected; otherwise, where a `multipart/alternative` had its `text/plain` part selected, the first `text/html` text leaf among the unselected alternatives in document order; otherwise `null`. A selected `text/html` leaf that comes later in the message takes precedence over an unselected alternative that comes earlier.

When no text leaf is selected (for example an encrypted body the producer does not decrypt), `text`, `clean`, `forAI` and `segments` are absent or `null`, and the producer MUST add `opaque-body` to `processing.warnings`. A producer that decrypts MUST record that in `security.encryption`.

Decoding:

- A `Content-Type` value is read after comments outside quoted strings are removed (an unclosed comment runs to the end; a backslash inside a comment or quoted string escapes the next character). What remains MUST match `type "/" subtype *(";" [name "=" value])`, with optional spaces and tabs before and after every element, where `type`, `subtype` and `name` are tokens (RFC 2045: characters `!` to `~` other than `()<>@,;:\"/[]?=`) and `value` is a token or a closed quoted string. Type, subtype and names are compared ASCII case-insensitively; when a name occurs twice, the first counts; `charset*` (RFC 2231) is a different name from `charset` and is ignored. An empty value, or any other value, is malformed: the producer MUST add `malformed-mime`, and the part is neither a text leaf nor a multipart, so a message whose own `Content-Type` is malformed has an opaque body.
- Transfer encodings (`base64`, `quoted-printable`) MUST be decoded. A `base64` body is decoded as RFC 2045 §6.8 describes: characters outside the base64 alphabet and `=` are skipped, and decoding stops at the first `=`. Each group of four characters gives three octets, and a final group of three or two gives two or one (unused bits ignored); a final single character gives none. Unless the body, with CR, LF, space and tab removed, is complete groups of four with padding only at the end of the last group, the producer MUST add `malformed-mime`. So `aGVsbG8=` on two lines in a row decodes to `hello` once, with the warning.
- Charset labels MUST be resolved with the WHATWG Encoding Standard: the label, trimmed of ASCII whitespace (tab, LF, FF, CR and space, and no other character) and ASCII-lowercased, is looked up in that standard's label table and nowhere else. A producer MUST support every encoding in that table except `replacement` and `x-user-defined`. The labels of those two, and every label not in the table (for example `utf-7`, `utf_7` or `unicode_escape`), are unknown, and an unknown label is ignored. A text leaf with a known label is decoded with that encoding's WHATWG decoder and index, so, for example, ISO-2022-JP `!A` is U+FF5E, not U+301C, and EUC-KR includes the extended syllables. A text leaf with no charset, or with an ignored one, is decoded as UTF-8; if its octets are not valid UTF-8, it is decoded as `windows-1252`. Octets not valid in the encoding used become U+FFFD. The producer MUST add `charset-fallback` to `processing.warnings` whenever it ignored a label, fell back to `windows-1252` or used a replacement character.
- Every decoding of octets to text in this document (a text leaf, each encoded word and each header field value, [§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata)) follows the WHATWG Encoding Standard's decode algorithm: when the octets start with a byte order mark (EF BB BF, FE FF or FF FE), the mark is removed and the encoding it names (UTF-8, UTF-16BE or UTF-16LE) is used in place of the label or of the choice between UTF-8 and `windows-1252`. Using the encoding a byte order mark names is not a fallback.
- `format=flowed` text (RFC 3676) SHOULD be unflowed before the line rules in [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) apply.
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
- `<blockquote>` content MUST become lines prefixed with `> `, one `> ` for each enclosing `blockquote` up to a depth of 32, so that [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) applies. Deeper nesting adds no further prefix, which bounds the size of the output.
- Block elements and `<br>` become line breaks. Character references are decoded.
- A link whose visible text differs from its `http` or `https` target SHOULD be rendered as `text <url>`. Producers MUST NOT fetch link targets.

`content.html` itself is never altered by these rules.

#### 4.3.4 `forAI`

`forAI` MUST contain only text derived from `clean`. It MUST NOT contain wrapper delimiters, metadata lines, attachment-derived text or any other added material, except:

- whitespace normalised (runs of blank lines collapsed, trailing whitespace removed);
- a forwarded-message header block collapsed to one summary line beginning `[Forwarded message`;
- inline image placeholders (for example `[cid:image001.png@...]`) removed or replaced by `[image: {filename}]`, where `{filename}` is the attachment filename with the invisible-character rule below applied and with `[`, `]`, CR and LF removed;
- the truncation marker below.

Wrapping content for a particular model or prompt is a rendering step outside the stored object ([§7.2](/aecs-1/specs/aecs-1/09-security-considerations/#72-consumer-requirements)).

**Truncation.** Length limits are counted in Unicode code points, and a producer chooses its own limit; this document sets no default. Truncation MUST NOT split a code point or remove an authored line except by the cut itself. When a producer cuts `forAI`, it MUST set `processing.forAITruncated` to `true` and MUST place the line `[truncated]` at each cut point. A producer SHOULD reduce content in this order: quoted context kept under [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) rule 3; then forwarded content beyond its start; then the middle of the remaining authored text, keeping its beginning and end. Consumers MUST rely on `processing.forAITruncated` to detect truncation, because a sender can type `[truncated]`.

**Invisible characters.** In `clean`, `forAI` and `segments`, a producer MUST remove, in this order, each step applying to the result of the one before:

1. C0 controls (U+0000 to U+001F) except tab (U+0009) and LF (U+000A), DEL (U+007F) and C1 controls (U+0080 to U+009F).
2. Unicode Tag characters (U+E0000 to U+E007F), except in an emoji tag sequence: U+1F3F4, then 3 to 6 characters from U+E0030 to U+E0039 or U+E0061 to U+E007A, then U+E007F. Such a sequence is kept whole; every other Tag character is removed.
3. Every variation selector (U+FE00 to U+FE0F, U+E0100 to U+E01EF) that directly follows another variation selector, so that at most one follows a base character. Any optional removal below is done before this step.

It SHOULD remove bidirectional controls (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069) and U+200B, U+2060 and U+FEFF. It MUST NOT remove U+200C or U+200D, which some scripts and emoji need, and MUST NOT remove or change any other character under this rule. This is the **invisible-character rule**. `text` remains a faithful decoding. The fixtures in `specs/conformance/content/` whose names start with `invisible-` test it.

#### 4.3.5 `segments`

`segments` gives `clean` as an ordered list of typed parts, so a consumer can address the sender's own words, the quoted lines they answer and forwarded material separately. Each segment is `{ "id": string, "kind": string, "text": string }`.

- **Partition.** Every line of `clean` (split on LF) belongs to exactly one segment, in order. Consecutive lines of the same kind form one segment. Blank lines join the preceding segment; leading blank lines join the first. `text` is the segment's lines joined by LF. The `text` values joined by LF MUST equal `clean`.
- **Kinds.** `authored`; `quoted-context` (quoted lines kept under [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) rule 3, with their `>` prefixes, and any kept attribution line); `forwarded` (the forwarded-message marker line and every line after it); `omission-marker` (a line that stands for dropped lines). Consumers MUST treat an unknown kind as `authored`.
- **Ids.** `id` is `s` followed by the segment's 0-based index in decimal (`s0`, `s1`).
- When `clean` is empty, `segments` is `[]`. When `processing.cleanFallback` is `true`, `segments` is absent or `null`.

An **evidence reference** to a segment is `{messageId}#{id}`. Because a `messageId` can contain `#`, a consumer splits on the last `#`. A reference is valid only for objects with the same `processing.producer` and `processing.specVersion`.

### 4.4 `thread`

| Field | Type | Description |
|---|---|---|
| `position` | integer \| null | Position of this message within its thread, `0` being earliest ([§6.3](/aecs-1/specs/aecs-1/08-timestamps/#63-ordering)). |
| `inReplyTo` | string \| null | The first Message-ID extracted from `In-Reply-To` ([§5.2](/aecs-1/specs/aecs-1/07-threading/#52-extracting-message-ids)). |
| `references` | string[] | Every Message-ID extracted from `References`, in order, valid or not. |
| `threadIdSource` | string \| null | Which rule produced `threadId`: `references`, `in-reply-to`, `message-id` or `fallback` ([§5.3](/aecs-1/specs/aecs-1/07-threading/#53-algorithm)). |

`position` cannot be computed from one message. A producer normalising a message in isolation MUST set it to `null`, and MUST populate it only from the complete, sorted set of messages sharing a `threadId`.

### 4.5 `attachments`

Each element describes one attachment ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)). Attachment bytes are not part of `NormalizedEmail`.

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
| `processedAt` | string | When this object was produced, ISO 8601 UTC. It is not a receipt time ([§6.2](/aecs-1/specs/aecs-1/08-timestamps/#62-receivedat)). |
| `specVersion` | string | The AECS-1 MAJOR.MINOR version followed (for example `"1.2"`). REQUIRED when `processing` is present. |
| `producer` | object | RECOMMENDED. `{ "name": string, "version": string }` of the implementation that produced the object. |
| `textSource` | string \| null | `"text/plain"` or `"text/html"` ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)). |
| `cleanFallback` | boolean | `true` when `clean` holds `text` under [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation) rule 6. |
| `forAITruncated` | boolean | `true` when `forAI` was cut ([§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai)). |
| `warnings` | string[] | Conditions met while producing the object. |

Registered warnings:

| Warning | Meaning |
|---|---|
| `message-id-synthesized` | `messageId` is synthetic ([§4.1.1](/aecs-1/specs/aecs-1/06-field-definitions/#411-synthetic-messageid)). |
| `date-unparseable` | A `Date` header was present but unparseable ([§6.1](/aecs-1/specs/aecs-1/08-timestamps/#61-date-header-parsing)). |
| `duplicate-header` | A single-instance header occurred more than once ([§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata)). |
| `charset-fallback` | A charset label was ignored, or a charset fallback or replacement character was used ([§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata), [§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)). |
| `malformed-mime` | A header line or the MIME structure was malformed ([§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata), [§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)). |
| `body-truncated` | The producer stopped reading the body at a limit: size, MIME depth or part count ([§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection)). |
| `opaque-body` | No text body could be selected, for example undecrypted content. |
| `hidden-content` | HTML contained content hidden from a human reader, or content after a cut tag, dropped from the derived text ([§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html)). |
| `alternative-mismatch` | `text/plain` and `text/html` alternatives differ materially in visible text ([§7.1](/aecs-1/specs/aecs-1/09-security-considerations/#71-producer-requirements)). |

Other warnings MUST use the `x_` prefix ([§9](/aecs-1/specs/aecs-1/11-extensibility/)). Consumers MUST ignore warnings they do not recognise.

### 4.7 `signals`

`signals` holds facts that a decision model, rules engine or small model would otherwise have to work out. Every value MUST be computable from the object alone, without a model, network call or mailbox state. A producer that cannot determine a value omits it; it MUST NOT guess. Model outputs (classifications, scores, summaries) are not signals; they belong in a separate annotation record ([Appendix B](/aecs-1/specs/aecs-1/14-appendix-b-companion-documents-and-implementations-informative/)).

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
