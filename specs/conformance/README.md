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
    "references": ["raw References values, each extracted per AECS-1 §5.2, in order"],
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
object or `null`), `metadataSubject` where given (`metadata.subject`), `metadataDate` and
`metadataTimestamp` where given (`metadata.date` and `metadata.timestamp`, `null` when the
`Date` value is unparseable), `warningsInclude` (warnings `processing.warnings` MUST
contain), and `warningsExclude` where given (warnings it MUST NOT contain).
`charset-fallback` from a body part and `malformed-mime` from the MIME structure are
Content producer checks (AECS1-C1); `malformed-mime` from a skipped header line is a Core
producer check. A fixture can also list `textMustContain` (substrings
`content.text` MUST contain) and `textMustNotContain` (substrings `content.text`,
`content.clean` and `content.forAI` MUST NOT contain), a Content producer check (AECS1-C1,
and AECS1-C2 for HTML), and `contentHtml` (the exact value of `content.html`), a Content
producer check. Where a result depends on a limit the producer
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
| [`from-group-members.json`](./messages/from-group-members.json) | `Team: a@example.com, b@example.com;`: the group name is discarded, the first member wins |
| [`from-angle-whitespace.json`](./messages/from-angle-whitespace.json) | `A < a@example.com >`: White_Space inside the brackets is trimmed |
| [`from-unclosed-angle.json`](./messages/from-unclosed-angle.json) | `A <a@example.com, b@example.com`: an unclosed `<` runs to the end, no mailbox |
| [`from-second-colon.json`](./messages/from-second-colon.json) | `Outer: Inner: a@example.com;`: a second `:` discards again |
| [`message-id-double-brackets.json`](./messages/message-id-double-brackets.json) | `<<a@example.com>>`: one pair of brackets is removed, giving `<a@example.com>` |
| [`encoded-word-invalid-q-escape.json`](./messages/encoded-word-invalid-q-escape.json) | `=ZZ` is not a Q escape: the word stays literal in a display name and a subject |
| [`encoded-word-unpadded-base64.json`](./messages/encoded-word-unpadded-base64.json) | Unpadded base64 is not valid: the word stays literal |
| [`encoded-word-split-multioctet.json`](./messages/encoded-word-split-multioctet.json) | A UTF-8 sequence split across two words gives two U+FFFD, not the joined character |
| [`encoded-word-unknown-charset.json`](./messages/encoded-word-unknown-charset.json) | An unknown charset label is ignored: UTF-8, else `windows-1252`, with `charset-fallback` |
| [`header-non-field-line.json`](./messages/header-non-field-line.json) | A header line with no `:` is skipped with `malformed-mime`; the header continues |
| [`header-continuation-after-non-field.json`](./messages/header-continuation-after-non-field.json) | A continuation after a skipped line continues the field before it |
| [`header-first-line-indented.json`](./messages/header-first-line-indented.json) | A first line that starts with a space and contains `:` is a field |
| [`header-first-line-indented-no-colon.json`](./messages/header-first-line-indented-no-colon.json) | A first line that starts with a tab and has no `:` is skipped with `malformed-mime` |
| [`html-hidden-css-comments.json`](./messages/html-hidden-css-comments.json) | CSS comments are removed before matching `display:none` and `visibility:hidden`; an unterminated comment runs to the end |
| [`charset-utf7.json`](./messages/charset-utf7.json) | UTF-7 is treated as no charset |
| [`header-first-line-from-space-colon.json`](./messages/header-first-line-from-space-colon.json) | `From : a@example.com` on line 1 is a From field: no mbox exception |
| [`header-mbox-line-no-colon.json`](./messages/header-mbox-line-no-colon.json) | A colon-less mbox `From ` line is skipped with `malformed-mime` |
| [`header-final-cr.json`](./messages/header-final-cr.json) | A CR that ends the message belongs to the last line ending, so `Date` parses |
| [`part-header-non-field-line.json`](./messages/part-header-non-field-line.json) | A non-field line in a MIME part header is skipped; the part's markup is never body text |
| [`subject-decoded-spaces.json`](./messages/subject-decoded-spaces.json) | `metadata.subject` keeps whitespace that encoded words decode to |
| [`encoded-word-q-escape-not-hex.json`](./messages/encoded-word-q-escape-not-hex.json) | `=+F` and `=` with Arabic-Indic digits are not Q escapes: literal |
| [`encoded-word-bom.json`](./messages/encoded-word-bom.json) | A byte order mark in an encoded word is removed |
| [`encoded-word-iso-8859-8-i.json`](./messages/encoded-word-iso-8859-8-i.json) | Every WHATWG label is supported, `iso-8859-8-i` included |
| [`from-display-name-unknown-charset.json`](./messages/from-display-name-unknown-charset.json) | `charset-fallback` when only a display name falls back |
| [`from-display-name-split-utf8.json`](./messages/from-display-name-split-utf8.json) | `charset-fallback` from a split UTF-8 sequence in a display name |
| [`body-utf8-bom.json`](./messages/body-utf8-bom.json) | A UTF-8 byte order mark is removed from the body |
| [`body-utf16-bom.json`](./messages/body-utf16-bom.json) | A UTF-16LE byte order mark overrides the label |
| [`charset-utf7-alias.json`](./messages/charset-utf7-alias.json) | `utf_7` is not a WHATWG label: literal text, `charset-fallback` |
| [`charset-unicode-escape.json`](./messages/charset-unicode-escape.json) | `unicode_escape` is not a WHATWG label: literal text, `charset-fallback` |
| [`text-csv-not-text-leaf.json`](./messages/text-csv-not-text-leaf.json) | A top-level `text/csv` is an attachment: no `charset-fallback`, `opaque-body` |
| [`multipart-no-boundary.json`](./messages/multipart-no-boundary.json) | A multipart with no boundary: `malformed-mime` and `opaque-body` |
| [`html-hidden-named-reference.json`](./messages/html-hidden-named-reference.json) | `display&colon;none`: named references in the style are decoded |
| [`html-hidden-whitespace-references.json`](./messages/html-hidden-whitespace-references.json) | `&NewLine;`, `&Tab;` and `&excl;important` in the style |
| [`html-hidden-numeric-references.json`](./messages/html-hidden-numeric-references.json) | Numeric references without `;` in the style |
| [`html-hidden-raw-text-elements.json`](./messages/html-hidden-raw-text-elements.json) | `textarea`, `xmp` and `noframes` content runs to its own end tag |
| [`html-hidden-plaintext.json`](./messages/html-hidden-plaintext.json) | `plaintext` content runs to the end |
| [`html-hidden-table-cell.json`](./messages/html-hidden-table-cell.json) | An end tag does not close across a table cell |
| [`html-hidden-scope-boundaries.json`](./messages/html-hidden-scope-boundaries.json) | Nor across `table`, `caption`, `object` or `marquee` |
| [`html-hidden-body-end-tags.json`](./messages/html-hidden-body-end-tags.json) | `</body>` and `</html>` close nothing |
| [`html-hidden-row-section-end-tag.json`](./messages/html-hidden-row-section-end-tag.json) | A table section end tag not in scope is ignored in a hidden row |
| [`html-hidden-search-special.json`](./messages/html-hidden-search-special.json) | `search` is a special element |
| [`html-hidden-plaintext-formatting.json`](./messages/html-hidden-plaintext-formatting.json) | Text in `plaintext` reopens a hidden formatting element |
| [`html-hidden-ruby-implied-end.json`](./messages/html-hidden-ruby-implied-end.json) | A ruby `rt` start tag closes an open `p` |
| [`html-cut-pending-table-text.json`](./messages/html-cut-pending-table-text.json) | Table text pending at a cut tag is kept |
| [`content-html-selected-leaf-first.json`](./messages/content-html-selected-leaf-first.json) | A selected HTML leaf wins `content.html` over an earlier unselected alternative |
| [`content-html-line-endings.json`](./messages/content-html-line-endings.json) | `content.html` has LF line endings |
| [`content-html-unselected-alternative.json`](./messages/content-html-unselected-alternative.json) | `content.html` from the unselected HTML alternative |
| [`html-hidden-important-whitespace.json`](./messages/html-hidden-important-whitespace.json) | `display:none ! important` |
| [`html-hidden-css-escapes.json`](./messages/html-hidden-css-escapes.json) | CSS escapes are decoded before matching |
| [`html-hidden-never-rendered.json`](./messages/html-hidden-never-rendered.json) | Content a browser never renders is hidden content |
| [`html-hidden-implied-end-tags.json`](./messages/html-hidden-implied-end-tags.json) | Visible text after hidden content is kept where the parser ends the element |
| [`html-hidden-formatting-elements.json`](./messages/html-hidden-formatting-elements.json) | Hidden formatting elements are reopened and adopted as the parser does, a second form is ignored and a cell drops its formatting elements |
| [`html-hidden-cut-noscript.json`](./messages/html-hidden-cut-noscript.json) | A `noscript` start tag in the head is a cut tag: it and everything after it are hidden |
| [`html-hidden-cut-frameset.json`](./messages/html-hidden-cut-frameset.json) | A `frameset` start tag cuts; text before it stays |
| [`html-hidden-cut-select.json`](./messages/html-hidden-cut-select.json) | A `select` start tag cuts, even inside a hidden element |
| [`html-hidden-cut-svg-style.json`](./messages/html-hidden-cut-svg-style.json) | `svg` cuts, so its `style` cannot hide or reveal what follows |
| [`html-hidden-cut-svg-title.json`](./messages/html-hidden-cut-svg-title.json) | `svg` cuts; its `title` is not an HTML title |
| [`html-hidden-cut-svg-desc.json`](./messages/html-hidden-cut-svg-desc.json) | `svg` cuts inside a hidden element |
| [`html-hidden-cut-math.json`](./messages/html-hidden-cut-math.json) | `math` cuts inside a hidden element |
| [`html-hidden-cut-svg-textarea.json`](./messages/html-hidden-cut-svg-textarea.json) | `svg` cuts; a `textarea` inside it is not RCDATA |
| [`html-hidden-cut-template-br.json`](./messages/html-hidden-cut-template-br.json) | `template` cuts, whatever it holds |
| [`html-hidden-cut-template-body.json`](./messages/html-hidden-cut-template-body.json) | `template` cuts, whatever it holds |
| [`html-hidden-cut-boundary.json`](./messages/html-hidden-cut-boundary.json) | Text before `<svg>` stays; `<svg>` inside a `textarea` is text and does not cut |
| [`html-hidden-doctype-no-quirks.json`](./messages/html-hidden-doctype-no-quirks.json) | `<!DOCTYPE html>`: a table closes an open hidden `p` |
| [`html-hidden-doctype-limited-quirks.json`](./messages/html-hidden-doctype-limited-quirks.json) | XHTML 1.0 Transitional: limited-quirks, the table closes the `p` |
| [`html-hidden-doctype-quirks.json`](./messages/html-hidden-doctype-quirks.json) | HTML 4.0 Transitional: quirks, the table stays inside the hidden `p` |
| [`html-hidden-nul.json`](./messages/html-hidden-nul.json) | U+0000 in body text is dropped; a hidden NUL alone gives no `hidden-content` |
| [`html-hidden-form-end-tag.json`](./messages/html-hidden-form-end-tag.json) | `</form>` closes an open hidden `p` inside the form |
| [`date-nbsp-no-message-id.json`](./messages/date-nbsp-no-message-id.json) | U+00A0 around `Date`: unparseable, `date-unparseable`, rule 4 |
| [`charset-iso-2022-jp-index.json`](./messages/charset-iso-2022-jp-index.json) | ISO-2022-JP through the WHATWG jis0208 index (U+FF5E, U+2460) |
| [`charset-euc-jp-index.json`](./messages/charset-euc-jp-index.json) | EUC-JP through the jis0208 index (U+FF5E, U+2460) |
| [`charset-euc-kr-extension.json`](./messages/charset-euc-kr-extension.json) | EUC-KR extended syllable and U+20AC |
| [`charset-big5-hkscs.json`](./messages/charset-big5-hkscs.json) | Big5 with an HKSCS character |
| [`charset-gbk-index.json`](./messages/charset-gbk-index.json) | GBK A3A0 and A6D9 through the gb18030 decoder |
| [`charset-label-ascii-whitespace.json`](./messages/charset-label-ascii-whitespace.json) | A charset label is trimmed of ASCII whitespace |
| [`charset-label-non-ascii-space.json`](./messages/charset-label-non-ascii-space.json) | U+00A0 is not trimmed: unknown label, `charset-fallback` |
| [`content-type-unquoted-non-ascii.json`](./messages/content-type-unquoted-non-ascii.json) | U+00A0 in an unquoted value: malformed, `opaque-body` |
| [`content-type-missing-semicolon.json`](./messages/content-type-missing-semicolon.json) | A parameter without `;`: malformed, `opaque-body` |
| [`content-type-grammar.json`](./messages/content-type-grammar.json) | Spaces around `/`, comments and a quoted `;` fit the grammar |
| [`content-type-duplicate-charset.json`](./messages/content-type-duplicate-charset.json) | The first of two `charset` parameters counts |
| [`content-type-empty.json`](./messages/content-type-empty.json) | An empty `Content-Type`: malformed, `opaque-body` |
| [`content-type-unterminated-quote.json`](./messages/content-type-unterminated-quote.json) | An unclosed quoted string: malformed, `opaque-body` |
| [`content-type-rfc2231-ignored.json`](./messages/content-type-rfc2231-ignored.json) | `charset*` is ignored |
| [`base64-line-padding.json`](./messages/base64-line-padding.json) | Decoding stops at the first `=`: `malformed-mime` |
| [`base64-text-after-padding.json`](./messages/base64-text-after-padding.json) | Text after the padding is not decoded: `malformed-mime` |
| [`base64-ignored-characters.json`](./messages/base64-ignored-characters.json) | Spaces, tabs and line breaks are skipped without a warning |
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
use the same format for the invisible-character rule (AECS-1 §4.3.4): `mustContain` lists
text that remains once the required removals are applied (never holding a character the rule
only says SHOULD be removed), and `mustNotContain` lists characters or sequences that MUST
be removed.

| File | Covers |
|---|---|
| [`inline-reply.json`](./content/inline-reply.json) | Rule 1: answers between quoted questions are kept |
| [`bottom-post.json`](./content/bottom-post.json) | Rule 1: answer below attribution and quote is kept |
| [`leading-quote.json`](./content/leading-quote.json) | Rules 1 and 6: body opens with a quote; the answer is kept |
| [`top-post-gmail.json`](./content/top-post-gmail.json) | Rule 2: trailing attribution and quote are removed |
| [`wrapped-attribution.json`](./content/wrapped-attribution.json) | Rule 2: attribution wrapped onto two lines is removed |
| [`outlook-history.json`](./content/outlook-history.json) | Rule 2: unprefixed history from a `From:`/`Sent:` header block is removed |
| [`outlook-web-divider.json`](./content/outlook-web-divider.json) | Rule 2: underscore divider directly above a header block starts history |
| [`divider-above-original-message.json`](./content/divider-above-original-message.json) | Rule 2: a divider directly above an `Original Message` separator is history |
| [`newsletter-divider.json`](./content/newsletter-divider.json) | Rule 4: a divider on its own is not a quote boundary |
| [`forwarded-message.json`](./content/forwarded-message.json) | Rule 1: a header block under a forwarded-message marker is forwarded content |
| [`all-quoted.json`](./content/all-quoted.json) | Rule 6: an all-quoted body falls back to `text` |
| [`signature-lookalike.json`](./content/signature-lookalike.json) | Rule 5: a signature marker followed by long authored text is a lookalike |
| [`invisible-tag-after-emoji.json`](./content/invisible-tag-after-emoji.json) | Tag characters after an ordinary emoji, and inside a word, are removed |
| [`invisible-flag-sequence.json`](./content/invisible-flag-sequence.json) | A valid U+1F3F4 subdivision flag is kept; too short, too long or capital Tag runs are removed |
| [`invisible-variation-selectors.json`](./content/invisible-variation-selectors.json) | Repeated variation selectors collapse to the first, also across a removed control or Tag |
| [`invisible-controls.json`](./content/invisible-controls.json) | C0 controls except tab and LF, DEL and C1 controls are removed |
| [`invisible-joiners.json`](./content/invisible-joiners.json) | ZWJ and ZWNJ are kept |
| [`invisible-bidi-marks.json`](./content/invisible-bidi-marks.json) | U+061C, U+200E and U+200F are optional removals; the text around them is kept |
| [`invisible-control-in-tag-sequence.json`](./content/invisible-control-in-tag-sequence.json) | Controls are removed before tag sequences are tested |

### `schema/*.json`

`instance` is a `NormalizedEmail`; `valid` says whether
[`normalized-email.schema.json`](../schema/normalized-email.schema.json) must accept it.

## Checking the fixtures themselves

[`verify.py`](./verify.py) is an independent, minimal reading of AECS-1 §4.1.1, §4.2,
§4.3, §4.3.2 (charset labels and decoding), §4.3.3 (hidden HTML), §4.3.4, §5 and §6 (not an
implementation). It confirms every fixture's expected values agree
with the specification. For whole messages it reads the header section and a body that is
one text leaf or a `multipart/mixed` of leaves, and finds only the warnings it can determine
from those; a fixture's `warningsInclude` lists each of those that applies and nothing it
cannot find. Its HTML reading implements the parts of the WHATWG parsing algorithm that
decide hiding, and its comments name what it leaves out; a conforming HTML parser, with
the cut-tag and DOCTYPE rules of §4.3.3 applied, gives the same result on every fixture. Its
decoders follow the WHATWG Encoding Standard and read the index data in
[`encoding/whatwg-indexes.json`](./encoding/whatwg-indexes.json), generated from the
snapshot AECS-1 §8 names by
[`encoding/generate_indexes.py`](./encoding/generate_indexes.py), which documents the format. It uses only the Python standard library; the `schema/` checks run when
`jsonschema` is installed and are skipped otherwise. It fails when it finds no fixtures.

```bash
python3 specs/conformance/verify.py
```

It runs in CI, so a fixture with a wrong expected value cannot merge.

## Changing fixtures

A fixture changes only with the specification text it tests. A new MINOR version adds
fixtures in new files and never changes the expected value of an existing one (AECS-1 §8).
