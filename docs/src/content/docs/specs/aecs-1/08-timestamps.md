---
title: "6. Timestamps"
---


- All instants in `NormalizedEmail` MUST be UTC.
- `metadata.date`, `metadata.receivedAt`, `processing.processedAt` and `security.verifiedAt` MUST have the form `YYYY-MM-DDTHH:MM:SSZ`, with the `Z` suffix and no fractional seconds.
- `metadata.timestamp` MUST be the integer Unix epoch second of `metadata.date`. It can be negative.
- If `Date` is absent or unparseable, `metadata.date` and `metadata.timestamp` MUST be `null`. A producer MUST NOT substitute a receipt time, processing time or any other guess. When the header was present but unparseable, it MUST add `date-unparseable` to `processing.warnings`.

### 6.1 `Date` Header Parsing

Producers MUST parse `Date` as RFC 5322 §3.3 `date-time`, including the obsolete forms of §4.3, with these rules, so that every implementation produces the same result:

- Comments and folding whitespace are ignored. After unfolding ([§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata)), folding whitespace is space (U+0020) and tab (U+0009) only. The value is not otherwise trimmed before it is parsed, so any other character outside the grammar, U+00A0 included, makes it unparseable.
- Digits are ASCII. Hour, minute and second have two digits. A year has two, three or four digits; a longer year is unparseable. A numeric zone has hours 00 to 23 and minutes 00 to 59; any other numeric zone is unparseable.
- The day-of-week, if present, is ignored and MUST NOT cause a failure, even when it is wrong.
- Two-digit years 00 to 49 are 2000 to 2049, and 50 to 99 are 1950 to 1999. Three-digit years have 1900 added.
- Seconds can be omitted (they are 0). A seconds value of 60 is treated as 59.
- Zones: a numeric offset is applied. `-0000`, `UT`, `GMT` and `Z` are +0000. `EST` is -0500, `EDT` -0400, `CST` -0600, `CDT` -0500, `MST` -0700, `MDT` -0600, `PST` -0800, `PDT` -0700. Any other alphabetic zone, including single military letters, is +0000.
- A value with no zone, an invalid calendar date, a time out of range, or a UTC instant before `0001-01-01T00:00:00Z` or after `9999-12-31T23:59:59Z` is unparseable. The bounds apply to the UTC instant, after the zone is applied.
- A value of the form `YYYY-MM-DDTHH:MM:SS`, an optional fraction (`.` and one or more digits), then `Z` or `±HH:MM`, MUST be accepted. A fraction is discarded toward negative infinity. The rules above on digits, seconds of 60, zones and bounds apply to it.
- A value that matches neither the RFC 5322 grammar nor that form is unparseable.

### 6.2 `receivedAt`

`metadata.receivedAt` is when the system of record received the message, as supplied by the transport: for example IMAP `INTERNALDATE`, JMAP `receivedAt`, or the receipt time of an inbound webhook. It MUST NOT be derived from the `Date` header and MUST NOT change when a stored message is normalised again. A producer that does not know it leaves it absent or `null`.

### 6.3 Ordering

`thread.position` orders a thread by `metadata.timestamp` ascending, with `null` timestamps last. Ties MUST be broken by comparing `messageId` by Unicode code point. `Date` is set by the sender and can be wrong or false; a consumer that needs arrival order uses `metadata.receivedAt`.

---
