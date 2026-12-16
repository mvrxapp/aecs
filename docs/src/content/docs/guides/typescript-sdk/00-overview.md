---
title: "Overview"
---

# AECS TypeScript SDK and Cloudflare Implementation Guide

**Document type:** Implementation guide (non-normative)  
**Guide version:** 0.6.0-draft  
**Date:** 2026-12-15  
**Authors:** MVRX Group  
**Describes an implementation of:** [AECS-1](/aecs-1/specs/aecs-1/00-overview/) 1.2.0-draft (the example code follows the 1.2 draft)

> **This is not a specification.** It describes one example implementation of AECS-1, written in TypeScript, and how to run it on Cloudflare (Email Routing, Workers AI, D1, R2, KV, Durable Objects, Queues). Nothing here is required to conform to AECS-1, and other languages and platforms are equally valid. If this guide disagrees with AECS-1, AECS-1 is right. Until 2026-12-15 this document was published as "AECS-SDK-1"; that name is retired. Words such as MUST and SHOULD below describe this implementation's own contract, not AECS-1 conformance.

---

> ## Implementation Status
>
> **Implemented today in `@mvrx/aecs`:** `parse()`, `NormalizedEmail`, deterministic
> threading, UTC timestamps, content levels including `forAI` (`rawFull` / `raw` /
> `html` / `text` / `clean` / `forAI`), `EmailThread`, the built-in `forAI` wrappers
> (`xml`, `markdown`, `block`), and lazy attachment metadata + `content()` loading
> (including the basic `onAttachment` callback), and typed decision-model connectors
> (Jev, Clef, and a text-LLM adapter, [§6.3](/aecs-1/guides/typescript-sdk/06-ai-provider-interface/#63-decision-models-typed-answers)).
>
> **Roadmap — specified in this document but not yet implemented:** D1 storage
> (`d1Init`/`d1Store`/query API, [§3.7](/aecs-1/guides/typescript-sdk/03-core-api/#37-storage--d1init--d1store)–[3.8](/aecs-1/guides/typescript-sdk/03-core-api/#38-query-api)), `EmailTransport` implementations and
> `sendEmail()` ([§3.5](/aecs-1/guides/typescript-sdk/03-core-api/#35-emailtransport)–[3.6](/aecs-1/guides/typescript-sdk/03-core-api/#36-sendemailmessage-transport)), text-generation AI provider connectors ([§6.1](/aecs-1/guides/typescript-sdk/06-ai-provider-interface/#61-interface)–[6.2](/aecs-1/guides/typescript-sdk/06-ai-provider-interface/#62-pre-built-connectors)), deterministic and
> AI-powered analysis tools ([§7](/aecs-1/guides/typescript-sdk/07-ai-tools-analysis/)), AI compose ([§8](/aecs-1/guides/typescript-sdk/08-ai-compose-writing-surfaces/)), attachment processors and the
> attachment-to-LLM aggregation helpers ([§9.3](/aecs-1/guides/typescript-sdk/09-attachment-handling/#93-built-in-cf-processor--store-to-r2)–[9.8](/aecs-1/guides/typescript-sdk/09-attachment-handling/#98-async-extraction-large-files-via-queue)), the rules engine ([§15](/aecs-1/guides/typescript-sdk/15-rules-engine/)), the
> real-time `UserRelay`/SSE relay ([§16](/aecs-1/guides/typescript-sdk/16-real-time-events-userrelay/)), and MCP or hosted-service surfaces. These
> MUST be implemented through the public SDK surface described here rather than
> bypassed in commercial code once built. Sections below that specify a roadmap
> module carry a `Status: Roadmap` banner.

---
