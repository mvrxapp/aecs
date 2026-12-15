---
title: AECS
description: AI Email Consumption Specification — an open standard for normalizing raw RFC 5322/MIME email into AI-ready JSON.
---

**AECS** (AI Email Consumption Specification) defines `NormalizedEmail`: a deterministic
representation of a parsed email message (its shape, threading, timestamps, content levels
and the security rules that go with them) suitable for AI and LLM consumption, storage and
threading.

The specification is published under **CC0 1.0** (public domain): implement it in any
language, without asking permission. The specification is the only normative text. This repo also hosts example
implementations, starting with [`@mvrx/aecs`](https://www.npmjs.com/package/@mvrx/aecs)
(TypeScript, MIT). No implementation is privileged: each is checked against the conformance
suite.

## Specification

- [**AECS-1**](/aecs/specs/aecs-1/00-overview/) (1.2.0, Draft; 1.1.1 is the current stable release): the normative document
- [**AECS-ANN-1**](/aecs/specs/aecs-ann-1/) (draft outline): companion format for model outputs about a message
- [**AECS-PROFILES-1**](/aecs/specs/aecs-profiles-1/) (draft outline): companion registry of consumer profiles

## Guides (non-normative)

- [TypeScript SDK and Cloudflare implementation guide](/aecs/guides/typescript-sdk/00-overview/): one example implementation and how to run it on Cloudflare
- [Storage and indexing](/aecs/guides/storage/): how to store `NormalizedEmail` for small payloads and indexed reads

## Storage

- [Storing AECS email](/aecs/storage/) : tables, keys and indexes for small payloads and fast retrieval, with guides for Cloudflare, SQLite, PostgreSQL, MySQL, MongoDB and DynamoDB

## Reference

- [JSON Schema](/aecs/reference/schema/) : machine-checkable `NormalizedEmail` shape
- [Conformance suite](/aecs/reference/conformance/) : fixtures, a driver contract and an independent checker
