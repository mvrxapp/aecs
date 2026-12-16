---
title: Conformance suite
description: Fixtures and an independent checker for verifying an AECS-1 implementation's threading, timestamp and content-preservation behavior.
---

The [conformance suite](https://github.com/owenob1/aecs-1/tree/main/specs/conformance)
is a set of language-neutral fixtures mapped to the conformance points in
[AECS-1 §10](/aecs-1/specs/aecs-1/12-conformance/). It covers threading and `References`
extraction (§5), `Date` parsing (§6.1), raw-message identity and `rawFull` fidelity
(§4.1.1, §4.3), content preservation (§4.3.1) and the object shape (JSON Schema).

An implementation in any language runs the suite through a small driver program that reads
JSON requests on standard input and answers on standard output. The contract is in
[DRIVER.md](https://github.com/owenob1/aecs-1/blob/main/specs/conformance/DRIVER.md).

The runner, [`conformance/run.mjs`](https://github.com/owenob1/aecs-1/blob/main/conformance/run.mjs),
feeds every fixture to a driver and reports each result. It needs Node 22. With Python's
`jsonschema` package installed, it also checks every `normalize` result against the JSON
Schema.

```bash
git clone https://github.com/owenob1/aecs-1.git
cd aecs
node conformance/run.mjs -- <command that starts your driver>
node conformance/run.mjs -- python3 examples/python/driver.py   # for example
```

An op the driver does not claim is reported as not claimed, not failed, so an
implementation can state which profile it meets (Core producer, Content producer).

`verify.py` is an independent checker that confirms the fixtures themselves agree with
the specification:

```bash
python3 specs/conformance/verify.py
```
