# Changelog

All notable changes to `@mvrx/aecs` and the AECS specifications in this repository.
Spec release history is also kept in each spec's Versioning section
([AECS-1 §8](./specs/AECS-1-ai-email-consumption.md#8-versioning)).

## Unreleased: example implementation follows AECS-1 1.2.0 draft

`@mvrx/aecs` is now described as an example implementation, not a reference one.

### Changed (breaking for 0.x)
- **Stored `content.forAI` never carries a wrapper or attachment text.** Use `email.forAI()`
  (or `EmailThread.forAI()`) to render with a wrapper and, with `attachmentsInForAI`,
  attachment text. `decideEmail()` and `emailToDecisionState()` take a `wrapper` option.
- `processing.attachmentErrors` is now `processing.x_attachmentErrors`, because it is not
  an AECS-1 field. `processing.specVersion` defaults to `"1.2"`.
- An attachment with no filename has `filename: ""` instead of `"attachment"`.

### Fixed
- `rawFull` keeps the original octets: valid UTF-8 as text, otherwise base64 with
  `rawFullEncoding: "base64"`. Synthetic message IDs hash those octets.
- `Date` headers follow the AECS-1 §6.1 grammar (obsolete zones, two-digit years, leap
  seconds, years before 100); `References` and `In-Reply-To` extraction follows §5.2.
- The fallback thread hash lowercases the From address.
- `forAI` truncation counts code points, keeps the beginning and end, and sets
  `processing.forAITruncated`. Invisible Tag, bidirectional and zero-width characters are
  removed from `clean` and `forAI`.
- Thread ordering ties break by code point, not locale.
- `metadata.from.email` keeps the addr-spec as written (case preserved); a `From` with no
  mailbox gives `from: null`. Groups are flattened.
- MIME parsing is done by the example itself, with bounds (`MAX_MIME_DEPTH`,
  `MAX_MIME_PARTS`, `MAX_HEADER_BYTES`, `MAX_HEADER_FIELDS`) that end parsing with a
  warning instead of throwing or hanging. Address lists are split in linear time and capped.
- HTML to text drops `head`, `title`, `template`, `script` and `style`, and content hidden
  with `display:none` or `visibility:hidden`, with the `hidden-content` warning.
- Header octets that are not UTF-8 decode as windows-1252 with `charset-fallback`. Body parts
  with an unknown or unsupported charset, including UTF-7, are decoded as if no charset
  were given.
- `forAI` truncation cuts quoted context first, then forwarded content past its start, then
  the middle, with a `[truncated]` line at each cut.
- `inReplyTo` is the first extracted ID; threading tests the whole `In-Reply-To` value.
- Control characters (C0 except tab and line feed, DEL, C1) are removed with the other
  invisible characters; ZWJ and ZWNJ are kept.

### Moved
- The TypeScript example now lives in `examples/typescript/`. The repository root is a
  private pnpm workspace: `pnpm install --frozen-lockfile && pnpm typecheck && pnpm build &&
  pnpm test` runs the example's checks, and `pnpm conformance` runs the conformance runner.
  The build copies the schema and fixtures into the package.

### Added
- `thread.threadIdSource`, `content.rawFullEncoding` and `processing.warnings`
  (`message-id-synthesized`, `date-unparseable`, `duplicate-header`).
- `conformance/run.mjs`, a runner for the conformance driver contract, and
  `conformance/drivers/typescript.mjs`. `pnpm conformance` runs it; the test suite does too.
- Optional fields: `metadata.sender`, `replyTo`, `receivedAt`, `autoSubmitted`, `listId`,
  `content.segments`, `signals`, `security.sourceDigest`, `processing.producer` and
  `processing.textSource`, plus the `opaque-body`, `alternative-mismatch` and
  `malformed-mime` warnings.
- Robustness tests: a seeded generator feeds random, structured, mutated and adversarial
  input and checks that parsing never throws, stays deterministic and keeps the schema
  invariants.
- TypeScript example: follows the AECS-1 1.2 hardening for Message-ID validity, `References`
  extraction, header line endings, decoded CR/LF in subjects, `rawFull` with 0x00, the strict
  `Date` grammar and the White_Space trim in rule 4.
- Python example (`examples/python`): conforms to AECS-1 1.2, with per-field header decoding,
  stricter Message-ID validity and extraction, the strict `Date` grammar and base64 `rawFull`
  for 0x00. Its tests use reserved example domains.
- Rust example (`examples/rust`): conforms to AECS-1 1.2, with adversarial robustness tests.
- All three examples follow the 1.2 review rounds: WHATWG charset labels and decoding with
  the byte order mark removed, strict encoded words, one header-line rule for messages and
  MIME parts, and hidden HTML decided by HTML tree construction (the TypeScript example uses
  `parse5`; Python and Rust carry a bounded tree builder). `postal-mime` is no longer used.
- Review round 5: the TypeScript example caps blockquote prefixes at 32 and keeps table text
  pending at a cut tag; the Rust example gives a selected HTML leaf precedence for
  `content.html`; the conformance runner checks `content.html`. A `NOTICE` file carries the
  WHATWG licence for the generated encoding and entity tables.
- Review round 6: the TypeScript example corrects two parse5 departures from the HTML Standard
  (`search` as a special element; a table section end tag in a row with no such section in
  scope); the Python and Rust examples reconstruct formatting elements for text in
  `plaintext`.
- Review round 7: the Python and Rust examples generate the full set of implied end tags for
  ruby start tags.
- Legacy CJK encodings (ISO-2022-JP, EUC-JP, Shift_JIS, EUC-KR, Big5, GBK) decode through
  the WHATWG index data in every example, generated by a script that records its source.
  The TypeScript HTML tree adapter no longer slows down quadratically on adversarial markup.
- The conformance runner checks body text, the parsed metadata fields (from, subject, date,
  timestamp) and `warningsExclude`, and reads driver output split on LF only.
- Documentation: agent-first README with a before-and-after example, new `AGENTS.md`,
  `CONTRIBUTING.md` and `llms.txt`, example READMEs in one shape, and the TypeScript guide
  and docs site updated to the 1.2 field names. The package is built from source, not npm.

## Unreleased: AECS-1 1.2.0 draft

Spec-only change. Package code changes are in a separate pull request.

### Changed
- **AECS-1 is now 1.2.0 (Draft).** 1.1.1 stays the current stable release. Status
  vocabulary is Draft and Stable; "Final" is retired. The spec is self-contained: the
  implementation appendices are gone and no implementation is privileged.
- **Threading and dates are fully defined.** References extraction (§5.2), the RFC 5322
  date grammar with obsolete zones and two-digit years (§6.1), ordering with nulls last,
  and `thread.threadIdSource`. `from_email` in the fallback hash is now lowercased (MUST).
- **Why the lowercasing is allowed in a MINOR release.** AECS-1.1 only said SHOULD, so the
  hash of the address as written was never a guaranteed result. §8 now lets a MINOR
  release narrow an input where the previous version allowed more than one result, and
  requires every narrowing to be listed in §8.1. Stored `threadId` values are never
  rewritten, so nothing regroups silently, and §5.5 tells readers how to recognise a rule 4
  value from a producer below 1.2. The 1.1 fixtures are unchanged.
- **Content.** `rawFull` keeps the original octets (`rawFullEncoding`), synthetic message
  IDs hash those octets, body selection and charset fallback are defined, and `forAI` is
  derived only from `clean`, counted in code points, with `processing.forAITruncated`.
- **Security (§7)** is split into producer and consumer requirements: invisible-character
  removal, an authentication trust rule, algorithm-agile signature fields and a warnings
  registry.
- **Conformance (§10)** has named producer, consumer and checker points, each mapped to fixtures.

### Hardened
- **Headers:** line endings (CRLF or bare LF; a bare CR is part of the value), non-UTF-8
  header fields decoded as `windows-1252` with `charset-fallback`, structure parsed before
  decoding, more single-instance headers, `metadata.from` null when `From` has no mailbox.
- **Identifiers:** Message-IDs containing whitespace or control characters are not valid;
  unclosed comments and bracket fragments in `References`; the synthetic `messageId` form
  and its warning are MUSTs; whitespace means Unicode White_Space in §5.
- **Dates:** ASCII two-digit time fields, numeric zone bounds, bounds on the UTC instant,
  and a strict ISO 8601 form that MUST be accepted.
- **Robustness:** bounded header size, MIME depth and part count; `rawFull` complete or
  absent; malformed MIME still yields an object; unknown charsets such as UTF-7 ignored.
- **Security:** a precise emoji tag exception, control and variation-selector removal, safe
  image placeholders, `display:none` and `visibility:hidden` content dropped with
  `hidden-content`, the authentication trust boundary, DMARC alignment and signature scope,
  `verifier` and `verifiedAt` required with results, output encoding and security decisions
  from `text` for consumers.
- **Conformance:** new adversarial and robustness fixtures in `fixtures/`, `references/`,
  `dates/`, `messages/` and `schema/`; `verify.py` checks them all.

### Review fixes
- **Addresses (§4.2):** address fields are split into entries on commas outside quoted
  strings, comments and angle brackets, with group names and group ends defined. An entry
  is a mailbox only with no whitespace or control character and an `@` with a character on
  each side, so `MAILER-DAEMON`, `Mailer <>` and `a@` are skipped and `metadata.from` is
  the first entry that is a mailbox, not the first angle-bracketed address.
- **Absent and null (§4):** `null` stands for an omitted field only where the field's type
  includes null, matching the schema. Top-level objects and `signals` values are typed as
  nullable, as the schema already allowed.
- **Body selection (§4.3.2):** when several `multipart/alternative` parts qualify, the
  first wins; `content.html` is likewise the first HTML alternative.
- **Hidden HTML (§4.3.3):** inline-style matching is defined (CSS comments removed,
  ASCII case-insensitive, whitespace and `!important` ignored), and text hidden only by a
  style sheet is stated to be outside the rule.
- **Invisible characters (§4.3.4):** the three MUST removals run in a fixed order (controls,
  then Tag characters, then repeated variation selectors), and the rule changes no other
  character.
- **Dates (§6.1):** a year has at most four digits; a numeric zone outside the bounds is
  unparseable.
- **Consumers (§7.2):** the invisible-character rule also applies to `content.text` before
  it is shown to a person or a model.
- **Narrowings (§8.1):** the list now also names `From` entry splitting, White_Space
  trimming of Message-IDs, numeric zones with hours 24 to 99 or minutes 60 to 99, a wrong
  day-of-week, and years of more than four digits.
- **Conformance:** five `messages/` fixtures for `From` parsing with expected
  `metadataFrom`, five `content/invisible-*` fixtures for the invisible-character rule, and
  `dates/year-and-zone-limits.json`. `verify.py` splits address entries before picking the
  first mailbox, checks `metadataFrom`, and applies the invisible-character rule to content
  fixtures.
- The publication README no longer links to the removed PDF.

### Review fixes, round 2
- **Header section (§4.2):** unfolding and field names are defined. A line that is neither
  a field nor a continuation is skipped with `malformed-mime` and the header continues; a
  first line that starts with whitespace is read as a field when it contains `:`.
- **Encoded words (§4.2):** the syntax and validity of `B` and `Q` payloads are defined
  (complete padded base64 groups; `=` followed by two hex digits). Invalid words, such as
  `=?utf-8?Q?=ZZ?=` or unpadded base64, stay literal. Each word is decoded on its own, so a
  character split across two words gives U+FFFD. An unknown charset label is ignored with
  `charset-fallback`, and display names follow the same warning rule.
- **Addresses (§4.2):** `;` always ends an entry, every `:` discards the text before it, an
  unclosed `<` runs to the end of the field, White_Space inside `<...>` is trimmed, and
  the display name is defined.
- **Hidden HTML (§4.3.3):** a CSS comment with no `*/` runs to the end of the style value;
  examples for comments before, after and inside a declaration.
- **Narrowings (§8.1)** and the `malformed-mime` registry entry updated to match.
- **Conformance:** 14 `messages/` fixtures for groups, `<<id>>` Message-IDs, encoded-word
  edge cases, non-field header lines and hidden HTML with CSS comments (new
  `textMustContain` and `textMustNotContain` keys). `verify.py` reports `malformed-mime`
  for a skipped header line and `charset-fallback` from a `From` display name, checks
  hidden HTML in a top-level `text/html` body, and spells out its encoded-word, base64 and
  hex rules so they do not depend on the Python version.

### Review fixes, round 3
- **Decoding (§4.2, §4.3.2):** every text decode follows the WHATWG decode algorithm, so a
  byte order mark selects UTF-8 or UTF-16 and is removed, in bodies, header values and
  encoded words. Charset labels are those of the WHATWG Encoding Standard: a producer MUST
  support every encoding in it except `replacement` and `x-user-defined`, which are unknown,
  as is any label not in the table (such as `utf_7` or `unicode_escape`). A `charset`
  parameter or encoded-word charset is non-empty.
- **Header sections (§4.2):** the rules apply to MIME part header sections too; a CR that is
  the last octet of the message belongs to the last line ending. `metadata.subject` is
  trimmed before decoding and not after.
- **Multipart (§4.3.2):** a multipart with no or an empty boundary is malformed and is kept
  as an attachment.
- **Hidden HTML (§4.3.3):** element content follows the WHATWG parsing algorithm with
  scripting disabled (scope boundaries, raw text and RCDATA elements, `</body>` and
  `</html>` close nothing, reopened formatting elements). Inline styles are matched after
  character references and CSS escapes are decoded, with whitespace allowed in
  `! important`. Content a browser never renders (`iframe`, `object`, `noframes`,
  `noembed`, `datalist`, `rp`, media) is hidden content. `hidden-content` is added only
  when dropped text has a non-White_Space character.
- **Invisible characters (§4.3.4):** U+061C, U+200E and U+200F join the SHOULD list; the
  step order is unchanged.
- **Threading (§5.4):** doubled angle brackets are listed as a known divergence.
- **Wording:** lowercase "must", "may" and "should" in prose are reworded so only RFC 2119
  keywords carry requirements.
- **Narrowings (§8.1)** list the non-empty charset, the label table, byte order marks in
  header values and encoded words, and the final CR.
- **Conformance:** 33 new fixtures: 29 in `messages/` (header lines, byte order marks,
  charset labels, one per hidden-HTML case, display names, part headers, multipart without a
  boundary, `metadataSubject`), `dates/month-and-line-end.json`,
  `references/double-brackets.json` and two `content/invisible-*`. `DRIVER.md` says threadId
  `references` are raw values and that drivers escape U+2028 and U+2029. `verify.py` carries
  the WHATWG label table, decodes byte order marks, reads part headers, implements the
  WHATWG tree construction steps that decide hiding, uses whole-string date matching and
  checks text on every readable body.

### Review fixes, round 4
- **Cut tags (§4.3.3):** the first start tag token named `frameset`, `select`, `svg`,
  `math`, `template` or `noscript` ends the readable HTML content. It and everything after
  it are hidden content, with `hidden-content`. The list of parser behaviours in §4.3.3 is
  illustrative, not complete.
- **Document mode (§4.3.3):** quirks, limited-quirks or no-quirks comes from the DOCTYPE
  as the WHATWG algorithm sets it, read only for the plain DOCTYPE form (anything else is
  quirks), so `<!DOCTYPE html>` lets a `<table>` close an open `<p>`.
- **U+0000 in HTML (§4.3.3):** dropped from body text and U+FFFD elsewhere, as the parser
  does; U+FFFD never makes dropped text count for `hidden-content`.
- **Content-Type (§4.3.2):** a grammar (comments removed, tokens, quoted strings, first
  parameter wins, `charset*` ignored); any other value is `malformed-mime` and not a text
  leaf, so a malformed top-level value gives `opaque-body`.
- **Charsets (§4.3.2):** labels are trimmed of ASCII whitespace only; each encoding is
  decoded with its WHATWG decoder and index (JIS X 0208, EUC-KR extensions, Big5 with
  HKSCS, GBK through gb18030).
- **base64 (§4.3.2):** characters outside the alphabet are skipped, decoding stops at the
  first `=`, and a payload that is not complete padded groups adds `malformed-mime`.
- **Dates (§6, §6.1):** only space and tab count as folding whitespace, so U+00A0 around a
  value makes it unparseable; `date-unparseable` is now a MUST.
- **Content preservation (§4.3.1):** a divider directly above an `Original Message`
  separator belongs to the history.
- **Snapshots (§2, §8):** the WHATWG HTML and Encoding snapshots are pinned by commit.
- **Narrowings (§8.1)** list the `Date` whitespace rule; the release notes list the HTML,
  MIME and charset rules.
- **Conformance:** 36 new fixtures: 34 in `messages/` (one per cut tag case, DOCTYPE modes,
  U+0000, `</form>`, `Date` with U+00A0, each multi-octet charset, Content-Type grammar,
  charset label whitespace, base64), `content/divider-above-original-message.json` and
  `fixtures/references-multi-id-element.json`. Message fixtures can list `metadataDate`,
  `metadataTimestamp` and `warningsExclude`. `DRIVER.md` says each `references` element is
  a whole header value and that `from` is not parsed. `verify.py` decodes every charset
  with the WHATWG decoders and the index data in `specs/conformance/encoding/` (generated
  from the pinned snapshot), and implements the cut tags, DOCTYPE modes, U+0000, `</form>`,
  the Content-Type grammar and base64.

### Review fixes, round 5
- **Cut tags (§4.3.3):** the leaf is parsed as if its octets ended immediately before the
  cut tag, so table text still pending there is kept.
- **Blockquotes (§4.3.3):** at most 32 `> ` prefixes, which bounds the size of the text.
- **`content.html` (§4.3.2):** a selected `text/html` leaf takes precedence over an
  unselected HTML alternative earlier in the message.
- **Security (§7.2):** a consumer note that `hidden-content` after a cut tag can mean text a
  person sees was withheld.
- **Versioning (§8):** the cut tags are reserved for refinement in a later MINOR version.
- **Conformance:** 3 new message fixtures; message fixtures can list `contentHtml`, which
  `verify.py` checks.

### Review fixes, round 6
- **`content.html` (§4.3):** LF line endings, like `content.text`.
- **Wording:** `hidden-content` covers content after a cut tag; the §8 cut-tag reservation
  names the warning too.
- **Conformance:** 4 new message fixtures (a table section end tag in a hidden row, `search`
  as a special element, text in `plaintext` reopening a hidden formatting element,
  `content.html` line endings). `verify.py` sends text in `plaintext` through the ordinary
  text path, so it reconstructs formatting elements as the HTML Standard does.
- **Round 7:** one fixture for a ruby `rt` start tag closing an open `p`; `verify.py`
  generates the full set of implied end tags for `rb`, `rp`, `rt` and `rtc` start tags.

### Added
- `content.segments`, a `signals` block and the `security` block (all optional).
- Companion draft outlines: AECS-ANN-1 (annotations) and AECS-PROFILES-1 (consumer
  profiles, with `specs/profiles/registry.json`).
- Conformance fixtures for dates, References extraction, whole messages and the schema,
  plus a language-neutral driver contract (`specs/conformance/DRIVER.md`).

### Moved
- **AECS-SDK-1 is retired as a specification.** Its TypeScript SDK and Cloudflare material
  is now a non-normative guide at `guides/typescript-sdk-and-cloudflare.md`, and the old
  AECS-1 Appendix C is `guides/storage.md`. The confidence > 0.8 routing gate in the guide
  is replaced by a typed follow-up question.
- The 1.1 PDF is removed; a PDF is published with each stable release.

## Earlier unreleased: specs and docs

No package code changes.

### Added
- **Storage and indexing guidance.** New informative storage guidance (then AECS-1 Appendix C, now `guides/storage.md`) explains how to
  store `NormalizedEmail` objects so the common reads touch only small, indexed rows:
  - a hot message row (metadata plus bounded `forAI`), a warm body row (`text`, `clean`),
    cold object storage (`rawFull`, `html`, attachment bytes) and derived side tables
    (participants, references, thread summaries)
  - mailbox-scoped SHA-256 keys, a non-null sort key, and `thread.position` computed at read time
  - an index for each core read, idempotent writes, payload budgets, and deletion across tiers
- **`examples/storage/`**: a dependency-free mapper (`to-rows.mjs`) and schemas for
  SQLite / Cloudflare D1, PostgreSQL, MySQL, MongoDB and DynamoDB, plus a Cloudflare Email
  Worker that stores to D1 + R2 (+ optional Vectorize).
- **Storage guides on the docs site**, one per database.
- `test/storage.test.mjs` applies the SQLite / D1 schema, runs every named query against
  parsed mail, checks query plans for table scans, and checks that each docs page embeds
  its example file verbatim.

### Fixed
- **`toRows()` (`examples/storage/to-rows.mjs`) no longer crashes on valid AECS objects
  with omitted fields.** It assumed `metadata.bcc` and the other arrays, objects and
  `processing` fields were always present, so a conformant object without them threw, for
  example "email.metadata.bcc is not iterable". It now accepts any AECS-1-conformant object
  (only `messageId` and `threadId` are required), treats omitted and `null` fields the same,
  and throws a clear `TypeError` when a required field is missing. An omitted `rawFull` no
  longer produces a blob with an undefined body.
- **`emailToDecisionState()` / `decideEmail()`** had the same assumption about `to` and
  `attachments` and now accept omitted or `null` fields. The body falls back to
  `content.text` when `forAI` and `clean` are absent.

### Documentation
- The storage examples, docs overview and Cloudflare guide now state their status plainly:
  reference examples rather than a complete integration; the Worker has not been run in
  the Workers runtime; MySQL, MongoDB and DynamoDB are untested; the SDK storage helpers
  (`d1Store`, `getThread`, …) are still planned.

### Specification
- **AECS-1 1.1.1:** adds Appendix C (informative). No normative change.
- **AECS-SDK-1 0.5.0-draft:** §3.7 D1 storage now follows Appendix C, and the old
  one-row-per-message schema (with HTML inline) is replaced.

## 0.3.0 — 2026-10-05

Implements **AECS-1 1.1.0** and **AECS-SDK-1 0.4.0-draft**.

### Fixed
- **Cleanup no longer deletes the sender's reply.** `content.clean` and `content.forAI`
  used to keep only the text above the first quote marker, so bottom-posted and inline
  answers were lost. A body that opened with a quote came out empty. Authored lines are
  now always kept, with up to 3 quoted lines above each one as context (longer quotes
  are cut down, with a `> [N quoted lines omitted]` marker). Only quoted history after
  the sender's last line is removed.
- **Dividers are not quote boundaries.** A line of underscores on its own (common in
  newsletters) no longer cuts the rest of the email. It still starts history when an
  Outlook-style `From:`/`Sent:` header block follows it.
- **Signature removal is size-limited.** `-- `, `Sent from my …` and disclaimer markers
  only remove a short trailing block, so authored text after a lookalike is kept.
- **No more empty `clean` for non-empty mail.** If cleanup would leave nothing, `clean`
  falls back to `text` and `processing.cleanFallback` is `true`.
- **Forwarded content is kept.** A `From:`/`Date:` header block directly under a
  `---------- Forwarded message ---------` or `Begin forwarded message:` marker is the
  forwarded email, not reply history, so its body is no longer deleted.
- Attributions wrapped onto two lines (`On …, Alice Example` / `<alice@…> wrote:`) are
  now recognised.

### Changed
- **`content.raw` keeps quoted history**, as AECS-1 Appendix A and AECS-SDK-1 §4 always
  showed. It was quote-stripped before, which contradicted the spec's own example.
- **A custom `cleaner` receives the full `text`**, quotes included, and replaces both
  quote and signature removal. It used to receive quote-stripped text.
- `processing.specVersion` defaults to `"1.1"`.

### Added
- **Typed decision models** in `@mvrx/aecs/decisions` (AECS-SDK-1 §6.3): a
  `DecisionProvider` interface for "System One" models, which return typed answers
  (`noul`, `choice`, `score`) with probabilities instead of generated text.
  - `jevProvider` — TypeSafe Jev (`api.typesafe.ai/v1/systemone`, or OpenRouter).
  - `clefProvider` / `clefRestProvider` — Cloudflare Clef and Clef-flash on Workers AI,
    including image input.
  - `systemOneProvider` — any endpoint that speaks the System One format.
  - `textDecisionProvider` — answers the same typed questions with any text LLM. Use
    it for OpenAI until the Decisions API publishes a schema.
  - `decideEmail` / `emailToDecisionState` — build the model's `state` from a
    `NormalizedEmail`, keeping the `forAI` untrusted-content wrapper.
- Optional `processing.cleanFallback` in the type and the JSON Schema.
- Content-preservation conformance fixtures (`specs/conformance/content/`), checked by
  `verify.py` and run by `test/content.test.mjs`.

### Specification
- **AECS-1 1.1.0:** new §4.3.1 Content Preservation (what cleanup may and may not
  remove), §10 conformance points 8–9, guidance that `forAI` is lossy and that apps
  acting on the body should keep `text` as a fallback, and the `content.raw` fix.
  Implementations that keep only the text above the first quote marker were
  AECS-1.0-conformant and are not AECS-1.1-conformant.
- **AECS-SDK-1 0.4.0-draft:** new §6.3 Decision Models (typed answers).
- **AECS-SDK-1 0.3.1-draft:** §4 describes the default cleaner accurately (removes the
  incorrect "content is retained when confidence is low" claim) and §11.2 adds the
  fallback guidance.

## 0.2.0 and earlier

See the [git history](https://github.com/owenob1/aecs-1/commits/main).
