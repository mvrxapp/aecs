# Conformance Driver Contract

Any implementation, in any language, can run the AECS-1 conformance suite by providing a
small driver program. The runner feeds the driver one JSON request per line on standard
input and reads one JSON response per line from standard output. This document is part of
the conformance suite, not of AECS-1 itself.

## Requests

Every request has an `op`. A driver answers each request with exactly one line.

| `op` | Request fields | Response fields |
|---|---|---|
| `threadId` | `messageId`, `inReplyTo`, `references` (array), `from`, `subject`, `date` | `threadId`, `threadIdSource` |
| `extractIds` | `value` (a raw header value) | `ids` (array) |
| `date` | `value` (a raw `Date` value) | `metadataDate`, `metadataTimestamp` |
| `normalize` | `rawBase64` (a complete message) | `email` (a `NormalizedEmail`) |
| `clean` | `text` (a decoded plain-text body) | `clean`, `forAI` |

In a `threadId` request, `references` holds raw `References` header values: the driver
extracts the Message-IDs from each element in order (AECS-1 §5.2) and uses them all, in that
order, as the extracted `References` list. `messageId` and `inReplyTo` are raw header values,
tested whole (AECS-1 §5.1, §5.3); `from` is the address only; `subject` is the decoded subject.

Each response is one line of JSON ending in LF. A driver MUST escape U+2028 and U+2029 in
its output (as `\u2028` and `\u2029`), and a runner MUST split responses only on LF.

A driver that does not support an operation answers `{"unsupported": true}`, and the
runner reports those fixtures as not claimed rather than failed. A driver that fails on a
request answers `{"error": "message"}`.

## Profiles

- **Core producer** drivers support `threadId`, `extractIds`, `date` and `normalize`.
- **Content producer** drivers also support `clean`.

The runner checks `normalize` output against the `messages/` fixtures and against the JSON
Schema, so a producer's whole object is tested, not only its identifiers.

## Running

The repository's runner lives outside `specs/` with the example implementations. It takes
the driver command as its argument, for example:

```bash
node conformance/run.mjs -- node conformance/drivers/typescript.mjs
```
