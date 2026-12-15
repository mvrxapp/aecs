---
title: JSON Schema
description: Machine-checkable JSON Schema for the NormalizedEmail shape defined by AECS-1.
---

[`normalized-email.schema.json`](https://github.com/mvrxapp/aecs/blob/main/specs/schema/normalized-email.schema.json)
is the machine-checkable JSON Schema for the `NormalizedEmail` object defined in
[AECS-1 §3](/aecs/specs/aecs-1/05-normalizedemail-schema/). It checks shape and nullability, not how fields were derived; the
[conformance suite](/aecs/reference/conformance/) checks derivations. It accepts unknown
properties at every level, so a consumer that validates against it keeps working when later
versions add fields (AECS-1 §9).

It ships inside the `@mvrx/aecs` npm package:

```ts
import schema from "@mvrx/aecs/schema";
```

or fetch it directly from the repo at the path above.
