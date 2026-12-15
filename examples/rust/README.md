# aecs-example (Rust)

An example implementation of [AECS-1 1.2 (draft)](../../specs/AECS-1-ai-email-consumption.md)
in Rust. It is an example, not a reference: the specification is the only normative text,
and where this crate disagrees with it, the specification is right. It is checked against
the [conformance suite](../../specs/conformance/) like any other implementation.

It claims the **Core producer** and **Content producer** profiles (§10.1, §10.2), and its
`aecs-driver` binary answers every op in [DRIVER.md](../../specs/conformance/DRIVER.md). The
crate is MIT licensed and not published to crates.io (`publish = false`).

## What it does

`normalize(raw: &[u8]) -> Result<NormalizedEmail, NormalizeError>` turns the octets of one
RFC 5322 message into a `NormalizedEmail` that serialises to JSON with serde. It never
panics. It fails only when the message header section is over the header-size bound
(§4.3.2), because identifiers must not come from a truncated header section; every other
problem, malformed input included, becomes a `processing.warnings` entry.

| Module | Covers |
|---|---|
| `address` | Address lists, group syntax and which entries are mailboxes (§4.2) |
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
let email = normalize(raw).expect("the header section is within bounds");
assert_eq!(email.thread_id, "r1@example.com");
println!("{}", serde_json::to_string_pretty(&email).unwrap());
```

`normalize_with` takes `NormalizeOptions`: the `forAI` limit in code points (8,000 by
default and at least 64; AECS-1 sets none), a fixed `processedAt`, and `receivedAt` from
your transport.

The conformance driver answers a failed `normalize` with an `error` line, as
[DRIVER.md](../../specs/conformance/DRIVER.md) asks.

## Run the checks

From the repository root, with Rust 1.88 or later and Node 22 (for the runner):

```bash
cargo test --manifest-path examples/rust/Cargo.toml     # unit, conformance and robustness tests
cargo clippy --manifest-path examples/rust/Cargo.toml --all-targets -- -D warnings
cargo fmt --manifest-path examples/rust/Cargo.toml --check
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

The robustness tests feed random bytes, mutated messages and adversarially built ones (deep
nesting, parts over a megabyte, unterminated boundaries, unknown charsets, encoded CRLF in
headers, NULs, duplicate and missing headers) through `normalize`, the date parser, cleaning
and the HTML renderer. Nothing may panic, a second run must give the same output, and the
invariants AECS-1 states must hold (octet-faithful `rawFull`, a valid or synthetic
`messageId`, a non-empty `clean` for a non-empty body, `segments` that rebuild `clean`,
`forAI` within its limit), and a header section over the bound must fail rather than yield
identifiers. They are seeded and deterministic. Run them longer with
`AECS_FUZZ_ITERATIONS=200000 cargo test --release --manifest-path examples/rust/Cargo.toml --test robustness`.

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

- **Bounds.** A header section is read up to 2,000 fields and 256 KiB of header lines
  (skipped lines included). Over that, the message header fails `normalize`; a part header
  keeps the fields read so far and adds `body-truncated`. MIME nesting is followed 32 deep
  (a deeper multipart becomes one attachment) and at most 4,096 parts are read; either
  limit adds `body-truncated`. The body size is not bounded. The HTML tree builder's walks
  over its open elements are counted against a budget linear in the HTML's size (32 steps
  an octet, plus a million); markup built to exceed it stops the parse there, drops the
  rest of that HTML and adds `body-truncated`. Ordinary nesting, even 100,000 deep, stays
  well inside it.
- **`multipart/alternative`.** When several alternatives qualify, the first is selected.
  Non-text leaves inside an unselected alternative (for example images in its
  `multipart/related`) are attachments.
- **`alternative-mismatch`.** "Differ materially" is a heuristic: one alternative has a
  letter or digit and the other none (so an empty plain alternative beside HTML with text
  counts), or five or more distinct words, and over a quarter of all distinct words, are
  in only one alternative.
- **Malformed `Content-Type`.** A part whose `Content-Type` does not match the §4.3.2
  grammar is an attachment with `contentType` `application/octet-stream`, and its `name`
  parameter is not read.
- **Addresses.** An entry's addr-spec is the text inside its first closed `<...>`, trimmed
  of White_Space, so `< a@example.com >` is a mailbox and `<@relay.example.com:a@example.com>`
  keeps the route. An unclosed `<` is not a bracket. Group syntax is flattened: a `:`
  discards the text before it and a `;` ends an entry. A display name is the text before
  the `<` with comments and double quotes removed, then decoded; an entry without brackets
  has none. The same mailbox test applies to every address list, not only `From`.
- **Encoded words.** Each word is decoded on its own, so a character split across two
  words becomes two replacement characters. A word that is not strictly valid (a `Q`
  escape that is not two hex digits, base64 with wrong padding) stays literal; a word in
  an unknown charset is decoded as no charset and adds `charset-fallback`.
- **Header lines.** A line that is neither a field nor a continuation is skipped with
  `malformed-mime`, in part headers too. A line that starts with whitespace before any
  field is read as an ordinary line.
- **Hidden HTML.** Which element text belongs to is decided by the parts of the WHATWG
  tree construction algorithm that decide hiding, ported from the conformance checker:
  scope rules for end tags, implied end tags, raw text elements, foster parenting,
  reopened formatting elements, the adoption agency algorithm and the document mode from
  the DOCTYPE. The first `frameset`, `select`, `svg`, `math`, `template` or `noscript`
  start tag ends the readable content, as §4.3.3 requires. Inline styles of `font-size` or
  `opacity` zero are treated as hidden too (a SHOULD).
- **Quoted HTML.** `<blockquote>` nesting deeper than 32 is written with 32 `> ` prefixes,
  so a run of unclosed blockquotes cannot make the text grow quadratically.
- **`security`.** Only `sourceDigest` is populated, because it is the only fact this
  producer establishes itself. Nothing is read from `Authentication-Results`.

## Licence

MIT, like the rest of the repository's code. The specification is CC0.
