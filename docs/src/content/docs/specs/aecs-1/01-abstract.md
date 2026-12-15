---
title: "Abstract"
---


This specification defines `NormalizedEmail`, a JSON representation of one parsed RFC 5322 message that is suitable for AI and LLM consumption, storage, and conversation threading. It defines the shape of the object, how each field is derived from the message, and what a producer must do to keep untrusted content from being mistaken for trusted content. Transport, mailbox management, platform integration and the performance of authentication are out of scope. [§4.8](/aecs/specs/aecs-1/06-field-definitions/#48-security) defines how authentication results, once obtained by a trusted boundary, are represented.

This document is the only normative AECS text. Implementations, SDKs and guides are examples. If one of them disagrees with this document, this document is right.

---
