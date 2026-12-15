# aecs-example (Rust)

An example implementation of [AECS-1 1.2 (draft)](../../specs/AECS-1-ai-email-consumption.md)
in Rust. It is an example, not a reference: the specification is the only normative text,
and where this crate disagrees with it, the specification is right. It is checked against
the [conformance suite](../../specs/conformance/) like any other implementation.

It claims the **Core producer** and **Content producer** profiles (§10.1, §10.2), and its
`aecs-driver` binary answers every op in [DRIVER.md](../../specs/conformance/DRIVER.md). The
crate is MIT licensed and not published to crates.io (`publish = false`).

## What it does

`normalize(raw: &[u8]) -> NormalizedEmail` turns the octets of one RFC 5322 message into a
`NormalizedEmail` that serialises to JSON with serde. It never panics and never fails on
malformed input; problems become `processing.warnings`.

| Module | Covers |
|---|---|
| `threading` | Message-ID validity and extraction, `threadId` and `threadIdSource`, the fallback hash, synthetic IDs (§4.1.1, §5) |
| `dates` | The §6.1 `Date` grammar, including two- and three-digit years and negative timestamps |
| `mime` | Header fields, encoded words, RFC 2231 parameters, transfer and charset decoding, body selection (§4.2, §4.3.2) |
| `html` | Text from HTML, hidden content removed (§4.3.3) |
| `content` | `clean`, `segments` and `forAI`, the invisible-character rule and truncation (§4.3.1, §4.3.4, §4.3.5) |
| `normalize` | The whole object |

Dependencies are few and pinned: `serde`, `serde_json`, `sha2`, `base64`, `encoding_rs`
(WHATWG charset labels) and `unicode-normalization` (NFC for the fallback hash). The MIME
reader is a small one of its own, so that body selection follows §4.3.2 exactly.

## Usage

```rust
use aecs_example::normalize;

let raw = b"From: Sam <sam@example.com>\r\nMessage-ID: <r2@example.com>\r\n\
            In-Reply-To: <r1@example.com>\r\n\r\nSee you there\r\n";
let email = normalize(raw);
assert_eq!(email.thread_id, "r1@example.com");
println!("{}", serde_json::to_string_pretty(&email).unwrap());
```

`normalize_with` takes `NormalizeOptions`: the `forAI` limit in code points (8,000 by
default; AECS-1 sets none), a fixed `processedAt`, and `receivedAt` from your transport.

## Run the checks

From the repository root, with Rust 1.88 or later and Node 22 (for the runner):

```bash
cargo test --manifest-path examples/rust/Cargo.toml     # unit, conformance and robustness tests
cargo clippy --manifest-path examples/rust/Cargo.toml --all-targets -- -D warnings
```

`cargo test` builds the `aecs-driver` binary and runs the repository's conformance runner
against it, failing on any failed or unclaimed fixture. To run the runner yourself, from the
repository root:

```bash
cargo build --release --manifest-path examples/rust/Cargo.toml
node conformance/run.mjs -- examples/rust/target/release/aecs-driver
```

With Python's `jsonschema` installed, the runner also checks every `normalize` result
against the JSON Schema.

The robustness tests feed random bytes and mutated messages through `normalize`, the date
parser, cleaning and the HTML renderer, checking the invariants AECS-1 states (octet-faithful
`rawFull`, a non-empty `clean` for a non-empty body, `segments` that rebuild `clean`, `forAI`
within its limit). They are seeded and deterministic. Run them longer with
`AECS_FUZZ_ITERATIONS=200000 cargo test --release --test robustness`.

## Known limits

- `security` holds only `sourceDigest`. Nothing is read from `Authentication-Results`, and no
  signature is verified.
- `thread.position` is always `null`: the crate normalises one message at a time and has no
  thread reconciliation step.
- The whole message is held in memory; there is no streaming interface.
- The MIME reader is deliberately small. It follows AECS-1 §4.3.2 for body selection but is
  not a general-purpose MIME library.

## Choices this example makes

These are places where AECS-1 leaves a choice to the producer, or where its text can be
read more than one way. They are this crate's choices, not requirements.

- **Fallback `clean` and invisible characters.** §4.3.1 rule 6 says `clean` must equal
  `text`; §4.3.4 says Tag characters must be removed from `clean`. The fallback here is
  `text` with invisible characters removed.
- **Numeric zones.** §6.1 does not bound a numeric offset. Offsets with minutes above 59 or
  hours above 23 are treated as a time out of range, so the value is unparseable.
- **Years after conversion.** A local time inside years 1 to 9999 that falls outside them in
  UTC is unparseable, because §6 cannot represent it.
- **`multipart/alternative`.** When several alternatives qualify, the first is selected.
  Non-text leaves inside an unselected alternative (for example images in its
  `multipart/related`) are attachments.
- **Message-ID with a comment.** §5.1 tests the whole header value, so
  `<a@example.com> (comment)` is valid as written. No comments are removed before the test.
- **`alternative-mismatch`.** "Differ materially" is a heuristic: five or more distinct
  words, and over a quarter of all distinct words, in only one alternative.
- **Emoji tag sequences.** The base of a tag sequence is checked against a range table that
  approximates Unicode `Extended_Pictographic`.
- **`security`.** Only `sourceDigest` is populated, because it is the only fact this
  producer establishes itself. Nothing is read from `Authentication-Results`.

## Licence

MIT, like the rest of the repository's code. The specification is CC0.
