# @mvrx/aecs (TypeScript example)

An example implementation of [AECS-1 1.2 (draft)](../../specs/AECS-1-ai-email-consumption.md)
in TypeScript. It is an example, not the specification: AECS-1 is the only normative text,
and where this package disagrees with it, the specification is right. It is checked against
the [conformance suite](../../specs/conformance/) like every other implementation, and its
driver answers every op in [DRIVER.md](../../specs/conformance/DRIVER.md).

The package is MIT licensed and is not published to npm. Build it from this repository.

## What it does

`parse(source, options?)` turns one RFC 5322 message into a `NormalizedEmail` with a
`forAI()` render method. `source` is a string, `ArrayBuffer`, `Uint8Array`,
`ReadableStream<Uint8Array>`, or anything with a `raw` stream, such as a Cloudflare
`ForwardableEmailMessage`. MIME parsing, body selection, charset decoding and HTML rendering
are this package's own code, written against AECS-1. Its one runtime dependency,
[postal-mime](https://github.com/postalsys/postal-mime), is used only for its address-list
parser (`To`, `Cc`, `Bcc`, `Reply-To`, `Sender`). There are no infrastructure dependencies.

```typescript
import { parse } from "@mvrx/aecs";

const email = await parse(rawMessage);

email.messageId;               // the Message-ID, or a synthetic generated-...@aecs.local
email.threadId;                // deterministic, from the message's own headers
email.thread.threadIdSource;   // "references" | "in-reply-to" | "message-id" | "fallback"
email.content.clean;           // quoted history and signatures removed, authored lines kept
email.content.forAI;           // bounded rendering of clean (8,000 code points by default)
email.processing.warnings;     // e.g. ["message-id-synthesized"]
email.forAI();                 // content.forAI, wrapped if you passed a wrapper
```

| Module | Covers |
|---|---|
| `src/parse.ts` | `parse()`, `rawFull` octets and encoding, `metadata` (including `firstMailbox()` for `from`), warnings, attachments |
| `src/mime.ts` | The bounded MIME parser: header sections, duplicate headers, parameters, encoded words, transfer encodings, §4.3.2 body selection |
| `src/charsets.ts` | Charset labels resolved with the WHATWG Encoding Standard, the UTF-8 then windows-1252 fallback |
| `src/html.ts` | HTML to text (§4.3.3): hidden and non-content elements, block structure, blockquotes, links |
| `src/threading.ts` | Message-ID validity and extraction, `threadId` and its source, the fallback hash, the `Date` grammar |
| `src/content.ts` | `clean`, signatures, the invisible-character rule, `segments`, `forAI` and truncation |
| `src/thread.ts` | `EmailThread`: ordering, `thread.position` and thread rendering |
| `src/wrappers.ts` | `xml`, `markdown` and `block` wrappers, applied only when rendering |
| `src/attachments.ts` | `buildAttachmentContext()` for attachment text at render time |
| `src/decisions.ts` | Typed questions to decision models (Jev, Cloudflare Clef, any System One endpoint) |

Subpath exports: `@mvrx/aecs/attachments`, `/content`, `/decisions`, `/parse`, `/thread`,
`/threading`, `/types`, `/wrappers` and `/schema` (the JSON Schema). The
[TypeScript SDK and Cloudflare guide](../../guides/typescript-sdk-and-cloudflare.md)
describes the API in full; sections marked roadmap are not built.

## Run the checks

From the repository root, with Node 22 and pnpm 9 (the root is a pnpm workspace whose
scripts run this package):

```bash
pnpm install --frozen-lockfile
pnpm typecheck
pnpm build
pnpm test
```

`pnpm build` compiles to `dist/` and copies the JSON Schema and fixtures into this package
so it can ship them. `pnpm test` runs `test/*.test.mjs`, including the conformance runner
(it fails on any failed or unclaimed fixture) and the storage examples in
[`examples/storage/`](../storage/) against `node:sqlite`. To run the runner on its own,
after a build:

```bash
node conformance/run.mjs -- node conformance/drivers/typescript.mjs
```

With Python's `jsonschema` installed, the runner also checks every `normalize` result
against the JSON Schema.

## Limits and failures

- **Header limits fail.** A top-level header section over `MAX_HEADER_BYTES` (256 KiB,
  continuation lines included) or with more than `MAX_HEADER_FIELDS` (2,000) fields makes
  `parse()` reject with a `HeaderLimitError`, because AECS-1 §4.3.2 forbids deriving
  `messageId`, `threadId` or `metadata.date` from a truncated header section. The
  conformance driver reports it as `{"error": ...}`. No header field is ever cut short.
- **Body limits truncate.** Past `MAX_MIME_DEPTH` (32), `MAX_MIME_PARTS` (512) or a header
  limit inside a MIME part, parsing stops there, keeps what it read and adds `body-truncated`
  (with the custom `x_aecsts_limit-reached`). `malformed-mime` is kept for malformed
  structure, such as a multipart with no boundary or no closing delimiter.
- **Other bounds.** At most `MAX_ADDRESSES` (1,000) addresses per address header and
  `MAX_HTML_DEPTH` (512) nested HTML elements. A stream source longer than `maxBodyBytes`
  (10 MiB by default) rejects; string and byte sources are not size-checked.
- **Otherwise it never throws** on malformed input. It rejects only for the cases above and
  for a failing `cleaner` or `threadIdResolver` callback.
- **Warnings.** It emits every registered warning: `message-id-synthesized`,
  `date-unparseable`, `duplicate-header` (message and MIME part headers), `charset-fallback`,
  `malformed-mime`, `body-truncated`, `opaque-body`, `hidden-content` and
  `alternative-mismatch`.
- **Optional fields.** `metadata.receivedAt` is set only from `ParseOptions.receivedAt`.
  `signals` holds `isReply`, `hasListUnsubscribe` and, when there is a clean body,
  `isForward`. `security` holds only `sourceDigest`; it never verifies signatures or reads
  `Authentication-Results`. `segments` is left out when a custom `cleaner` is used or
  `clean` fell back to `text`.
- **`content.raw`** is still populated, although AECS-1 1.2 deprecates it.
- **Processing errors** from an `onAttachment` handler are kept in
  `processing.x_attachmentErrors`, a custom field.
- **Roadmap.** Storage helpers (`d1Store`, `getThread`), transports, text-generation
  providers, compose, analysis tools, attachment processors, the rules engine and the
  real-time relay are described in the guide but not implemented.

## Choices this example makes

- `metadata.from` is the first mailbox under the AECS-1 §4.2 entry rule: entries split on
  commas outside quoted strings, comments and angle brackets; the addr-spec is the text inside
  `<...>` (not trimmed), otherwise the entry without comments, trimmed. `name` is the display
  name before the `<`, or `null`; a trailing comment is not used as a name.
- The invisible-character rule judges "follows another variation selector" on the output,
  so a character it removes between two selectors does not let the second one through. It
  also removes U+061C, U+200E and U+200F, and applies the rule again on each side of a
  `forAI` cut so a split emoji tag sequence leaves no Tag character.
- HTML comments end as in browsers: `<!-->` and `<!--->` are empty comments, and an unclosed
  comment runs to the end. `<script/>` is not self-closing, so its content is dropped up to
  `</script>`.
- Quoted context above an authored line is bounded to 3 lines, with an omission marker.
- A signature is removed only as a short trailing block: up to 10 non-empty lines after
  `-- ` (4 after a bare `--`), none after a mobile line such as `Sent from my iPhone`, up to
  15 after a confidentiality notice, and a closing salutation (such as `Thanks,`) in the last
  4 non-empty lines followed by at most 2 lines of 80 characters in total, with no `?`.
- A `forAI` cut keeps the start and the end with a `[truncated]` line between them.
- An attachment with no filename has `filename: ""`.

## Licence

MIT, like the rest of the repository's code. The specification is CC0.
