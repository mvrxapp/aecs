---
title: JSON Schema
description: Machine-checkable JSON Schema for the NormalizedEmail shape defined by AECS-1.
---

[`normalized-email.schema.json`](https://github.com/owenob1/aecs-1/blob/main/specs/schema/normalized-email.schema.json)
is the machine-checkable JSON Schema for the `NormalizedEmail` object defined in
[AECS-1 §3](/aecs-1/specs/aecs-1/05-normalizedemail-schema/). It checks shape and nullability, not how fields were derived; the
[conformance suite](/aecs-1/reference/conformance/) checks derivations. It accepts unknown
properties at every level, so a consumer that validates against it keeps working when later
versions add fields (AECS-1 §9).

The TypeScript example package (`examples/typescript/`, not published to npm) also ships
it as a subpath export:

```ts
import schema from "@mvrx/aecs/schema";
```

Any other implementation can read it from the repository at the path above.
