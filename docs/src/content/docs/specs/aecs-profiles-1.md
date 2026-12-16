---
title: "AECS-PROFILES-1: Consumer Profiles Registry"
---


**Version:** 0.1.0-draft  
**Status:** Draft (companion document, outline only)  
**Date:** 2026-12-15  
**Licence:** CC0 1.0 (public domain)

---

## Status of This Document

This is an outline for discussion. It is a companion to AECS-1 and does not change AECS-1 conformance. The registry entries are all `experimental`.

## 1. Purpose

Different kinds of model read email differently. A generative model wants readable text within a token budget. A decision model wants typed facts and short, addressable evidence. A retrieval system wants stable segments to embed. An on-device model wants the smallest useful input.

AECS-1 defines one object for all of them. A **consumer profile** declares how one class of consumer reads that object: which fields it uses, how it fits them into a budget, and which annotation kinds (AECS-ANN-1) it emits. Profiles live in a registry with a lifecycle, so they can change or be withdrawn as models change without any change to AECS-1.

## 2. Profile Entry

Each entry in [`profiles/registry.json`](https://github.com/owenob1/aecs-1/blob/main/specs/profiles/registry.json) has:

| Field | Meaning |
|---|---|
| `id` | Stable identifier, for example `aecs.decision`. Vendor profiles use a vendor prefix. |
| `version` | Semantic version of the profile. |
| `status` | `experimental`, `active`, `deprecated` or `withdrawn`. |
| `projection` | The `NormalizedEmail` fields the profile reads, in priority order. |
| `budget` | How input is reduced to fit, in AECS-1 terms (for example the `forAI` truncation order). |
| `emits` | Annotation kinds the profile produces, if any. |
| `notes` | One line on intent. |

**Lifecycle.** `experimental` entries may change without notice. `active` entries change only by a new version. `deprecated` entries still work and name a replacement. `withdrawn` entries MUST NOT be used for new work; the entry stays in the registry so old records remain interpretable.

## 3. Initial Entries

| Id | Reads | Purpose |
|---|---|---|
| `aecs.generative` | `content.forAI`, `metadata.subject`, `metadata.from` | Drafting and summarising with a large model |
| `aecs.decision` | `signals`, `metadata`, `content.segments`, `processing` | Typed questions answered with probabilities and segment evidence |
| `aecs.retrieval` | `content.segments`, `threadId`, `metadata.date` | Embedding and search |
| `aecs.edge` | `metadata.subject`, `signals`, first `authored` segment | Small on-device models with tight budgets |

## 4. Rules to Settle

1. Whether a profile can require a minimum AECS-1 conformance profile from its producer.
2. How a consumer records which profile produced an input, so results can be reproduced.
3. Registration process for vendor profiles.
