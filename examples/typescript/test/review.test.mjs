// Behaviour the reference checker (specs/conformance/verify.py) defines for hidden HTML,
// address fields, encoded words and non-field header lines, plus timing bounds on regular
// expressions that run over message text.
import assert from "node:assert/strict";
import test from "node:test";
import { deriveForAI, firstMailbox, parse, renderHtml, MAX_HTML_DEPTH } from "../dist/index.js";
import { hiddenByStyle, stripCssComments } from "../dist/html.js";
import { decodeEncodedWords, Warnings } from "../dist/mime.js";

const crlf = (lines) => lines.join("\r\n");

const withHeaders = (headers, body = "Body") =>
  crlf(["Message-ID: <m@example.com>", "Date: Mon, 29 Jun 2026 09:15:00 +0800", ...headers, "", body]);

const elapsed = (fn) => {
  const start = performance.now();
  const result = fn();
  return { result, ms: performance.now() - start };
};

// --- hidden HTML: CSS comments ------------------------------------------------------------

test("§4.3.3: CSS comments are removed before an inline style is matched", () => {
  assert.equal(stripCssComments("/**/display:none"), "display:none");
  assert.equal(stripCssComments("display:none/* x */"), "display:none");
  assert.equal(stripCssComments("display:none/* unterminated; color:red"), "display:none");
  assert.equal(stripCssComments("a/*1*/b/*2*/c"), "abc");
  for (const style of [
    "/**/display:none",
    "display:none/* x */",
    "display:none/* unterminated",
    "dis/**/play:none",
    "display/* a */:/* b */none",
    "DISPLAY : None",
    "display:none !important",
    "display:none!IMPORTANT/**/",
    "color:red;/* x */visibility:hidden",
    "font-size:0px",
    "opacity:0",
  ]) {
    assert.ok(hiddenByStyle(style), style);
  }
  for (const style of ["display:block", "/* display:none */", "/* display:none", "display:nonee", "x-display:none"]) {
    assert.ok(!hiddenByStyle(style), style);
  }
});

test("§4.3.3: text hidden behind a CSS comment never reaches text, clean or forAI", async () => {
  for (const style of ["/**/display:none", "display:none/* x */", "visibility:hidden/* open"]) {
    const html = `<p>Visible</p><span style="${style}">SECRET</span>`;
    assert.equal(renderHtml(html).text, "Visible", style);
    assert.ok(renderHtml(html).hidden, style);
    const email = await parse(
      withHeaders(["From: a@example.com", "Content-Type: text/html; charset=utf-8"], html),
    );
    for (const level of [email.content.text, email.content.clean, email.content.forAI]) {
      assert.ok(!level.includes("SECRET"), `${style}: ${level}`);
    }
    assert.ok(email.processing.warnings.includes("hidden-content"), style);
  }
});

test("§4.3.3: over-deep HTML adds body-truncated, not hidden-content", async () => {
  const html = `${"<div>".repeat(MAX_HTML_DEPTH + 10)}Deep text`;
  const rendered = renderHtml(html);
  assert.equal(rendered.truncated, true);
  assert.equal(rendered.hidden, false);
  const email = await parse(withHeaders(["From: a@example.com", "Content-Type: text/html"], `<p>Top</p>${html}`));
  assert.ok(email.processing.warnings.includes("body-truncated"));
  assert.ok(!email.processing.warnings.includes("hidden-content"));
  assert.equal(renderHtml("<div>shallow</div>").truncated, false);
});

// --- timing --------------------------------------------------------------------------------

test("400 KB of repeated [cid: is linear: forAI finishes in under one second", () => {
  const text = "[cid:".repeat(80_000); // 400,000 characters
  assert.equal(text.length, 400_000);
  const { result, ms } = elapsed(() => deriveForAI(text, 1_000_000));
  assert.ok(ms < 1_000, `took ${ms.toFixed(1)} ms`);
  assert.equal(result.forAI, text);
  // A placeholder still works next to the run.
  assert.equal(deriveForAI("a [cid:[cid:image001.png@x] b").forAI, "a [cid:[image: image001.png] b");
});

test("other patterns over message text stay linear on adversarial input", () => {
  const cases = [
    ["link text of slash runs", `<a href="https://example.com/">${"a/".repeat(100_000)}b</a>`, renderHtml],
    ["style of comment openers", `<p style="${"/*".repeat(100_000)}">x</p>`, renderHtml],
    ["style of separators", `<p style="${"; :".repeat(100_000)}">x</p>`, renderHtml],
    ["encoded-word openers", "=?".repeat(200_000), (value) => decodeEncodedWords(value)],
    ["encoded-word near misses", "=?utf-8?Q?".repeat(40_000), (value) => decodeEncodedWords(value)],
    ["address openers", "<".repeat(200_000), (value) => firstMailbox(value)],
    ["address quotes and comments", '"(<'.repeat(100_000), (value) => firstMailbox(value)],
  ];
  for (const [name, input, fn] of cases) {
    const { ms } = elapsed(() => fn(input));
    assert.ok(ms < 1_000, `${name}: took ${ms.toFixed(1)} ms`);
  }
});

// --- address fields ----------------------------------------------------------------------------

test("§4.2: groups, second colons, unclosed brackets and bracket trimming follow the entry rule", () => {
  const cases = [
    ["Team: a@example.com, b@example.com;", { name: null, email: "a@example.com" }],
    ["Team:;, b@example.org", { name: null, email: "b@example.org" }],
    ["x: y: z@example.com", { name: null, email: "z@example.com" }],
    ["A <a@example.com", null],
    ["A < a@example.com >", { name: "A", email: "a@example.com" }],
    ['"Doe; J" <j@example.com>; k@example.com', { name: "Doe; J", email: "j@example.com" }],
    ["(c; d) e@example.com", { name: null, email: "e@example.com" }],
    ["a@, a @example.com, c@example.com", { name: null, email: "c@example.com" }],
  ];
  for (const [value, expected] of cases) assert.deepEqual(firstMailbox(value), expected, value);
});

test("§4.2: To, Cc, Bcc, Reply-To and Sender use the same entry rule as From", async () => {
  const email = await parse(
    withHeaders([
      "From: a@example.com",
      "To: Team: a@example.com, b@example.com;, c@example.com",
      "Cc: a@, a @example.com, Dee < d@example.com >",
      "Bcc: x: y: z@example.com",
      "Reply-To: R <r@example.com, s@example.com",
      "Sender: MAILER-DAEMON, s@example.com",
    ]),
  );
  assert.deepEqual(email.metadata.to, [
    { name: null, email: "a@example.com" },
    { name: null, email: "b@example.com" },
    { name: null, email: "c@example.com" },
  ]);
  assert.deepEqual(email.metadata.cc, [{ name: "Dee", email: "d@example.com" }]);
  assert.deepEqual(email.metadata.bcc, [{ name: null, email: "z@example.com" }]);
  // An unclosed "<" holds no bracketed address, so the whole entry is read and is no mailbox.
  assert.deepEqual(email.metadata.replyTo, []);
  assert.deepEqual(email.metadata.sender, { name: null, email: "s@example.com" });
});

// --- encoded words -------------------------------------------------------------------------------

test("§4.2: each encoded word is decoded on its own; an invalid one stays literal", () => {
  const cases = [
    ["=?utf-8?Q?=ZZ?=", "=?utf-8?Q?=ZZ?=", false],
    ["=?utf-8?Q?=Z?=", "=?utf-8?Q?=Z?=", false],
    ["=?utf-8?Q?café?=", "=?utf-8?Q?café?=", false],
    ["=?utf-8?B?QQ?=", "=?utf-8?B?QQ?=", false],
    ["=?utf-8?B?QUJD=?=", "=?utf-8?B?QUJD=?=", false],
    ["=?utf-8?B?QU-D?=", "=?utf-8?B?QU-D?=", false],
    ["=?utf-8?B?w6k=?=", "é", false],
    ["=?utf-8?Q?=C3?= =?utf-8?Q?=A9?=", "��", true],
    ["=?utf-8?B?ww==?= =?utf-8?B?qQ==?=", "��", true],
    ["=?utf-8?Q?a?= =?utf-8?Q?b?=", "ab", false],
    ["x =?utf-8?Q?=ZZ?= =?utf-8?Q?ok?=", "x =?utf-8?Q?=ZZ?= ok", false],
    ["=?utf-8*en?Q?a?=", "a", false],
    // Only two of 0-9, A-F and a-f: no sign, no other decimal digits.
    ["=?utf-8?Q?=+4?=", "=?utf-8?Q?=+4?=", false],
    ["=?utf-8?Q?=+F?=", "=?utf-8?Q?=+F?=", false],
    ["=?utf-8?Q?=-1?=", "=?utf-8?Q?=-1?=", false],
    ["=?utf-8?Q?=٣٣?=", "=?utf-8?Q?=٣٣?=", false],
    ["=?utf-8?Q?=٤١?=", "=?utf-8?Q?=٤١?=", false],
    ["=?utf-8?Q?=4a=4A?=", "JJ", false],
    // An unknown charset is no charset: UTF-8, else windows-1252, with charset-fallback.
    ["=?x-unknown?Q?caf=C3=A9?=", "café", true],
    ["=?x-unknown?Q?caf=E9?=", "café", true],
  ];
  for (const [input, expected, fallback] of cases) {
    const warnings = new Warnings();
    assert.equal(decodeEncodedWords(input, warnings), expected, input);
    assert.equal(warnings.has("charset-fallback"), fallback, input);
  }
});

test("§4.2: a subject split across encoded words is never joined before decoding", async () => {
  const email = await parse(withHeaders(["From: a@example.com", "Subject: =?utf-8?Q?=C3?= =?utf-8?Q?=A9?="]));
  assert.equal(email.metadata.subject, "��");
  assert.ok(email.processing.warnings.includes("charset-fallback"));
});

// --- non-field header lines ----------------------------------------------------------------------

test("§4.2: a header line that is neither a field nor a continuation is skipped", async () => {
  const email = await parse(
    crlf(["From: a@example.com", "garbage", "Message-ID: <a@example.com>", "Subject: Kept", "", "Body"]),
  );
  assert.equal(email.messageId, "a@example.com");
  assert.equal(email.metadata.subject, "Kept");
  assert.equal(email.content.text, "Body");
  // A continuation after a skipped line continues the last field.
  const folded = await parse(crlf(["Subject: One", "garbage", " two", "Message-ID: <b@example.com>", "", "Body"]));
  assert.equal(folded.metadata.subject, "One two");
  assert.equal(folded.messageId, "b@example.com");
});

test("§4.2: a whitespace-led first line with a colon starts a field; without one it is skipped", async () => {
  const led = await parse(crlf([" Message-ID: <c@example.com>", "From: a@example.com", "", "Body"]));
  assert.equal(led.messageId, "c@example.com");
  assert.deepEqual(led.metadata.from, { name: null, email: "a@example.com" });
  const skipped = await parse(crlf([" stray text", "Message-ID: <d@example.com>", "", "Body"]));
  assert.equal(skipped.messageId, "d@example.com");
  assert.equal(skipped.content.text, "Body");
});
