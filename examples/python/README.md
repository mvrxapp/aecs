# AECS-1 example implementation in Python

This is an **example** of [AECS-1 1.2 (draft)](../../specs/AECS-1-ai-email-consumption.md), not
part of the specification. Where it and the specification disagree, the specification is right.
It uses the Python standard library only (Python 3.11 or later) and the `email` package with
`policy.default` for MIME.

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
message octets and returns a `NormalizedEmail` as a `dict`. It never raises for malformed
input: what it cannot determine is left `null`, and every fallback is listed in
`processing.warnings`. If the email package itself fails, the object is built from a plain
header scan and carries `malformed-mime` and `x_aecspy_internal-error`.

The pieces are usable on their own: `thread_id`, `extract_ids`, `valid_message_id`,
`parse_date`, `clean_text`, `derive_for_ai`, `remove_invisible` and `html_to_text`.

| Module | Covers |
|---|---|
| `aecs/threads.py` | Message-ID validity, `References` extraction, `threadId` and its source, the fallback hash, synthetic IDs |
| `aecs/dates.py` | The `Date` grammar and UTC instants |
| `aecs/content.py` | `clean`, `segments`, `forAI`, truncation and invisible characters |
| `aecs/htmltext.py` | Text from HTML, with hidden content dropped |
| `aecs/charsets.py` | Charset labels resolved as the WHATWG Encoding Standard does |
| `aecs/normalize.py` | Body selection, attachments, headers and the whole object |

## Choices this example makes

- `security` holds only `sourceDigest`, a SHA-256 this producer computes over the octets of
  `rawFull`. Nothing is read from `Authentication-Results`.
- Quoted context above an authored line is bounded to 5 lines, with an omission marker.
- A signature is removed only when it is trailing, follows an authored line and holds no
  quoted lines: up to 10 lines after `-- `, 4 after a bare `--`, none after a mobile line
  such as `Sent from my iPhone`, 15 after a confidentiality notice, and 2 after a closing
  salutation in the last 4 lines.
- When `forAI` is over its limit, quoted context goes first, then forwarded content after its
  first lines, then the middle of what remains (three quarters of the budget kept at the start).
- Text made only of characters that must be removed (Unicode Tag characters) gives an empty
  `clean` with `processing.cleanFallback` set: the invisible-character rule wins.
- The size of a `message/rfc822` or `multipart/encrypted` attachment is the length of its body
  as the email package serialises it, which can differ slightly from the octets received.

## Run the checks

From the repository root:

```bash
python3 -m unittest discover -s examples/python/tests -v
node conformance/run.mjs -- python3 examples/python/driver.py
```

The unit tests include the conformance runner (skipped when `node` is missing) and a seeded
fuzz test. Replay or lengthen a fuzz run with `AECS_FUZZ_SEED=<n> AECS_FUZZ_ROUNDS=<n>`. When
the `jsonschema` package is installed, every object the tests produce is also checked against
[`specs/schema/normalized-email.schema.json`](../../specs/schema/normalized-email.schema.json).
