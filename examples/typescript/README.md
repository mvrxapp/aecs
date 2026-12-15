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
`ForwardableEmailMessage`. MIME parsing uses [postal-mime](https://github.com/postalsys/postal-mime);
there are no infrastructure dependencies.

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
| `src/parse.ts` | `parse()`, `rawFull` octets and encoding, headers, warnings, attachments |
| `src/threading.ts` | Message-ID validity and extraction, `threadId` and its source, the fallback hash, the `Date` grammar |
| `src/content.ts` | HTML to text, `clean`, signatures, invisible characters, `forAI` and truncation |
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

## Known limits

- **Fields it does not produce.** `metadata.sender`, `replyTo`, `receivedAt`,
  `autoSubmitted` and `listId`; `content.segments`; `processing.producer` and `textSource`;
  the `signals` and `security` blocks. All are optional in AECS-1.
- **Warnings.** It emits `message-id-synthesized`, `date-unparseable` and
  `duplicate-header`. It does not yet emit `charset-fallback`, `malformed-mime`,
  `body-truncated`, `opaque-body`, `hidden-content` or `alternative-mismatch`.
- **Body selection** follows postal-mime's choice of text and HTML parts, not a reader of
  its own written against AECS-1 §4.3.2.
- **`content.raw`** is still populated, although AECS-1 1.2 deprecates it.
- **Processing errors** from an `onAttachment` handler are kept in
  `processing.x_attachmentErrors`, a custom field.
- **Roadmap.** Storage helpers (`d1Store`, `getThread`), transports, text-generation
  providers, compose, analysis tools, attachment processors, the rules engine and the
  real-time relay are described in the guide but not implemented.

## Choices this example makes

- Quoted context above an authored line is bounded to 3 lines, with an omission marker.
- A signature is removed only as a short trailing block: up to 10 non-empty lines after
  `--`, 2 after a mobile line such as `Sent from my iPhone`, 14 after a confidentiality
  notice, and a closing salutation (such as `Thanks,`) in the last 4 lines followed by at
  most 2 short lines.
- A `forAI` cut keeps the start and the end with a `[truncated]` line between them.
- An attachment with no filename has `filename: ""`.

## Licence

MIT, like the rest of the repository's code. The specification is CC0.
