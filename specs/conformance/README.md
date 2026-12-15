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
| [`messages/`](./messages/) | AECS1-P1, P5 | Raw message octets, base64-encoded |
| [`content/`](./content/) | AECS1-C3 | Decoded plain-text bodies (§4.3.1 preservation) |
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
where given, and `warningsInclude` (warnings `processing.warnings` MUST contain).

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
own heuristics as long as they keep and drop the listed lines.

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

### `schema/*.json`

`instance` is a `NormalizedEmail`; `valid` says whether
[`normalized-email.schema.json`](../schema/normalized-email.schema.json) must accept it.

## Checking the fixtures themselves

[`verify.py`](./verify.py) is an independent, minimal reading of AECS-1 §4.1.1, §5 and §6
(not an implementation). It confirms every fixture's expected values agree with the
specification. It uses only the Python standard library; the `schema/` checks run when
`jsonschema` is installed and are skipped otherwise. It fails when it finds no fixtures.

```bash
python3 specs/conformance/verify.py
```

It runs in CI, so a fixture with a wrong expected value cannot merge.

## Changing fixtures

A fixture changes only with the specification text it tests. A new MINOR version adds
fixtures in new files and never changes the expected value of an existing one (AECS-1 §8).
