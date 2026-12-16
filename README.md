<img src="./assets/logo.svg" width="48" height="48" alt="AECS logo" />

# AECS

**AECS-1 turns a raw email into one predictable JSON object that a model, a database or a
person can use without guessing.**

AECS-1 (AI Email Consumption Specification) is an open, implementation-neutral
specification. Given the octets of one RFC 5322/MIME message, it defines exactly what the
resulting `NormalizedEmail` object holds: its shape, the thread it belongs to, its UTC
timestamps, several content levels from the original octets to bounded AI-ready text, and
the security rules that stop untrusted content from passing as trusted. The specification
is public domain (CC0 1.0): implement it in any language without asking.

## Why

Raw email is hard to feed to software. One message can carry quoted reply chains, HTML,
MIME boundaries, transfer encodings, legacy headers and text a reader never sees. Every
project ends up writing its own cleaner and its own threading, and each one decides
differently. AECS-1 settles those decisions once:

- the same message gives the same `threadId` in every conformant implementation
- the sender's own words are never removed when quotes and signatures are stripped
- every cut, guess and fallback is marked in `processing`, not hidden in the text
- language-neutral fixtures say exactly what each rule means for real input

## For AI agents

Read in this order. Paths are relative to the repository root.

1. [`AGENTS.md`](./AGENTS.md): rules for working in this repository.
2. [`specs/AECS-1-ai-email-consumption.md`](./specs/AECS-1-ai-email-consumption.md): the specification, the only normative text. Start with §3 (schema overview), §4 (fields), §5 (threading), §6 (timestamps), §7 (security) and §10 (conformance points).
3. [`specs/schema/normalized-email.schema.json`](./specs/schema/normalized-email.schema.json): JSON Schema (draft 2020-12) for the object's shape.
4. [`specs/conformance/README.md`](./specs/conformance/README.md): the fixture formats, one directory per group of conformance points.
5. [`specs/conformance/DRIVER.md`](./specs/conformance/DRIVER.md): the stdin/stdout JSON contract a driver implements so the runner can test any language.
6. An example in your language: [`examples/typescript/`](./examples/typescript/), [`examples/python/`](./examples/python/) or [`examples/rust/`](./examples/rust/), each with its driver.

Check an implementation against the fixtures:

```bash
# Your own implementation: write a driver per DRIVER.md, then
node conformance/run.mjs -- <command that starts your driver>

# Check the fixtures themselves against the spec (Python standard library only)
python3 specs/conformance/verify.py
```

The runner prints one line per fixture and a summary such as
`253 passed, 0 failed, 0 not claimed` (as of this draft), and exits non-zero on any failure. With Python's
`jsonschema` package installed, it also validates every `normalize` result against the
JSON Schema. A machine-readable index of this repository is in [`llms.txt`](./llms.txt).

## At a glance

| Item | Where | Status or check |
|---|---|---|
| Specification | [`specs/AECS-1-ai-email-consumption.md`](./specs/AECS-1-ai-email-consumption.md) | 1.2.0 draft; 1.1.1 is the current stable release |
| Companion outlines | [`specs/README.md`](./specs/README.md) | AECS-ANN-1 (annotations) and AECS-PROFILES-1 (consumer profiles), draft outlines |
| JSON Schema | [`specs/schema/normalized-email.schema.json`](./specs/schema/normalized-email.schema.json) | JSON Schema draft 2020-12 |
| Fixtures | [`specs/conformance/`](./specs/conformance/) | 163 files in 6 groups; `python3 specs/conformance/verify.py` |
| Conformance runner | [`conformance/run.mjs`](./conformance/run.mjs) | Node 22; `node conformance/run.mjs -- <driver command>` |
| TypeScript example | [`examples/typescript/`](./examples/typescript/) | `pnpm install --frozen-lockfile && pnpm build && pnpm test` |
| Python example | [`examples/python/`](./examples/python/) | `python3 -m unittest discover -s examples/python/tests -v` |
| Rust example | [`examples/rust/`](./examples/rust/) | `cargo test --manifest-path examples/rust/Cargo.toml` |
| Storage examples | [`examples/storage/`](./examples/storage/) | SQL, MongoDB and DynamoDB layouts; the SQLite files run in the TypeScript tests |
| Guides | [`guides/`](./guides/) | Non-normative: storage and indexing, TypeScript SDK and Cloudflare |
| Docs site | [`docs/`](./docs/) | Starlight site, published at <https://owenob1.github.io/aecs-1/> |

All three language examples pass every fixture. Run each check from the repository root.

## Before and after

A reply, as received:

```text
From: Sam Lee <sam@example.com>
To: Alex <alex@example.com>
Subject: Re: Launch date
Date: Tue, 15 Dec 2026 09:30:00 +0800
Message-ID: <reply-2@example.com>
In-Reply-To: <launch-1@example.com>
References: <launch-1@example.com>
Content-Type: text/plain; charset=utf-8

Thursday works for me.

On Mon, 14 Dec 2026 at 16:02, Alex <alex@example.com> wrote:
> Can we ship on Thursday?
```

Part of the `NormalizedEmail` it becomes (the full object also has `rawFull`, `segments`,
`signals` and more; see §3 of the specification):

```json
{
  "messageId": "reply-2@example.com",
  "threadId": "launch-1@example.com",
  "metadata": {
    "from": { "name": "Sam Lee", "email": "sam@example.com" },
    "subject": "Re: Launch date",
    "date": "2026-12-15T01:30:00Z",
    "timestamp": 1797298200
  },
  "content": {
    "text": "Thursday works for me.\n\nOn Mon, 14 Dec 2026 at 16:02, Alex <alex@example.com> wrote:\n> Can we ship on Thursday?\n",
    "clean": "Thursday works for me.",
    "forAI": "Thursday works for me."
  },
  "thread": {
    "position": null,
    "inReplyTo": "launch-1@example.com",
    "references": ["launch-1@example.com"],
    "threadIdSource": "references"
  },
  "processing": {
    "specVersion": "1.2",
    "cleanFallback": false,
    "forAITruncated": false,
    "warnings": []
  }
}
```

`threadId` comes from the first valid `References` entry, the `Date` is converted to UTC,
and the quoted history is removed from `clean` and `forAI` because it follows the sender's
last line. `thread.position` stays `null` until the whole thread is known.

## Content levels

| Field | What it holds |
|---|---|
| `content.rawFull` | The original message octets: UTF-8 text, or base64 when `rawFullEncoding` is `"base64"` |
| `content.text` | The decoded body, quoted history included |
| `content.clean` | Quoted history and signatures removed. The sender's own lines are always kept, including answers written below or between quotes |
| `content.forAI` | Derived only from `clean`, bounded in code points. A cut sets `processing.forAITruncated` |

If cleaning would leave nothing, `clean` falls back to `text` and `processing.cleanFallback`
is `true` ([§4.3.1](./specs/AECS-1-ai-email-consumption.md#431-content-preservation)).
`forAI` is a lossy view: an application that acts on the body should keep `content.text`
as a fallback.

## Specification and examples

The specification is the only normative text. Everything under `examples/`, `guides/` and
`conformance/` is an example of it or tooling around it. No implementation is privileged,
and each one is checked against the same fixtures. Where an example and the specification
disagree, the specification is right and the example has the bug.

- **TypeScript** ([`examples/typescript/`](./examples/typescript/)): the `@mvrx/aecs`
  package, with wrappers, thread rendering and typed decision-model helpers. It is not
  published to npm; build it from this repository.
- **Python** ([`examples/python/`](./examples/python/)): standard library only, Python 3.11
  or later.
- **Rust** ([`examples/rust/`](./examples/rust/)): the `aecs-example` crate and an
  `aecs-driver` binary, Rust 1.88 or later.
- **Storage** ([`examples/storage/`](./examples/storage/)): tables, keys and indexes for
  Cloudflare D1 and R2, SQLite, PostgreSQL, MySQL, MongoDB and DynamoDB.

To add a language, see [`CONTRIBUTING.md`](./CONTRIBUTING.md).

## Documentation

- [Docs site](https://owenob1.github.io/aecs-1/): the specification, guides and storage
  pages, built from [`specs/`](./specs/) and [`guides/`](./guides/) by
  [`scripts/sync-docs-pages.mjs`](./scripts/sync-docs-pages.mjs).
- [Storage and indexing guide](./guides/storage.md): how to store `NormalizedEmail` so
  common reads touch small, indexed rows.
- [TypeScript SDK and Cloudflare guide](./guides/typescript-sdk-and-cloudflare.md): the
  TypeScript example and how to run it on Cloudflare. Sections marked roadmap are not built.
- [Changelog](./CHANGELOG.md): what changed in each release.

## Contributing

Specification changes start with a fixture, and the specification never changes to fit
code. See [`CONTRIBUTING.md`](./CONTRIBUTING.md).

## Licence

The specification documents in [`specs/`](./specs/) are CC0 1.0 (public domain), as each
document states, and so are the JSON Schema, the conformance fixtures and `DRIVER.md` beside
them. The code in this repository, including the examples, the conformance runner and
`specs/conformance/verify.py`, is MIT; see [`LICENSE`](./LICENSE). Tables generated from the
WHATWG Encoding and HTML Standards keep their own notice; see [`NOTICE`](./NOTICE).
