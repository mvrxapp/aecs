# AECS-1 Conformance Suite

Language-neutral test vectors for AECS-1. The specification says what MUST happen; these
fixtures say exactly what that means for concrete input. Each directory maps to the
conformance points in AECS-1 §10, so an implementation can state which profile it meets
(Core producer, Content producer, Consumer) and prove it.

| Directory | Conformance points | Input |
|---|---|---|
| [`fixtures/`](./fixtures/) | AECS1-P2, P3 | Decoded header values (threading and timestamps) |
| [`references/`](./references/) | AECS1-P2 | Raw `References` and `In-Reply-To` header values (§5.2 extraction) |
| [`dates/`](./dates/) | AECS1-P3 | Raw `Date` header values (§6.1 grammar) |
| [`messages/`](./messages/) | AECS1-P1, P2, P5, P6 | Raw message octets, base64-encoded |
| [`content/`](./content/) | AECS1-C3, C4 | Decoded plain-text bodies (§4.3.1 preservation, §4.3.4 invisible characters) |
| [`schema/`](./schema/) | Shape | Valid and invalid `NormalizedEmail` instances for the JSON Schema |

To run the suite against your own implementation, see [DRIVER.md](./DRIVER.md).

## Formats

### `fixtures/*.json` (threading and timestamps)

```json
{
  "description": "what this fixture exercises",
  "specSection": "AECS-1 §5.3",
  "input": {
    "messageId": "string | null",
    "inReplyTo": "string | null",
    "references": ["already split, in order"],
    "from": "string | null (email address only)",
    "subject": "string | null",
    "date": "string | null (RFC 5322 or ISO 8601)"
  },
  "expected": {
    "threadId": "string",
    "metadataDate": "string | null",
    "metadataTimestamp": "integer | null"
  }
}
```

### `references/*.json` and `dates/*.json`

Each file holds `cases`. A references case has `input` (raw `references`, `inReplyTo`,
`messageId` header values) and `expected` (`references`, `inReplyTo`, `threadId`,
`threadIdSource`). A dates case has `input` (the raw `Date` value) and the expected
`metadataDate` and `metadataTimestamp`, `null` when the value is unparseable.

### `messages/*.json`

`input.rawBase64` is the complete message, base64-encoded so the exact octets survive.
`expected` lists `messageId`, `threadId`, `threadIdSource`, `rawFullEncoding`, `rawFull`
where given, `metadataFrom` where given (the whole `metadata.from` value, an Address
object or `null`), and `warningsInclude` (warnings `processing.warnings` MUST contain).
`charset-fallback` from a body part and `malformed-mime` come from body decoding, so they
are Content producer checks (AECS1-C1). Where a result depends on a limit the producer
chooses (MIME depth, part size), a fixture asserts only what AECS-1 requires whatever the
limit: the object is returned with identifiers from the header section.

| File | Covers |
|---|---|
| [`utf8-reply.json`](./messages/utf8-reply.json) | `rawFull` as a string; `In-Reply-To` threading |
| [`latin1-no-message-id.json`](./messages/latin1-no-message-id.json) | Non-UTF-8 octets: base64 `rawFull`, synthetic ID over octets, rule 4 |
| [`empty-message.json`](./messages/empty-message.json) | Zero octets |
| [`missing-headers.json`](./messages/missing-headers.json) | No From, Subject, Date or Message-ID |
| [`duplicate-first-invalid.json`](./messages/duplicate-first-invalid.json) | Duplicate Message-ID: the first, invalid one counts |
| [`duplicate-message-id.json`](./messages/duplicate-message-id.json) | Duplicate Message-ID: the first, valid one counts |
| [`message-id-space.json`](./messages/message-id-space.json) | Whitespace inside a Message-ID makes it not valid |
| [`message-id-two-at.json`](./messages/message-id-two-at.json) | Two `@` make a Message-ID not valid |
| [`nul-bytes.json`](./messages/nul-bytes.json) | 0x00 in IDs (not valid) and body (`rawFull` base64) |
| [`lf-line-endings.json`](./messages/lf-line-endings.json) | Bare LF line endings |
| [`bare-cr-header.json`](./messages/bare-cr-header.json) | A bare CR is part of the value, never a line end |
| [`latin1-header.json`](./messages/latin1-header.json) | Non-UTF-8 header decoded as `windows-1252` |
| [`mixed-header-charsets.json`](./messages/mixed-header-charsets.json) | Each header field is decoded on its own |
| [`encoded-from-rule4.json`](./messages/encoded-from-rule4.json) | Encoded display name and subject in rule 4 |
| [`encoded-word-delimiters.json`](./messages/encoded-word-delimiters.json) | Decoded text never supplies an address or separator |
| [`encoded-crlf-subject.json`](./messages/encoded-crlf-subject.json) | Header injection through an encoded CRLF |
| [`invalid-encoded-word.json`](./messages/invalid-encoded-word.json) | An invalid encoded word stays literal |
| [`from-no-mailbox.json`](./messages/from-no-mailbox.json) | A `From` with no mailbox gives `metadata.from` null |
| [`from-multiple-mailboxes.json`](./messages/from-multiple-mailboxes.json) | `ana@example.com, Ben <ben@example.org>`: the first entry wins, not the first `<...>` |
| [`from-mailer-daemon.json`](./messages/from-mailer-daemon.json) | `MAILER-DAEMON` is not a mailbox: `metadata.from` null |
| [`from-empty-angle-brackets.json`](./messages/from-empty-angle-brackets.json) | `Mailer <>` is not a mailbox: `metadata.from` null |
| [`from-incomplete-address.json`](./messages/from-incomplete-address.json) | `a@` is not a mailbox: `metadata.from` null |
| [`from-group-then-mailbox.json`](./messages/from-group-then-mailbox.json) | `Undisclosed:;, ben@example.org`: the empty group adds nothing |
| [`charset-utf7.json`](./messages/charset-utf7.json) | UTF-7 is treated as no charset |
| [`unterminated-boundary.json`](./messages/unterminated-boundary.json) | Missing closing delimiter: object returned, `malformed-mime` |
| [`deep-multipart.json`](./messages/deep-multipart.json) | Multipart nested 1000 deep |
| [`oversized-part.json`](./messages/oversized-part.json) | One part with a 262,144-octet line |

### `content/*.json`

```json
{
  "input": { "text": "decoded plain-text body, lines separated by \n" },
  "expected": {
    "nonEmpty": true,
    "mustContain": ["substrings content.clean and content.forAI MUST keep"],
    "mustNotContain": ["substrings content.clean and content.forAI MUST drop"]
  }
}
```

The expectations are substring checks, not exact output, so implementations can use their
own heuristics as long as they keep and drop the listed lines. The `invisible-*` fixtures
use the same format for the invisible-character rule (AECS-1 §4.3.4): `mustContain` is
each line of the input with the required removals applied, and `mustNotContain` lists
characters or sequences that MUST be removed.

| File | Covers |
|---|---|
| [`inline-reply.json`](./content/inline-reply.json) | Rule 1: answers between quoted questions are kept |
| [`bottom-post.json`](./content/bottom-post.json) | Rule 1: answer below attribution and quote is kept |
| [`leading-quote.json`](./content/leading-quote.json) | Rules 1 and 6: body opens with a quote; the answer is kept |
| [`top-post-gmail.json`](./content/top-post-gmail.json) | Rule 2: trailing attribution and quote are removed |
| [`wrapped-attribution.json`](./content/wrapped-attribution.json) | Rule 2: attribution wrapped onto two lines is removed |
| [`outlook-history.json`](./content/outlook-history.json) | Rule 2: unprefixed history from a `From:`/`Sent:` header block is removed |
| [`outlook-web-divider.json`](./content/outlook-web-divider.json) | Rule 2: underscore divider directly above a header block starts history |
| [`newsletter-divider.json`](./content/newsletter-divider.json) | Rule 4: a divider on its own is not a quote boundary |
| [`forwarded-message.json`](./content/forwarded-message.json) | Rule 1: a header block under a forwarded-message marker is forwarded content |
| [`all-quoted.json`](./content/all-quoted.json) | Rule 6: an all-quoted body falls back to `text` |
| [`signature-lookalike.json`](./content/signature-lookalike.json) | Rule 5: a signature marker followed by long authored text is a lookalike |
| [`invisible-tag-after-emoji.json`](./content/invisible-tag-after-emoji.json) | Tag characters after an ordinary emoji, and inside a word, are removed |
| [`invisible-flag-sequence.json`](./content/invisible-flag-sequence.json) | A valid U+1F3F4 subdivision flag is kept; too short, too long or capital Tag runs are removed |
| [`invisible-variation-selectors.json`](./content/invisible-variation-selectors.json) | Repeated variation selectors collapse to the first, also across a removed control or Tag |
| [`invisible-controls.json`](./content/invisible-controls.json) | C0 controls except tab and LF, DEL and C1 controls are removed |
| [`invisible-joiners.json`](./content/invisible-joiners.json) | ZWJ and ZWNJ are kept |

### `schema/*.json`

`instance` is a `NormalizedEmail`; `valid` says whether
[`normalized-email.schema.json`](../schema/normalized-email.schema.json) must accept it.

## Checking the fixtures themselves

[`verify.py`](./verify.py) is an independent, minimal reading of AECS-1 §4.1.1, §4.2,
§4.3, §4.3.4, §5 and §6 (not an implementation). It confirms every fixture's expected values agree
with the specification. For whole messages it finds only the warnings it can determine from
the header section and the top-level body part; a fixture's `warningsInclude` must list
each of those that applies and nothing it cannot find. It uses only the Python standard library; the `schema/` checks run when
`jsonschema` is installed and are skipped otherwise. It fails when it finds no fixtures.

```bash
python3 specs/conformance/verify.py
```

It runs in CI, so a fixture with a wrong expected value cannot merge.

## Changing fixtures

A fixture changes only with the specification text it tests. A new MINOR version adds
fixtures in new files and never changes the expected value of an existing one (AECS-1 §8).
