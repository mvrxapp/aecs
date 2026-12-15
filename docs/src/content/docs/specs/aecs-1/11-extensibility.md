---
title: "9. Extensibility"
---


A producer MAY add fields to `NormalizedEmail` or any nested object. Custom field names MUST start with `x_`, and SHOULD use `x_<vendor>_<name>` (for example `x_acme_score`). The prefix `x_aecs_` is reserved for AECS companion documents. Custom fields MUST NOT change the meaning of fields defined here.

Consumers MUST ignore fields they do not recognise, including fields added by later AECS-1 versions. Validation against the published schema is a producer check; the schema accepts unknown properties so that a consumer validating against it stays forward-compatible.

---
