# AGENTS.md

Entry point for AI agents working in this repository. Humans are welcome to read it too.

## What this repository is

AECS-1 is a specification for turning one raw RFC 5322/MIME email into a deterministic JSON
object, `NormalizedEmail`. This repository holds the specification, a JSON Schema,
language-neutral conformance fixtures, a conformance runner, and example implementations in
TypeScript, Python and Rust.

| Path | What it is | Normative? |
|---|---|---|
| `specs/AECS-1-ai-email-consumption.md` | The specification (1.2.0 draft; 1.1.1 is stable) | Yes, the only normative text |
| `specs/schema/normalized-email.schema.json` | JSON Schema for the object's shape | Machine-checkable artefact of the spec |
| `specs/conformance/` | Fixtures, `DRIVER.md` (driver contract), `verify.py` (fixture checker) | Test vectors for the spec |
| `specs/AECS-ANN-1-*.md`, `specs/AECS-PROFILES-1-*.md`, `specs/profiles/` | Companion draft outlines | Separate, never change AECS-1 conformance |
| `conformance/run.mjs`, `conformance/drivers/` | Language-neutral runner and the TypeScript driver | No, tooling |
| `examples/typescript/`, `examples/python/`, `examples/rust/` | Example implementations | No |
| `examples/storage/` | Storage schemas and code | No |
| `guides/` | Storage guide, TypeScript SDK and Cloudflare guide | No |
| `docs/` | Starlight docs site; pages under `docs/src/content/docs/specs/` and `guides/` are generated | No |

## The boundary between spec and examples

- The specification is right. When an example disagrees with it, fix the example.
- Never change the specification, schema or fixtures to make code pass. A specification
  change is its own change, with its own fixtures, reviewed on its own.
- Choices the specification leaves open belong in an example's README under "Choices this
  example makes", not in the specification.
- Example code must not be cited as the definition of a rule. Cite the section of AECS-1.

## Reading order

1. `specs/AECS-1-ai-email-consumption.md`: §3 overview, §4 fields, §5 threading, §6
   timestamps, §7 security, §10 conformance points.
2. `specs/schema/normalized-email.schema.json`.
3. `specs/conformance/README.md`, then `specs/conformance/DRIVER.md`.
4. The example closest to your language and its `README.md` and driver
   (`examples/python/driver.py`, `examples/rust/src/bin/aecs-driver.rs`,
   `conformance/drivers/typescript.mjs`).

## Implementing AECS-1 in a new language

1. Read the specification sections above. Decide which profile you claim: Core producer
   (§10.1) or Content producer (§10.2).
2. Write a driver that reads one JSON request per line on stdin and writes one JSON response
   per line on stdout, for the ops in `specs/conformance/DRIVER.md`: `threadId`,
   `extractIds`, `date`, `normalize` and, for Content producer, `clean`. Answer
   `{"unsupported": true}` for an op you do not claim.
3. Run the runner until it reports no failures:
   `node conformance/run.mjs -- <command that starts your driver>`.
4. Install Python's `jsonschema` so the runner also validates every `normalize` result
   against the schema.
5. To add it to this repository, follow `CONTRIBUTING.md` (directory, README, CI job).

## Checks

Run from the repository root.

```bash
python3 specs/conformance/verify.py                       # fixtures agree with the spec

pnpm install --frozen-lockfile                            # TypeScript example (Node 22, pnpm 9)
pnpm typecheck && pnpm build && pnpm test                 # tests include the conformance runner
node conformance/run.mjs -- node conformance/drivers/typescript.mjs

python3 -m unittest discover -s examples/python/tests -v  # Python example (3.11+)
node conformance/run.mjs -- python3 examples/python/driver.py

cargo test --manifest-path examples/rust/Cargo.toml       # Rust example (1.88+), runs the runner
cargo clippy --manifest-path examples/rust/Cargo.toml --all-targets -- -D warnings

node scripts/sync-docs-pages.mjs                          # regenerate docs pages from specs/ and guides/
cd docs && pnpm install --frozen-lockfile && pnpm build   # docs site
```

Run only the checks for what you changed. CI (`.github/workflows/ci.yml`) runs the
TypeScript, Python and Rust jobs on every pull request.

## Rules for changes

- Fixture first: a change to a rule starts with a fixture that shows it, then the
  specification text, then the examples.
- A MINOR version adds fixtures in new files and never changes the expected value of an
  existing one (AECS-1 §8, `specs/conformance/README.md`). A normative change updates the
  specification, the schema and the fixtures together.
- Edit `specs/` and `guides/`, then run `node scripts/sync-docs-pages.mjs`. Never hand-edit
  the generated pages under `docs/src/content/docs/specs/` or `docs/src/content/docs/guides/`.
- Use reserved example domains (`example.com`, `example.org`, `*.example`) in fixtures,
  tests and docs. No real names, addresses, hostnames, account IDs or credentials.
- Commit messages are plain and descriptive with a scope prefix (`spec:`, `example:`,
  `docs:`, `fix:`). No AI attribution or co-author trailers.
- Record user-visible changes in `CHANGELOG.md`.
