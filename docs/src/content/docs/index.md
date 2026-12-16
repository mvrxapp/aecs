---
title: AECS
description: AI Email Consumption Specification. An open, implementation-neutral standard (CC0) for turning raw RFC 5322/MIME email into one deterministic, AI-ready JSON object.
---

**AECS-1 turns a raw email into one predictable JSON object that a model, a database or a
person can use without guessing.**

AECS-1 (AI Email Consumption Specification) defines `NormalizedEmail`: the shape of one
parsed message, the thread it belongs to, its UTC timestamps, content levels from the
original octets to bounded AI-ready text, and the security rules that keep untrusted
content from passing as trusted. The same message gives the same `threadId` in every
conformant implementation, the sender's own words are never removed by cleaning, and every
cut or fallback is marked in `processing`.

The specification is public domain (CC0 1.0): implement it in any language without
asking. It is the only normative text. The TypeScript, Python and Rust implementations in
the repository are examples, each checked against the same language-neutral fixtures.

## Specification

- [**AECS-1**](/aecs-1/specs/aecs-1/00-overview/) (1.2.0 draft; 1.1.1 is the current stable release): the normative document
- [**AECS-ANN-1**](/aecs-1/specs/aecs-ann-1/) (draft outline): companion format for model outputs about a message
- [**AECS-PROFILES-1**](/aecs-1/specs/aecs-profiles-1/) (draft outline): companion registry of consumer profiles

## Check an implementation

- [JSON Schema](/aecs-1/reference/schema/): the machine-checkable `NormalizedEmail` shape
- [Conformance suite](/aecs-1/reference/conformance/): fixtures, a driver contract any language can implement, and a runner

```bash
git clone https://github.com/owenob1/aecs-1.git
cd aecs
node conformance/run.mjs -- <command that starts your driver>
```

## Example implementations

| Language | Directory | Check, from the repository root |
|---|---|---|
| TypeScript | [`examples/typescript/`](https://github.com/owenob1/aecs-1/tree/main/examples/typescript) | `pnpm install --frozen-lockfile && pnpm build && pnpm test` |
| Python | [`examples/python/`](https://github.com/owenob1/aecs-1/tree/main/examples/python) | `python3 -m unittest discover -s examples/python/tests -v` |
| Rust | [`examples/rust/`](https://github.com/owenob1/aecs-1/tree/main/examples/rust) | `cargo test --manifest-path examples/rust/Cargo.toml` |

## Guides (non-normative)

- [TypeScript SDK and Cloudflare](/aecs-1/guides/typescript-sdk/00-overview/): the TypeScript example and how to run it on Cloudflare
- [Storage and indexing](/aecs-1/guides/storage/): how to store `NormalizedEmail` for small payloads and indexed reads
- [Storing AECS email](/aecs-1/storage/): tables, keys and indexes for Cloudflare, SQLite, PostgreSQL, MySQL, MongoDB and DynamoDB

## For AI agents

Start with [`AGENTS.md`](https://github.com/owenob1/aecs-1/blob/main/AGENTS.md) and
[`llms.txt`](https://github.com/owenob1/aecs-1/blob/main/llms.txt) in the repository. They
list the files to read in order and the commands that verify an implementation.
