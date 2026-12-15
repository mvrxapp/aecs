---
title: "AECS-ANN-1: Annotations Sidecar"
---


**Version:** 0.1.0-draft  
**Status:** Draft (companion document, outline only)  
**Date:** 2026-12-15  
**Licence:** CC0 1.0 (public domain)

---

## Status of This Document

This is an outline for discussion. It is a companion to AECS-1 and does not change AECS-1 conformance. Field names and rules here may change before a first stable version. Implementations SHOULD NOT depend on it yet.

## 1. Purpose

AECS-1 keeps `NormalizedEmail` free of model outputs: an object describes what the message says, never what a model thought about it. Decision models, classifiers, summarisers and embedding models still need somewhere to put their answers. AECS-ANN-1 defines that place: a separate **annotation record** that points at a message or thread and carries one model's output with enough provenance to trust, compare or discard it later.

Keeping annotations outside the message object means a message can be re-scored by a newer model without rewriting the message, several models can disagree side by side, and a consumer that does not trust a model can ignore its records entirely.

## 2. Annotation Record (Outline)

```json
{
  "annotationId": "string",
  "target": { "messageId": "string", "threadId": "string | null", "segment": "string | null" },
  "question": "string",
  "kind": "binary | categorical | ordinal | region | vector | text",
  "value": "kind-specific",
  "calibrated": "boolean",
  "evidence": ["{messageId}#{segmentId}"],
  "provenance": {
    "model": "string",
    "modelVersion": "string",
    "profile": "string | null",
    "producedAt": "YYYY-MM-DDTHH:MM:SSZ",
    "inputSpecVersion": "1.2",
    "inputProducer": { "name": "string", "version": "string" }
  },
  "expiresAt": "string | null"
}
```

- `target` identifies what was annotated. `segment` uses AECS-1 segment ids (AECS-1 §4.3.5).
- `kind` fixes the shape of `value`: `binary` is a probability between 0 and 1; `categorical` is a map of label to probability; `ordinal` is a map over an ordered scale; `region` is a list of segment ids or code-point ranges within one segment; `vector` is an embedding with its dimension and model; `text` is free text, such as a summary.
- `calibrated` is REQUIRED for `binary`, `categorical` and `ordinal`. It says whether the probabilities were checked against observed outcomes. A consumer SHOULD NOT apply a fixed probability threshold to an uncalibrated value.
- `evidence` lists segment references that support the answer. A reference is valid only for the producer and spec version recorded in `provenance`.
- `provenance` records exactly which model and which `NormalizedEmail` producer the answer depends on, so a record can be invalidated when either changes.

## 3. Rules to Settle

1. Whether thresholds and routing (for example "assign above 0.7, queue for a person between 0.3 and 0.7") belong in the record, the consumer profile, or only in the application.
2. How a record becomes stale: by `expiresAt`, by a newer model version, or by a change to the message's normalised form.
3. Storage keys and the relationship to AECS-1's mailbox-scoped identity (AECS-1 §4.1).
4. Security: annotation values are model output derived from untrusted email and are themselves untrusted. Text annotations MUST be treated like email content when reused in a prompt.
