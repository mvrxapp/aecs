---
title: "10. Conformance"
---


An implementation claims one or more of these profiles. A threading-only library can claim Core producer alone. Each point has a stable identifier for test suites and implementation notes. Fixtures are in `specs/conformance/`.

### 10.1 Core Producer

- **AECS1-P1** Every object has non-null `messageId` and `threadId`; a synthetic `messageId` follows [§4.1.1](/aecs-1/specs/aecs-1/06-field-definitions/#411-synthetic-messageid).
- **AECS1-P2** `threadId` follows [§5](/aecs-1/specs/aecs-1/07-threading/) exactly, including validity, `References` extraction and the fallback encoding, and `thread.threadIdSource` when populated names the rule used.
- **AECS1-P3** Timestamps follow [§6](/aecs-1/specs/aecs-1/08-timestamps/): UTC, `Z` suffix, second precision, the [§6.1](/aecs-1/specs/aecs-1/08-timestamps/#61-date-header-parsing) grammar, and `null` rather than a guess.
- **AECS1-P4** `thread.position` is `null` unless computed from the complete thread, ordered per [§6.3](/aecs-1/specs/aecs-1/08-timestamps/#63-ordering).
- **AECS1-P5** `content.rawFull`, if populated, is octet-faithful, with `rawFullEncoding` per [§4.3](/aecs-1/specs/aecs-1/06-field-definitions/#43-content).
- **AECS1-P6** Header-derived `metadata` follows [§4.2](/aecs-1/specs/aecs-1/06-field-definitions/#42-metadata); `receivedAt` is never derived from `Date`.
- **AECS1-P7** Custom fields use the `x_` prefix; `processing.specVersion` is set whenever `processing` is present.
- **AECS1-P8** `security`, if populated, follows [§4.8](/aecs-1/specs/aecs-1/06-field-definitions/#48-security).

### 10.2 Content Producer

Core producer, plus:

- **AECS1-C1** The body is selected and decoded per [§4.3.2](/aecs-1/specs/aecs-1/06-field-definitions/#432-body-selection), with the warnings it requires.
- **AECS1-C2** HTML-derived text follows [§4.3.3](/aecs-1/specs/aecs-1/06-field-definitions/#433-deriving-text-from-html).
- **AECS1-C3** `clean` follows [§4.3.1](/aecs-1/specs/aecs-1/06-field-definitions/#431-content-preservation).
- **AECS1-C4** `forAI` follows [§4.3.4](/aecs-1/specs/aecs-1/06-field-definitions/#434-forai), including the truncation flag and the invisible-character rule.
- **AECS1-C5** `segments`, if populated, partition `clean` per [§4.3.5](/aecs-1/specs/aecs-1/06-field-definitions/#435-segments).
- **AECS1-C6** `signals`, if populated, follow their derivations in [§4.7](/aecs-1/specs/aecs-1/06-field-definitions/#47-signals).

A producer need not populate every level; whatever it populates follows these rules.

### 10.3 Consumer

- **AECS1-K1** Treats an omitted field and `null` identically.
- **AECS1-K2** Ignores unknown fields, warnings and segment kinds as [§4](/aecs-1/specs/aecs-1/06-field-definitions/) and [§9](/aecs-1/specs/aecs-1/11-extensibility/) require.
- **AECS1-K3** Treats unrecognised algorithm identifiers as unknown assurance.
- **AECS1-K4** Detects truncation and fallback from `processing`, not from in-band text.
- **AECS1-K5** Meets the requirements in [§7.2](/aecs-1/specs/aecs-1/09-security-considerations/#72-consumer-requirements).

### 10.4 Fixtures

| Directory | Covers |
|---|---|
| `fixtures/` | AECS1-P2, P3 (decoded header input) |
| `references/` | AECS1-P2 (`References` extraction from raw header values) |
| `dates/` | AECS1-P3 (RFC 5322 `Date` grammar) |
| `messages/` | AECS1-P1, P2, P5, P6 (raw message octets, including `metadata.from`); C1 where a fixture expects a body-decoding warning; C2 where it lists `textMustContain` or `textMustNotContain` |
| `content/` | AECS1-C3; C4 for the invisible-character rule (`invisible-*` files) |
| `schema/` | Object shape: valid and invalid instances |

`specs/schema/normalized-email.schema.json` checks the shape and nullability of an object. It does not check derivations.

---
