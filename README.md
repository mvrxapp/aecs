<img src="./assets/logo.svg" width="48" height="48" alt="AECS logo" />

# AECS

[![CI](https://github.com/mvrxapp/aecs/actions/workflows/ci.yml/badge.svg)](https://github.com/mvrxapp/aecs/actions/workflows/ci.yml)
[![npm](https://img.shields.io/npm/v/@mvrx/aecs.svg?label=%40mvrx%2Faecs)](https://www.npmjs.com/package/@mvrx/aecs)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)
[![Spec: CC0](https://img.shields.io/badge/spec-CC0--1.0-lightgrey.svg)](./specs/AECS-1-ai-email-consumption.md)

**AECS-1** (AI Email Consumption Specification) is an open standard for deterministically
normalizing raw RFC 5322/MIME email into AI-ready JSON: the shape, the threading
algorithm, the content levels, the rules for cleaning them without losing the sender's
words, and the security rules that keep untrusted content from passing as trusted. It is
published under **CC0 1.0** (public domain): implement it in any language, without asking
permission.

The specification is the only normative text. Everything else in this repository is an
example of it. `@mvrx/aecs` is an example TypeScript implementation (MIT): parsing, content
cleaning, threading and message normalisation, with no Cloudflare or storage assumptions.
No implementation is privileged; each is checked against the conformance suite.

- [AECS-1 specification](./specs/AECS-1-ai-email-consumption.md): the normative document (1.2.0 draft; 1.1.1 is the current stable release)
- [Companion drafts](./specs/README.md): AECS-ANN-1 (model outputs about a message) and AECS-PROFILES-1 (consumer profiles), outlines only
- [JSON Schema](./specs/schema/normalized-email.schema.json): machine-checkable `NormalizedEmail` shape
- [Conformance suite](./specs/conformance/): fixtures, a driver contract for any language, and an independent checker (`verify.py`)
- [TypeScript SDK and Cloudflare guide](./guides/typescript-sdk-and-cloudflare.md): non-normative guide to this example implementation and running it on Cloudflare
- [Storage and indexing guide](./guides/storage.md): non-normative advice on storing `NormalizedEmail`
- [Docs site](https://mvrxapp.github.io/aecs/): browsable version of the above
- [Storage guides](https://mvrxapp.github.io/aecs/storage/): tables, keys and indexes for Cloudflare D1/R2, SQLite, PostgreSQL, MySQL, MongoDB and DynamoDB ([`examples/storage/`](./examples/storage/))
- [Changelog](./CHANGELOG.md): what changed in each release

## Install

```bash
npm install @mvrx/aecs
```

## Usage

```typescript
import { parse } from "@mvrx/aecs";

const email = await parse(rawRfc5322Message);

console.log(email.messageId);       // normalized Message-ID
console.log(email.threadId);        // deterministic thread identifier
console.log(email.content.clean);   // quote-stripped, signature-stripped body
console.log(email.content.forAI);   // bounded, AI-ready text derived from clean
console.log(email.forAI());         // the same, wrapped if you set a wrapper
```

`parse()` accepts a raw message as a `string`, `ArrayBuffer`, `Uint8Array`, or a
`ReadableStream<Uint8Array>`.

### Content levels and cleanup

| Field | What it holds |
|---|---|
| `content.raw` / `content.text` | The full body, quoted history included |
| `content.clean` | Quoted history and signatures removed. The sender's own lines are always kept, including answers written below or between quotes |
| `content.forAI` | `clean`, normalised and bounded for an LLM |

Cleanup follows [AECS-1 §4.3.1](./specs/AECS-1-ai-email-consumption.md#431-content-preservation).
If it would leave nothing, `clean` falls back to `text` and `processing.cleanFallback`
is `true`. `forAI` is still a lossy view: if your app acts on the body, keep
`content.text` as a fallback.

### Typed decisions (Jev, Cloudflare Clef)

Ask decision models typed questions about an email and get typed answers with
probabilities back, not free text. See the [TypeScript SDK guide §6.3](./guides/typescript-sdk-and-cloudflare.md#63-decision-models-typed-answers).

```typescript
import { clefProvider, decideEmail, jevProvider } from "@mvrx/aecs/decisions";

const { answers } = await decideEmail(email, clefProvider(env.AI), {
  route: { type: "choice", instructions: "Which team?", criteria: { billing: null, support: null } },
  urgent: { type: "noul", instructions: "Is this urgent?" },
});
answers.route.choice;   // "billing" | "support"
answers.urgent.noul;    // 0..1
```

## License

MIT. See [`LICENSE`](./LICENSE).
