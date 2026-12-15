# AECS-1 example implementation in Python

An example implementation of [AECS-1 1.2 (draft)](../../specs/AECS-1-ai-email-consumption.md)
in Python. It is an example, not the specification: AECS-1 is the only normative text, and
where this package disagrees with it, the specification is right. It is checked against the
[conformance suite](../../specs/conformance/) like every other implementation.

It claims the **Core producer** and **Content producer** profiles (§10.1, §10.2), and its
driver answers every op in [DRIVER.md](../../specs/conformance/DRIVER.md). It uses the
Python standard library only, with the `email` package for MIME (its `compat32` parser,
which does not re-parse a header on every access). CI runs its tests on Python 3.12; it is
written for Python 3.11 and later. It is not packaged for PyPI.

HTML does not use `html.parser`, whose raw text and comment handling changed between those
versions. `aecs/htmltext.py` builds the element tree itself with the subset of the WHATWG
tree construction algorithm that decides which element holds each piece of text (the same
subset as `specs/conformance/verify.py`), in time linear in the input. The first start tag
named `frameset`, `select`, `svg`, `math`, `template` or `noscript` ends the readable content
(§4.3.3): it and everything after it are hidden content, with `hidden-content`, so those
constructs never reach `text` or `forAI`. The document mode comes from the DOCTYPE.

Charset labels are looked up in the WHATWG Encoding Standard's label table only, never
through `codecs.lookup`, and every encoding is decoded with its WHATWG decoder and index.
The index data is the package's own compact copy, `aecs/whatwg_indexes.json`, generated
from the WHATWG Encoding repository at the snapshot AECS-1 names by
`tools/generate_indexes.py`, which records the source, commit and dates in it. Python's
codecs decode only valid UTF-8 and UTF-16. The `Content-Type` grammar and `base64` bodies
are read as §4.3.2 defines them (`aecs/mediatype.py`), not as the email package reads them.

## Use

```python
import sys
sys.path.insert(0, "examples/python")

from aecs import normalize

with open("message.eml", "rb") as handle:
    email = normalize(handle.read())

email["messageId"]          # the Message-ID, or a synthetic generated-...@aecs.local
email["threadId"]           # deterministic, from the message's own headers
email["content"]["clean"]   # quoted history and signatures removed, authored lines kept
email["content"]["forAI"]   # bounded rendering of clean (8,000 code points by default)
email["processing"]["warnings"]
```

`normalize(raw, *, received_at=None, for_ai_limit=8000, max_body_bytes=None)` takes the
message octets and returns a `NormalizedEmail` as a `dict`. What it cannot determine is left
`null`, and every fallback is listed in `processing.warnings`. If the email package itself
fails, the object is built from a plain header scan and carries `malformed-mime` and
`x_aecspy_internal-error`. `max_body_bytes` counts body octets after the header section,
which is always read whole.

It raises `HeaderLimitError` in one case: the message's own header section is past its limits
(see Known limits). §4.3.2 requires failing rather than deriving `messageId`, `threadId` or
`metadata.date` from a truncated header section, so there is no object; the driver answers
`{"error": ...}` as [DRIVER.md](../../specs/conformance/DRIVER.md) asks.

The pieces are usable on their own: `thread_id`, `extract_ids`, `valid_message_id`,
`parse_date`, `clean_text`, `derive_for_ai`, `remove_invisible` and `html_to_text`.

| Module | Covers |
|---|---|
| `aecs/threads.py` | Message-ID validity, `References` extraction, `threadId` and its source, the fallback hash, synthetic IDs |
| `aecs/dates.py` | The `Date` grammar and UTC instants |
| `aecs/headers.py` | Header fields read from the octets, header section limits, per-field charset, unfolding, comments and encoded words |
| `aecs/addresses.py` | Address fields: entries, mailboxes, groups and display names |
| `aecs/mimescan.py` | MIME part count, depth and part header limits, checked before the email package parses |
| `aecs/content.py` | `clean`, `segments`, `forAI`, truncation and invisible characters |
| `aecs/htmltext.py` | Text from HTML, with hidden content dropped |
| `aecs/charsets.py` | Charset labels and decoders, as the WHATWG Encoding Standard defines them |
| `aecs/mediatype.py` | The `Content-Type` grammar and `base64` bodies |
| `aecs/normalize.py` | Body selection, attachments, headers and the whole object |
| `driver.py` | The conformance driver |

## Run the checks

From the repository root:

```bash
python3 -m unittest discover -s examples/python/tests -v
node conformance/run.mjs -- python3 examples/python/driver.py
```

The unit tests include the conformance runner (skipped when `node` is missing) and a seeded
fuzz test. Replay or lengthen a fuzz run with `AECS_FUZZ_SEED=<n> AECS_FUZZ_ROUNDS=<n>`. When
the `jsonschema` package is installed (CI pins 4.26.0), every object the tests produce, and
every `normalize` result the runner sees, is also checked against
[`specs/schema/normalized-email.schema.json`](../../specs/schema/normalized-email.schema.json).

## Known limits

- Limits (§4.3.2), all checked in linear time before the email package parses anything:
  - The message's own header section: 256 KiB and 2,000 fields. Past either, `normalize`
    raises `HeaderLimitError` and no object is produced.
  - MIME structure: 32 levels of nesting (multiparts and attached messages), 512 entities
    below the message, and 16 KiB and 64 fields for each part header section. Content past a
    limit is dropped from that part on, the open multiparts are closed, and the object
    carries `body-truncated` (not `malformed-mime`). An attached message's own header section
    has the message limits.
- `security` holds only `sourceDigest`, a SHA-256 this producer computes over the octets of
  `rawFull`. Nothing is read from `Authentication-Results`, and no signature is verified.
- The whole message is read into memory; there is no streaming interface.
- The size of a `message/rfc822` or `multipart/encrypted` attachment is the length of its body
  as the email package serialises it, which can differ slightly from the octets received.
- `thread.position` is always `null`: the package normalises one message at a time and has
  no thread reconciliation step.

## Choices this example makes

These are places where AECS-1 leaves a choice to the producer. They are this package's
choices, not requirements.

- Quoted context above an authored line is bounded to 5 lines, with an omission marker.
- A signature is removed only when it is trailing, follows an authored line and holds no
  quoted lines: up to 10 lines after `-- `, 4 after a bare `--`, none after a mobile line
  such as `Sent from my iPhone`, 15 after a confidentiality notice, and 2 after a closing
  salutation in the last 4 lines.
- When `forAI` is over its limit, quoted context goes first, then forwarded content after its
  first lines, then the middle of what remains (three quarters of the budget kept at the start).
- Text made only of characters that must be removed (Unicode Tag characters) gives an empty
  `clean` with `processing.cleanFallback` set: the invisible-character rule wins.
- In every address field, entries that are not mailboxes under §4.2 (no `@` with a character
  on each side, or whitespace or a control character in the addr-spec) are skipped, not only
  in `From`. Entries are read as `specs/conformance/verify.py` reads them: outside quoted
  strings, comments and angle brackets a comma or `;` ends an entry and each `:` drops the
  text before it, so both members of `Team: a@example.com, b@example.com;` are mailboxes. A
  display name is given only for an entry with a closed `<...>`; an unclosed `<` is ordinary
  text.
- HTML ignores the self-closing flag on elements other than void ones, as browsers do:
  content after `<script/>`, `<style/>`, `<title/>` or `<head/>` is dropped, and `<p style="display:none"/>` opens a hidden paragraph that holds what
  follows until the paragraph ends. `<!-->` and `<!--->` are empty comments.
- Blockquotes nested deeper than 32 levels get no further `> ` prefix, so the text stays
  proportional to the HTML.
- HTML with more than 512 elements open at once is rendered up to that point, with
  `body-truncated`; `html` and `body` attributes after it still apply. If rendering fails,
  the text is empty and `hidden-content` is added, so nothing unchecked reaches `text`.
- A part whose `Content-Type` does not match the §4.3.2 grammar is listed as an attachment
  with `contentType` `application/octet-stream`.

## Licence

MIT, like the rest of the repository's code. The specification is CC0.
