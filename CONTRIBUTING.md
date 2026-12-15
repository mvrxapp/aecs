# Contributing

Thanks for helping with AECS. This guide is written so that a person or an AI agent can
follow it step by step. Agents should also read [`AGENTS.md`](./AGENTS.md).

## Ground rules

- **The specification never changes to fit code.**
  [`specs/AECS-1-ai-email-consumption.md`](./specs/AECS-1-ai-email-consumption.md) is the
  only normative text. If an example and the specification disagree, the example has the
  bug. If the specification is wrong or unclear, open an issue or a pull request against
  the specification on its own, not as part of a code change.
- **Fixtures first.** A change to a rule starts with a fixture in
  [`specs/conformance/`](./specs/conformance/) that shows the input and the expected result.
  Then the specification text, then the schema if the shape changes, then the examples.
  `python3 specs/conformance/verify.py` must pass, so a fixture cannot disagree with the
  specification.
- **Versioning.** A MINOR version adds fixtures in new files and never changes the expected
  value of an existing one ([AECS-1 §8](./specs/AECS-1-ai-email-consumption.md#8-versioning)).
- **Examples are examples.** Where AECS-1 leaves a choice open, an example records its
  choice in its own README, under "Choices this example makes".
- **Public data only.** Fixtures, tests and docs use reserved example domains
  (`example.com`, `example.org`, `*.example`) and invented names. Never commit real names,
  email addresses, hostnames, account IDs, tokens or keys.

## Kinds of change

| Change | Files | Checks |
|---|---|---|
| Specification wording, no rule change | `specs/*.md` | `node scripts/sync-docs-pages.mjs`, docs build |
| New or changed rule | A fixture in `specs/conformance/`, then `specs/AECS-1-ai-email-consumption.md`, then `specs/schema/` if the shape changes | `python3 specs/conformance/verify.py`, every example's checks |
| Example fix | One directory under `examples/` | That example's tests and the conformance runner |
| Guide or docs | `guides/`, hand-written pages in `docs/` | `node scripts/sync-docs-pages.mjs`, docs build |

The pages under `docs/src/content/docs/specs/` and `docs/src/content/docs/guides/` are
generated from `specs/` and `guides/`. Edit the sources and run
`node scripts/sync-docs-pages.mjs`; do not edit the generated pages.

## Adding an example in a new language

1. Create `examples/<language>/` with the implementation, its tests and a `README.md` in
   the same shape as the existing ones: what it is, a line saying it is an example and not
   the specification, how to use it, how to run its tests and the conformance runner, and
   the choices it makes.
2. Write a driver that follows
   [`specs/conformance/DRIVER.md`](./specs/conformance/DRIVER.md): one JSON request per line
   on stdin, one JSON response per line on stdout, for `threadId`, `extractIds`, `date`,
   `normalize` and, for the Content producer profile, `clean`.
3. Run `node conformance/run.mjs -- <your driver command>` with Python's `jsonschema`
   installed. It must report no failures. Say in the README which profile you claim; any
   op you do not claim answers `{"unsupported": true}`.
4. Make the example's own test suite run the conformance runner, as the Python and Rust
   examples do, so a regression fails the build.
5. Add a job to [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) that installs the
   toolchain, Node 22 (for the runner), Python with `jsonschema` 4.26.0, and runs the
   example's tests. Pin tool versions.
6. Add the example to the table in [`README.md`](./README.md), to
   [`llms.txt`](./llms.txt) and to [`CHANGELOG.md`](./CHANGELOG.md).

## Running the checks

From the repository root:

```bash
python3 specs/conformance/verify.py
pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm test
python3 -m unittest discover -s examples/python/tests -v
cargo test --manifest-path examples/rust/Cargo.toml
node scripts/sync-docs-pages.mjs
cd docs && pnpm install --frozen-lockfile && pnpm build
```

Run the checks for the parts you changed. CI runs the TypeScript, Python and Rust jobs.

## Commits and pull requests

- One logical change per commit. Keep specification, fixture and example changes in
  separate commits, and preferably separate pull requests.
- Subjects are short and descriptive with a scope prefix: `spec:`, `example:`, `docs:`,
  `fix:`, `feat:`. Add a body when the reason is not obvious.
- Do not add AI attribution lines or co-author trailers for tools.
- Do not commit build output (`dist/`, `node_modules/`, `examples/rust/target/`) or
  secrets of any kind.
- Note user-visible changes in [`CHANGELOG.md`](./CHANGELOG.md).

## Licence

By contributing you agree that changes to the specification documents are released under
CC0 1.0 and changes to code under the MIT licence in [`LICENSE`](./LICENSE).
