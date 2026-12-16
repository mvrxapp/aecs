---
title: "5. Threading"
---


### 5.1 Algorithm (AECS-1 §5)

```
1. References present     → first entry that is a VALID Message-ID (not just list[0])   threadIdSource "references"
2. In-Reply-To valid       → that Message-ID                                            threadIdSource "in-reply-to"
3. Own Message-ID valid    → use it (root message)                                      threadIdSource "message-id"
4. No valid Message-ID     → SHA-256(from_lower + ":" + subject_lower_trimmed + ":" + date_utc),
                             each part NFC, UTF-8 encoded, lowercase hex               threadIdSource "fallback"
```

Angle brackets stripped. Whitespace trimmed. "Valid" has a precise definition (AECS-1 [§5.1](/aecs-1/specs/aecs-1/07-threading/#51-validity-of-a-message-id))
— not every list entry counts, and validity gates whether rule 4 fires at all. Result is
always stable regardless of processing order.

### 5.2 Position

`thread.position` is `number | null` (AECS-1 [§4.4](/aecs-1/specs/aecs-1/06-field-definitions/#44-thread)) — it can't be computed from one message
in isolation, so:

- `parse()` always sets `thread.position` to `null` — a single incoming message has no view
  of the rest of its thread.
- `getMessage()` (single-row lookup, [§3.8](/aecs-1/guides/typescript-sdk/03-core-api/#38-query-api)) also returns `thread.position: null` for the same
  reason — it doesn't load sibling messages.
- `getThread()` and `EmailThread.from()` are the only two operations that populate it,
  because both have the full set of messages in a thread available. Both compute it
  identically: sort ascending by `metadata.timestamp` (not receipt order — see AECS-1 [§4.4](/aecs-1/specs/aecs-1/06-field-definitions/#44-thread)),
  then assign `position = 0, 1, 2, ...` by that sorted order.

```typescript
const thread = EmailThread.from(messages);
// messages[0].thread.position === 0 (earliest by metadata.timestamp)
// messages[1].thread.position === 1

const email = await parse(incoming);
// email.thread.position === null — no thread context yet
```

### 5.3 Custom `threadId`

```typescript
const email = await parse(message, {
  threadIdResolver: (headers) =>
    `support:${headers.from?.toLowerCase()}:${headers.subject?.toLowerCase()}`,
});
```

---
