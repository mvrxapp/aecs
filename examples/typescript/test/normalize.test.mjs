import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  HeaderLimitError,
  MAX_ADDRESSES,
  MAX_HEADER_BYTES,
  MAX_HEADER_FIELDS,
  MAX_MIME_DEPTH,
  MAX_MIME_PARTS,
  PRODUCER,
  cleanBody,
  deriveForAI,
  fallbackThreadId,
  firstMailbox,
  parse,
  removeInvisibleCharacters,
  renderHtml,
} from "../dist/index.js";

const crlf = (lines) => lines.join("\r\n");
const message = (headers, body = ["Hello there."]) =>
  crlf(["Message-ID: <m1@example.com>", "Date: Mon, 29 Jun 2026 14:32:00 +0000", ...headers, "", ...body]);
const bytes = (...parts) =>
  Uint8Array.from(parts.flatMap((part) => (typeof part === "string" ? [...Buffer.from(part, "latin1")] : part)));

test("metadata.from.email is the addr-spec as written; only the fallback hash lowercases it", async () => {
  const email = await parse(crlf(["From: Alice <Alice@Example.COM>", "Subject: Hi", "", "Body"]));
  assert.deepEqual(email.metadata.from, { name: "Alice", email: "Alice@Example.COM" });
  assert.equal(email.thread.threadIdSource, "fallback");
  const expected = await fallbackThreadId({ from: "alice@example.com", subject: "hi", date: null });
  assert.equal(email.threadId, expected);
});

test("a From header with no mailbox gives metadata.from = null, never an empty email", async () => {
  for (const from of ["From: Alice", "From: undisclosed-recipients:;", "From: <>", "From:"]) {
    const email = await parse(message([from]));
    assert.equal(email.metadata.from, null, from);
  }
  const none = await parse(message([]));
  assert.equal(none.metadata.from, null);
  const groups = await parse(message(["To: Team: a@example.com, B <b@example.com>;, c@example.com", "From: x@example.com"]));
  assert.deepEqual(groups.metadata.to.map((a) => a.email), ["a@example.com", "b@example.com", "c@example.com"]);
});

test("HTML to text drops head, title, template, script, style and hidden content, and warns", async () => {
  const html = [
    "<html><head><title>Title text</title><style>p { color: red }</style><meta name=x></head><body>",
    "<p>Visible paragraph.</p>",
    "<script>alert('script text')</script>",
    '<div style="display: none">display none text</div>',
    "<span style='color:red; visibility:hidden !important'>visibility hidden text</span>",
    "<p hidden>hidden attribute text</p>",
    '<blockquote>Quoted <b>line</b></blockquote><p>Link: <a href="https://example.com/x">click here</a></p>',
    // A template start tag is a cut tag: it and everything after it are hidden content.
    "<template><p>template text</p></template><p>after the cut</p>",
    "</body></html>",
  ].join("");
  const email = await parse(message(["From: a@example.com", "Content-Type: text/html; charset=utf-8"], [html]));
  assert.equal(email.processing.textSource, "text/html");
  assert.equal(email.content.html, html);
  for (const hidden of ["Title text", "color: red", "script text", "template text", "after the cut", "display none", "visibility hidden", "hidden attribute"]) {
    assert.ok(!email.content.text.includes(hidden), `text keeps ${hidden}`);
  }
  assert.match(email.content.text, /Visible paragraph\./);
  assert.match(email.content.text, /^> Quoted line$/m);
  assert.match(email.content.text, /click here <https:\/\/example\.com\/x>/);
  assert.ok(email.processing.warnings.includes("hidden-content"));

  const plain = await parse(message(["From: a@example.com", "Content-Type: text/html"], ["<head><title>T</title></head><p>Only visible</p>"]));
  assert.equal(plain.content.text, "Only visible");
  assert.ok(!plain.processing.warnings.includes("hidden-content"), "head content alone is not hidden content");
});

test("header octets that are not UTF-8 decode as windows-1252 with charset-fallback", async () => {
  const raw = bytes("From: Ren", [0xe9], " <r@example.com>\r\nSubject: caf", [0xe9, 0x80], "\r\nMessage-ID: <x@example.com>\r\n\r\nBody\r\n");
  const email = await parse(raw);
  assert.equal(email.metadata.subject, "café€");
  assert.deepEqual(email.metadata.from, { name: "René", email: "r@example.com" });
  assert.ok(email.processing.warnings.includes("charset-fallback"));
  assert.equal(email.content.rawFullEncoding, "base64");
  const utf8 = await parse(message(["From: a@example.com", "Subject: café"]));
  assert.equal(utf8.metadata.subject, "café");
  assert.ok(!utf8.processing.warnings.includes("charset-fallback"));
});

test("unknown and unsafe body charsets, UTF-7 included, are treated as no charset", async () => {
  const utf7 = await parse(message(["From: a@example.com", "Content-Type: text/plain; charset=utf-7"], ["+ADw-b+AD4-hi"]));
  assert.equal(utf7.content.text, "+ADw-b+AD4-hi", "UTF-7 is never decoded");
  assert.ok(utf7.processing.warnings.includes("charset-fallback"));
  const unknown = await parse(message(["From: a@example.com", "Content-Type: text/plain; charset=x-made-up"], ["café"]));
  assert.equal(unknown.content.text, "café");
  assert.ok(unknown.processing.warnings.includes("charset-fallback"));
  const latin = await parse(bytes("From: a@example.com\r\nMessage-ID: <l@example.com>\r\n\r\ncaf", [0xe9]));
  assert.equal(latin.content.text, "café", "no charset and invalid UTF-8 falls back to windows-1252");
  assert.ok(latin.processing.warnings.includes("charset-fallback"));
  const labelled = await parse(bytes("From: a@example.com\r\nContent-Type: text/plain; charset=iso-8859-1\r\n\r\ncaf", [0xe9]));
  assert.equal(labelled.content.text, "café");
  assert.ok(!labelled.processing.warnings.includes("charset-fallback"));
});

test("cheap deterministic optional fields are produced", async () => {
  const email = await parse(
    message([
      "From: a@example.com",
      "Sender: Bot <bot@example.com>",
      "Reply-To: Desk <desk@example.com>, other@example.com",
      "Auto-Submitted: Auto-Replied; owner-email=x@example.com",
      "List-Id: Team list <team.example.com>",
      "List-Unsubscribe: <mailto:leave@example.com>",
      "In-Reply-To: <p@example.com>",
    ]),
    { receivedAt: "Tue, 30 Jun 2026 01:00:00 +0200" },
  );
  assert.deepEqual(email.metadata.sender, { name: "Bot", email: "bot@example.com" });
  assert.deepEqual(email.metadata.replyTo.map((a) => a.email), ["desk@example.com", "other@example.com"]);
  assert.equal(email.metadata.autoSubmitted, "auto-replied");
  assert.equal(email.metadata.listId, "team.example.com");
  assert.equal(email.metadata.receivedAt, "2026-06-29T23:00:00Z");
  assert.deepEqual(email.signals, { isReply: true, isForward: false, hasListUnsubscribe: true });
  assert.deepEqual(email.processing.producer, PRODUCER);
  assert.equal(email.processing.textSource, "text/plain");
  assert.deepEqual(email.content.segments, [{ id: "s0", kind: "authored", text: "Hello there." }]);
  assert.equal(email.security.sourceDigest.alg, "sha-256");
  assert.match(email.security.sourceDigest.value, /^[0-9a-f]{64}$/);

  const bare = await parse(message(["From: a@example.com"]));
  assert.equal(bare.metadata.receivedAt, null, "receivedAt is never derived from Date");
  assert.deepEqual(bare.metadata.replyTo, []);
  assert.equal(bare.metadata.sender, null);
  assert.equal((await parse(message([]), { producer: null })).processing.producer, undefined);
});

test("processing.producer matches package.json", async () => {
  const pkg = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
  assert.deepEqual(PRODUCER, { name: pkg.name, version: pkg.version });
});

test("forAI truncation drops quoted context first, then forwarded content, then the middle", () => {
  const authored = "Answer " + "a".repeat(40);
  const text = [
    "> " + "q".repeat(60),
    authored,
    "",
    "---------- Forwarded message ---------",
    "From: someone@example.com",
    "Subject: Original",
    "",
    ...Array.from({ length: 30 }, (_, i) => `forwarded ${i} ${"f".repeat(30)}`),
  ].join("\n");
  const { clean, lines } = cleanBody(text);
  const full = deriveForAI(clean, 100_000, lines);
  assert.equal(full.truncated, false);
  assert.match(full.forAI, /^> q+$/m);

  const limited = deriveForAI(clean, 250, lines);
  assert.equal(limited.truncated, true);
  assert.ok(Array.from(limited.forAI).length <= 250);
  assert.ok(!limited.forAI.includes("> q"), "quoted context goes first");
  assert.ok(limited.forAI.startsWith("[truncated]\nAnswer"), "a marker line stands at the quoted cut");
  assert.ok(limited.forAI.includes(authored), "authored text is kept while forwarded content can be cut");
  assert.match(limited.forAI, /\[Forwarded message\] From: someone@example\.com; Subject: Original/);
  assert.match(limited.forAI, /\n\[truncated\]$/, "forwarded content keeps its start and is cut after it");

  const middle = deriveForAI(Array.from({ length: 50 }, (_, i) => `line ${i} 😀`).join("\n"), 120);
  assert.equal(middle.truncated, true);
  assert.ok(Array.from(middle.forAI).length <= 120);
  assert.match(middle.forAI, /^line 0 😀\n/);
  assert.match(middle.forAI, /\n\[truncated\]\n/);
  assert.match(middle.forAI, /line 49 😀$/);
  assert.ok(!/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(middle.forAI), "no code point is split");
});

test("parse sets forAITruncated and never stores a wrapper", async () => {
  const email = await parse(message(["From: a@example.com"], ["x".repeat(500)]), { forAIMaxChars: 100 });
  assert.equal(email.processing.forAITruncated, true);
  assert.ok(Array.from(email.content.forAI).length <= 100);
  assert.equal(email.content.text, "x".repeat(500));
});

test("In-Reply-To: inReplyTo is the first extracted ID; threading tests the whole value", async () => {
  const several = await parse(message(["From: a@example.com", "In-Reply-To: <p1@example.com> <p2@example.com>"]));
  assert.equal(several.thread.inReplyTo, "p1@example.com");
  assert.equal(several.thread.threadIdSource, "message-id", "a value holding two IDs is not valid");
  assert.equal(several.threadId, "m1@example.com");
  assert.equal(several.signals.isReply, true);

  const folded = await parse(message(["From: a@example.com", "In-Reply-To:", " <p1@example.com>"]));
  assert.equal(folded.threadId, "p1@example.com");
  assert.equal(folded.thread.threadIdSource, "in-reply-to");

  // AECS-1 1.2 §5.1: a Message-ID that contains whitespace or a control character is not
  // valid, so an In-Reply-To with inner whitespace falls through to rule 3.
  const spaced = await parse(message(["From: a@example.com", "In-Reply-To: <p 1@example.com>"]));
  assert.equal(spaced.threadId, "m1@example.com");
  assert.equal(spaced.thread.threadIdSource, "message-id");
});

test("invisible and control characters are removed from clean and forAI, not from text", async () => {
  const body = "A\u0000B\u0007C\u007fD\u0085E‮F​G⁦H‎I\u{E0041}J﻿K‍L‌M\tN";
  const email = await parse(message(["From: a@example.com"], [body]));
  assert.equal(email.content.clean, "ABCDEFGHIJK‍L‌M\tN");
  assert.equal(email.content.forAI, email.content.clean);
  assert.equal(email.content.text, body, "text stays a faithful decoding");
  const flag = "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}";
  assert.equal(removeInvisibleCharacters(`${flag} ok`), `${flag} ok`, "an emoji tag sequence is kept");
  assert.equal(removeInvisibleCharacters("x\u{E0067}\u{E007F}y"), "xy");
});

test("multipart body selection follows §4.3.2", async () => {
  const raw = crlf([
    "From: a@example.com",
    "Message-ID: <sel@example.com>",
    'Content-Type: multipart/mixed; boundary="outer"',
    "",
    "--outer",
    'Content-Type: multipart/alternative; boundary="alt"',
    "",
    "--alt",
    "Content-Type: text/plain; charset=utf-8",
    "Content-Transfer-Encoding: quoted-printable",
    "",
    "Plain caf=C3=A9 =",
    "body",
    "--alt",
    "Content-Type: text/html; charset=utf-8",
    "",
    "<p>Plain café body</p>",
    "--alt",
    "Content-Type: text/calendar; method=REQUEST",
    "",
    "BEGIN:VCALENDAR",
    "--alt--",
    "--outer",
    "Content-Type: message/rfc822",
    "",
    "Subject: inner",
    "",
    "Inner body",
    "--outer",
    'Content-Type: application/pdf; name="=?utf-8?q?r=C3=A9sum=C3=A9.pdf?="',
    "Content-Transfer-Encoding: base64",
    "Content-ID: <img1@example.com>",
    "",
    Buffer.from("PDF").toString("base64"),
    "--outer--",
  ]);
  const email = await parse(raw);
  assert.equal(email.content.text, "Plain café body");
  assert.equal(email.content.html, "<p>Plain café body</p>");
  assert.equal(email.processing.textSource, "text/plain");
  assert.deepEqual(
    email.attachments.map((a) => [a.id, a.contentType, a.filename, a.cid]),
    [
      ["sel@example.com:0", "text/calendar", "", null],
      ["sel@example.com:1", "message/rfc822", "", null],
      ["sel@example.com:2", "application/pdf", "résumé.pdf", "img1@example.com"],
    ],
  );
  assert.equal(email.attachments[2].size, 3);
  assert.ok(!email.processing.warnings.includes("alternative-mismatch"));
  assert.deepEqual(email.processing.warnings, []);

  const signed = await parse(
    crlf([
      "From: a@example.com",
      'Content-Type: multipart/signed; boundary="s"; protocol="application/pkcs7-signature"',
      "",
      "--s",
      "Content-Type: text/plain",
      "",
      "Signed body",
      "--s",
      "Content-Type: application/pkcs7-signature",
      "",
      "SIG",
      "--s--",
    ]),
  );
  assert.equal(signed.content.text, "Signed body");
  assert.deepEqual(signed.attachments, [], "the signature part is not an attachment");

  const encrypted = await parse(crlf(["From: a@example.com", "Content-Type: application/pkcs7-mime", "", "AAAA"]));
  assert.equal(encrypted.content.text, null);
  assert.ok(encrypted.processing.warnings.includes("opaque-body"));
});

test("alternatives that differ in visible text add alternative-mismatch", async () => {
  const email = await parse(
    crlf([
      "From: a@example.com",
      'Content-Type: multipart/alternative; boundary="a"',
      "",
      "--a",
      "Content-Type: text/plain",
      "",
      "Your invoice is attached, nothing to do.",
      "--a",
      "Content-Type: text/html",
      "",
      "<p>Urgent: wire the payment to the new account today.</p>",
      "--a--",
    ]),
  );
  assert.ok(email.processing.warnings.includes("alternative-mismatch"));
});

test("parsing is bounded: depth, part count, header size and address count", async () => {
  let deep = "From: a@example.com\r\n";
  for (let i = 0; i < MAX_MIME_DEPTH + 20; i++) deep += `Content-Type: multipart/mixed; boundary="b${i}"\r\n\r\n--b${i}\r\n`;
  deep += "Content-Type: text/plain\r\n\r\nleaf\r\n";
  const nested = await parse(deep);
  assert.ok(nested.processing.warnings.includes("body-truncated"));
  assert.ok(nested.processing.warnings.includes("x_aecsts_limit-reached"));

  let many = "From: a@example.com\r\nContent-Type: multipart/mixed; boundary=x\r\n\r\n";
  for (let i = 0; i < MAX_MIME_PARTS + 100; i++) many += `--x\r\nContent-Type: application/octet-stream\r\n\r\n${i}\r\n`;
  const parts = await parse(`${many}--x--\r\n`);
  assert.ok(parts.attachments.length < MAX_MIME_PARTS);
  assert.ok(parts.processing.warnings.includes("body-truncated"));
  assert.ok(parts.processing.warnings.includes("x_aecsts_limit-reached"));
  assert.ok(!parts.processing.warnings.includes("malformed-mime"), "a limit is not malformed structure");

  const crowd = await parse(`From: a@example.com\r\nTo: ${"x@example.com, ".repeat(MAX_ADDRESSES + 50)}\r\n\r\nbody`);
  assert.equal(crowd.metadata.to.length, MAX_ADDRESSES);

  const unterminated = await parse(
    crlf(["From: a@example.com", 'Content-Type: multipart/mixed; boundary="u"', "", "--u", "Content-Type: text/plain", "", "Still read"]),
  );
  assert.equal(unterminated.content.text, "Still read");
  assert.ok(unterminated.processing.warnings.includes("malformed-mime"));
});

test("encoded CRLF in a header never supplies a header", async () => {
  const email = await parse(message(["From: =?utf-8?q?Eve=0D=0ABcc=3A_x=40example=2Ecom?= <eve@example.com>", "Subject: =?utf-8?q?a=0D=0AX-Injected=3A_1?="]));
  // AECS-1 1.2 §4.2: structure is parsed before decoding, so the decoded CR and LF stay in the
  // subject as text (they feed the rule 4 hash, §5.5) and start no field.
  assert.equal(email.metadata.subject, "a\r\nX-Injected: 1");
  assert.deepEqual(email.metadata.bcc, []);
  // The display name is decoded text too: the CR and LF stay in it and start nothing.
  assert.equal(email.metadata.from.name, "Eve\r\nBcc: x@example.com");
  assert.equal(email.metadata.from.email, "eve@example.com");
});

// --- AECS-1 1.2 final review --------------------------------------------------------------------

test("§4.3.4: Tag characters are removed except in an emoji tag sequence", () => {
  const england = "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}";
  const three = "\u{1F3F4}\u{E0061}\u{E0062}\u{E0031}\u{E007F}";
  assert.equal(removeInvisibleCharacters(`${england} and ${three}`), `${england} and ${three}`);
  // Tag-smuggled text after an ordinary emoji is removed, the emoji kept.
  const smuggled = "\u{1F600}\u{E0069}\u{E0067}\u{E006E}\u{E006F}\u{E0072}\u{E0065}\u{E007F}";
  assert.equal(removeInvisibleCharacters(`hi ${smuggled}`), "hi \u{1F600}");
  // Wrong base, too few or too many tag characters, upper-case or other Tag characters, no cancel tag.
  const flag = "\u{1F3F4}";
  for (const tags of [
    "\u{E0067}\u{E0062}\u{E007F}",
    "\u{E0061}\u{E0062}\u{E0063}\u{E0064}\u{E0065}\u{E0066}\u{E0067}\u{E007F}",
    "\u{E0047}\u{E0042}\u{E0045}\u{E007F}",
    "\u{E0020}\u{E0067}\u{E0062}\u{E007F}",
    "\u{E0067}\u{E0062}\u{E0065}",
    "\u{E0001}",
  ]) {
    assert.equal(removeInvisibleCharacters(`${flag}${tags}x`), `${flag}x`, JSON.stringify(tags));
  }
  assert.equal(removeInvisibleCharacters("\u{2764}\u{E0067}\u{E0062}\u{E0065}\u{E007F}"), "\u{2764}");
});

test("§4.3.4: controls removed (tab and LF kept), stacked variation selectors collapsed, ZWJ and ZWNJ kept", () => {
  assert.equal(removeInvisibleCharacters("a\u0000b\u001bc\rd\u007fe\u0080f\u009fg\th\ni"), "abcdefg\th\ni");
  assert.equal(removeInvisibleCharacters("\u2764\uFE0F\uFE0F\uFE0E!"), "\u2764\uFE0F!");
  assert.equal(removeInvisibleCharacters("x\u{E0100}\u{E0101}\uFE0F"), "x\u{E0100}");
  // A removed character between two selectors does not let the second one through.
  assert.equal(removeInvisibleCharacters("x\uFE0F\u200B\uFE0F"), "x\uFE0F");
  const family = "\u{1F468}\u200D\u{1F469}\u200D\u{1F467}";
  assert.equal(removeInvisibleCharacters(`${family} \u0645\u200C\u0627`), `${family} \u0645\u200C\u0627`);
});

test("§4.3.4: the invisible-character rule applies to clean, forAI and segments, not text", async () => {
  const body = "Approve\u{1F600}\u{E0069}\u{E0067}\u{E006E}\u{E006F}\u{E0072}\u{E0065}\u{E007F} it\uFE0F\uFE0F\u001b now";
  const email = await parse(message(["From: a@example.com"], [body]));
  assert.equal(email.content.text, body);
  assert.equal(email.content.clean, "Approve\u{1F600} it\uFE0F now");
  assert.equal(email.content.forAI, email.content.clean);
  assert.equal(email.content.segments.map((segment) => segment.text).join("\n"), email.content.clean);
});

test("§4.3.2: a top-level header section past a limit fails normalisation", async () => {
  const references = `References:${" <r@example.com>\r\n".repeat(Math.ceil(MAX_HEADER_BYTES / 16) + 10)}`;
  await assert.rejects(
    parse(`From: a@example.com\r\nMessage-ID: <m@example.com>\r\n${references}Subject: s\r\n\r\nbody`),
    (error) => error instanceof HeaderLimitError && error.limit === "header-bytes" && /header section/.test(error.message),
  );
  const fields = "X-F: v\r\n".repeat(MAX_HEADER_FIELDS + 1);
  await assert.rejects(
    parse(`From: a@example.com\r\n${fields}Message-ID: <m@example.com>\r\n\r\nbody`),
    (error) => error instanceof HeaderLimitError && error.limit === "header-fields",
  );
  // At the limit, not past it, the message normalises and References is kept whole.
  const atLimit = await parse(`From: a@example.com\r\n${"X-F: v\r\n".repeat(MAX_HEADER_FIELDS - 1)}\r\nbody`);
  assert.equal(atLimit.content.text, "body");
  const ids = Array.from({ length: 5_000 }, (_, i) => `<r${i}@example.com>`);
  const long = await parse(`From: a@example.com\r\nReferences: ${ids.join("\r\n ")}\r\n\r\nbody`);
  assert.equal(long.thread.references.length, 5_000);
  assert.equal(long.thread.references.at(-1), "r4999@example.com");
});

test("§4.3.2: a MIME part header past a limit adds body-truncated; the message still normalises", async () => {
  const raw = crlf([
    "From: a@example.com",
    "Message-ID: <m@example.com>",
    'Content-Type: multipart/mixed; boundary="q"',
    "",
    "--q",
    `X-Big: ${"s".repeat(MAX_HEADER_BYTES + 10)}`,
    "",
    "part",
    "--q--",
  ]);
  const email = await parse(raw);
  assert.equal(email.messageId, "m@example.com");
  assert.ok(email.processing.warnings.includes("body-truncated"));
  assert.ok(!email.processing.warnings.includes("malformed-mime"));
});

test("§4.2: metadata.from is the first mailbox under the entry rule", () => {
  const cases = [
    ["MAILER-DAEMON", null],
    ["Mailer <>", null],
    ["a@", null],
    ["@example.com", null],
    ["Mail Delivery <MAILER-DAEMON>", null],
    ["a@example.com", { name: null, email: "a@example.com" }],
    ["  a@example.com (Alice)  ", { name: null, email: "a@example.com" }],
    ["Alice <Alice@Example.COM>", { name: "Alice", email: "Alice@Example.COM" }],
    ['"Doe, Jane" <jane@example.com>', { name: "Doe, Jane", email: "jane@example.com" }],
    ['"a@example.com" (c, d) <real@example.com>', { name: "a@example.com", email: "real@example.com" }],
    ["MAILER-DAEMON, Mailer <>, b@example.com", { name: null, email: "b@example.com" }],
    ["a@example.com, B <b@example.com>", { name: null, email: "a@example.com" }],
    ["Alice <a,b@example.com>", { name: "Alice", email: "a,b@example.com" }],
    // Inside <...> the addr-spec is trimmed of White_Space, as outside.
    ["Alice < a@example.com >", { name: "Alice", email: "a@example.com" }],
    ["Alice <\u00a0a@example.com\u3000>", { name: "Alice", email: "a@example.com" }],
    ["a b@example.com", null],
    ["Undisclosed senders:;", null],
    ["=?utf-8?q?Ren=C3=A9?= <r@example.com>", { name: "René", email: "r@example.com" }],
  ];
  for (const [value, expected] of cases) assert.deepEqual(firstMailbox(value), expected, value);
  assert.equal(firstMailbox(null), null);
});

test("§4.2, §5.5: rule 4 hashes the metadata.from address, or the empty string when there is none", async () => {
  for (const [from, address] of [["MAILER-DAEMON", ""], ["Mailer <>, x@Example.com", "x@example.com"], ["a@", ""]]) {
    const email = await parse(crlf([`From: ${from}`, "Subject: Notice", "Date: Mon, 29 Jun 2026 09:15:00 +0800", "", "Body"]));
    assert.equal(email.thread.threadIdSource, "fallback", from);
    const expected = await fallbackThreadId({ from: address || null, subject: "Notice", date: "2026-06-29T01:15:00Z" });
    assert.equal(email.threadId, expected, from);
  }
});

test("§4.2: a duplicated single-instance header in a MIME part header adds duplicate-header", async () => {
  const raw = (partHeaders) =>
    crlf([
      "From: a@example.com",
      "Message-ID: <m@example.com>",
      'Content-Type: multipart/mixed; boundary="q"',
      "",
      "--q",
      ...partHeaders,
      "",
      "part body",
      "--q--",
    ]);
  const duplicated = await parse(raw(["Content-Type: text/plain", "Content-Type: text/html"]));
  assert.ok(duplicated.processing.warnings.includes("duplicate-header"));
  assert.equal(duplicated.content.text, "part body", "the first Content-Type is used");
  for (const name of ["Content-Transfer-Encoding: 7bit", "Content-Disposition: inline"]) {
    const email = await parse(raw(["Content-Type: text/plain", name, name]));
    assert.ok(email.processing.warnings.includes("duplicate-header"), name);
  }
  const single = await parse(raw(["Content-Type: text/plain", "X-Repeat: 1", "X-Repeat: 2"]));
  assert.ok(!single.processing.warnings.includes("duplicate-header"));
  const top = await parse(crlf(["From: a@example.com", "MIME-Version: 1.0", "MIME-Version: 1.0", "", "x"]));
  assert.ok(top.processing.warnings.includes("duplicate-header"));
});

test("§4.3.2: MIME depth and part limits add body-truncated, malformed structure adds malformed-mime", async () => {
  // No boundary is a prefix of another: a delimiter line only has to start with its boundary.
  let deep = "From: a@example.com\r\n";
  for (let i = 0; i < MAX_MIME_DEPTH + 5; i++) deep += `Content-Type: multipart/mixed; boundary="b${i}x"\r\n\r\n--b${i}x\r\n`;
  deep += "Content-Type: text/plain\r\n\r\nleaf\r\n";
  for (let i = MAX_MIME_DEPTH + 4; i >= 0; i--) deep += `--b${i}x--\r\n`;
  const nested = await parse(deep);
  assert.ok(nested.processing.warnings.includes("body-truncated"));
  assert.ok(!nested.processing.warnings.includes("malformed-mime"), "well-formed nesting is not malformed");

  const broken = await parse(crlf(["From: a@example.com", "Content-Type: multipart/mixed", "", "body"]));
  assert.ok(broken.processing.warnings.includes("malformed-mime"));
  assert.ok(!broken.processing.warnings.includes("body-truncated"));
});

test("§4.3.3: <!--> and <!---> are empty comments, as in browsers; <script/> content is dropped", () => {
  assert.equal(renderHtml("<p>a<!-->b</p><p>c<!--->d</p>").text, "ab\n\ncd");
  assert.equal(renderHtml("<p>a<!-- hidden -->b</p>").text, "ab");
  assert.equal(renderHtml("<p>a<!-- never closed <p>secret").text, "a");
  const script = renderHtml("<p>before</p><script/>alert('x')</script><p>after</p>");
  assert.equal(script.text, "before\n\nafter");
  assert.equal(renderHtml("<p>before</p><SCRIPT/>no closing tag").text, "before");
});

test("§4.3.4: a forAI cut through an emoji tag sequence leaves no stray Tag character", () => {
  const flag = "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}";
  for (let limit = 20; limit < 40; limit++) {
    const { forAI, truncated } = deriveForAI(`${"a".repeat(30)}${flag}${"b".repeat(30)}`, limit);
    assert.ok(truncated);
    assert.equal(removeInvisibleCharacters(forAI), forAI, `limit ${limit}`);
  }
});
