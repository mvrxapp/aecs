---
title: Conformance suite
description: Fixtures and an independent checker for verifying an AECS-1 implementation's threading, timestamp and content-preservation behavior.
---

The [conformance suite](https://github.com/mvrxapp/aecs/tree/main/specs/conformance)
is a set of language-neutral fixtures mapped to the conformance points in
[AECS-1 §10](/aecs/specs/aecs-1/12-conformance/). It covers threading and `References`
extraction (§5), `Date` parsing (§6.1), raw-message identity and `rawFull` fidelity
(§4.1.1, §4.3), content preservation (§4.3.1) and the object shape (JSON Schema).

An implementation in any language runs the suite through a small driver program that reads
JSON requests on standard input and answers on standard output. The contract is in
[DRIVER.md](https://github.com/mvrxapp/aecs/blob/main/specs/conformance/DRIVER.md).

`verify.py` is an independent checker that confirms the fixtures themselves agree with
the specification:

```bash
git clone https://github.com/mvrxapp/aecs.git
cd aecs
python3 specs/conformance/verify.py
```
