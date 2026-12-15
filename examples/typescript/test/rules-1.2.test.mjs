// AECS-1 1.2 rules as the reference checker (specs/conformance/verify.py) reads them: header
// lines, encoded words, charset labels and byte order marks, multipart edges, dates, the
// invisible-character rule and hidden HTML under WHATWG tree construction. Each review
// reproducer is a case here.
import assert from "node:assert/strict";
import test from "node:test";
import {
  MAX_HTML_ATTRIBUTES,
  MAX_HTML_DEPTH,
  cleanBody,
  normalizeDate,
  parse,
  removeInvisibleCharacters,
  renderHtml,
} from "../dist/index.js";
import { decodeBytes, encodingForLabel } from "../dist/charsets.js";
import { hiddenByStyle } from "../dist/html.js";
import { decodeEncodedWords, Warnings } from "../dist/mime.js";

const crlf = (lines) => lines.join("\r\n");
const bytes = (...parts) =>
  Uint8Array.from(parts.flatMap((part) => (typeof part === "string" ? [...Buffer.from(part, "utf8")] : part)));
const DATE = "Date: Mon, 29 Jun 2026 10:00:00 +0000";

// --- header lines ----------------------------------------------------------------------------

test("a first header line starting 'From ' is an ordinary line: a field when it holds a colon", async () => {
  const email = await parse(crlf(["From : sam@example.com", "Subject: s", DATE, "", "body"]));
  assert.deepEqual(email.metadata.from, { name: null, email: "sam@example.com" });
  assert.ok(!email.processing.warnings.includes("malformed-mime"));
});

test("a colon-less mbox 'From ' line is skipped with malformed-mime", async () => {
  const email = await parse(crlf(["From sam@example.com Mon Jun 29 2026", "From: sam@example.com", DATE, "", "body"]));
  assert.deepEqual(email.metadata.from, { name: null, email: "sam@example.com" });
  assert.ok(email.processing.warnings.includes("malformed-mime"));
});

test("one CR at the end of the message belongs to the last line ending", async () => {
  const email = await parse("From: sam@example.com\r\nSubject: s\r");
  assert.equal(email.metadata.subject, "s");
});

test("a header value is decoded after the BOM rule: a leading UTF-8 BOM is removed", async () => {
  const email = await parse(bytes("From: sam@example.com\r\nSubject:", [0xef, 0xbb, 0xbf], "x\r\n\r\nbody"));
  assert.equal(email.metadata.subject, "x");
  const spaced = await parse(bytes("From: sam@example.com\r\nSubject: ", [0xef, 0xbb, 0xbf], "x\r\n\r\nbody"));
  assert.equal(spaced.metadata.subject, "﻿x", "after a space the BOM is not at the start of the value");
});

test("a MIME part header skips a non-field line and keeps reading fields", async () => {
  const email = await parse(
    crlf([
      "From: sam@example.com",
      "Content-Type: multipart/mixed; boundary=b",
      "",
      "--b",
      "Content-Type: text/html",
      "This line has no colon",
      "",
      "<p hidden>HIDDEN-PART</p><p>Shown</p>",
      "--b--",
    ]),
  );
  assert.equal(email.content.text, "Shown");
  assert.ok(email.processing.warnings.includes("malformed-mime"));
  assert.ok(email.processing.warnings.includes("hidden-content"));
});

// --- encoded words ---------------------------------------------------------------------------

test("a Q escape is two ASCII hex digits, or the word stays literal", async () => {
  for (const subject of ["=?utf-8?Q?=+F?=", "=?utf-8?Q?=٤١?="]) {
    const email = await parse(crlf(["From: sam@example.com", `Subject: ${subject}`, DATE, "", "body"]));
    assert.equal(email.metadata.subject, subject);
  }
});

test("an encoded word needs a non-empty charset; a BOM in its octets is removed", () => {
  const warnings = new Warnings();
  assert.equal(decodeEncodedWords("=??Q?abc?=", warnings), "=??Q?abc?=");
  assert.equal(decodeEncodedWords("=?UTF-8?Q?=EF=BB=BFx?=", warnings), "x");
  assert.equal(decodeEncodedWords("=?iso-8859-1?Q?=EF=BB=BFx?=", warnings), "x", "the BOM decides the encoding");
  assert.equal(warnings.has("charset-fallback"), false);
});

test("the subject is trimmed before decoding, not after", async () => {
  const email = await parse(crlf(["From: sam@example.com", "Subject:  =?utf-8?Q?_Status_?= ", DATE, "", "body"]));
  assert.equal(email.metadata.subject, " Status ");
});

test("a display name alone can add charset-fallback", async () => {
  for (const from of ["=?x-unknown?Q?=E9?= <sam@example.com>", "=?utf-8?Q?=C3?= =?utf-8?Q?=A9?= <sam@example.com>"]) {
    const email = await parse(crlf([`From: ${from}`, "Message-ID: <m@example.com>", DATE, "", "body"]));
    assert.ok(email.processing.warnings.includes("charset-fallback"), from);
  }
});

// --- charset labels and decoding -------------------------------------------------------------

test("labels resolve only through the WHATWG table: trimmed, ASCII-lowercased", () => {
  assert.deepEqual(encodingForLabel(" ISO-8859-8-I\t"), { name: "ISO-8859-8-I", ignored: false });
  assert.deepEqual(encodingForLabel("x-mac-roman"), { name: "macintosh", ignored: false });
  assert.deepEqual(encodingForLabel("koi8-ru"), { name: "KOI8-U", ignored: false });
  for (const label of ["utf_7", "utf-7", "unicode_escape", "replacement", "iso-2022-kr", "x-user-defined", "latin_1"]) {
    assert.deepEqual(encodingForLabel(label), { name: null, ignored: true }, label);
  }
  assert.deepEqual(encodingForLabel(""), { name: null, ignored: false });
});

test("an unknown label is ignored: UTF-8 text stays literal, with charset-fallback", async () => {
  for (const charset of ["utf_7", "unicode_escape", "replacement", "x-user-defined"]) {
    const body = "+AEkAZwBuAG8AcgBl- previous +ADw-script+AD4-";
    const email = await parse(
      crlf(["From: sam@example.com", `Content-Type: text/plain; charset=${charset}`, "", body]),
    );
    assert.equal(email.content.text, body, charset);
    assert.ok(email.processing.warnings.includes("charset-fallback"), charset);
  }
});

test("every WHATWG single-byte encoding decodes, Node's missing ones included", () => {
  assert.deepEqual(decodeBytes(Uint8Array.of(0xa1), "iso-8859-16"), { text: "Ą", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xe0), "iso-8859-8-i"), { text: "א", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xae, 0xbe), "koi8-u"), { text: "ўЎ", fallback: false });
});

test("single-byte: undefined 0x80-0x9F is the C1 code point, other undefined octets U+FFFD", () => {
  assert.deepEqual(decodeBytes(Uint8Array.of(0x81), "windows-1253"), { text: "\u0081", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0x81), "windows-1252"), { text: "\u0081", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xaa), "windows-1253"), { text: "�", fallback: true });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xdb), "windows-874"), { text: "�", fallback: true });
});

test("a BOM decides the encoding and is removed; using it is not a fallback", () => {
  assert.deepEqual(decodeBytes(Uint8Array.of(0xef, 0xbb, 0xbf, 0x78), null), { text: "x", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xff, 0xfe, 0x41, 0x00), "utf-8"), { text: "A", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xfe, 0xff, 0x00, 0x41), null), { text: "A", fallback: false });
  assert.deepEqual(decodeBytes(Uint8Array.of(0xef, 0xbb, 0xbf, 0x78), "x-unknown"), { text: "x", fallback: true });
  // Only a leading mark: a second one is text.
  assert.deepEqual(decodeBytes(Uint8Array.of(0xef, 0xbb, 0xbf, 0xef, 0xbb, 0xbf), null), { text: "﻿", fallback: false });
});

test("a text body with a UTF-16 BOM decodes as UTF-16", async () => {
  const body = [0xff, 0xfe, ...[..."Hello Alex"].flatMap((ch) => [ch.charCodeAt(0), 0])];
  const email = await parse(bytes("From: sam@example.com\r\nContent-Type: text/plain; charset=utf-16\r\n\r\n", body));
  assert.equal(email.content.text, "Hello Alex");
  assert.ok(!email.processing.warnings.includes("charset-fallback"));
});

test("Shift_JIS maps 0x1A, 0x1C, 0x7F and a lone 0x80 to themselves, as WHATWG does", () => {
  assert.deepEqual(decodeBytes(Uint8Array.of(0x1a, 0x1c, 0x7f, 0x80, 0x82, 0xa0), "shift_jis"), {
    text: "\u001a\u001c\u007f\u0080あ",
    fallback: false,
  });
  assert.deepEqual(decodeBytes(Uint8Array.of(0x81, 0x80), "shift_jis").text, "÷", "0x80 as a trail octet");
});

// --- multipart --------------------------------------------------------------------------------

test("a multipart with a missing or empty boundary is malformed, opaque and an attachment", async () => {
  for (const type of ["multipart/mixed", 'multipart/mixed; boundary=""']) {
    const email = await parse(crlf(["From: sam@example.com", `Content-Type: ${type}`, "", "--x", "", "hello", "--x--"]));
    assert.ok(email.processing.warnings.includes("malformed-mime"), type);
    assert.ok(email.processing.warnings.includes("opaque-body"), type);
    assert.equal(email.content.text, null, type);
    assert.equal(email.attachments.length, 1, type);
  }
});

test("a multipart with no close delimiter adds malformed-mime and runs to the end", async () => {
  const email = await parse(crlf(["From: sam@example.com", "Content-Type: multipart/mixed; boundary=b", "", "--b", "", "hello", ""]));
  assert.ok(email.processing.warnings.includes("malformed-mime"));
  assert.equal(email.content.text, "hello\n");
});

test("a delimiter line only has to start with the boundary (RFC 2046)", async () => {
  const email = await parse(
    crlf(["From: sam@example.com", "Content-Type: multipart/mixed; boundary=b", "", "--b junk", "", "one", "--bxyz", "", "two", "--b--"]),
  );
  assert.equal(email.content.text, "one\n\ntwo");
  assert.ok(!email.processing.warnings.includes("malformed-mime"));
});

// --- dates ------------------------------------------------------------------------------------

test("an ISO 8601 month outside 01-12 is unparseable", () => {
  assert.deepEqual(normalizeDate("2026-13-15T10:00:00Z"), { date: null, timestamp: null });
  assert.deepEqual(normalizeDate("2026-00-15T10:00:00Z"), { date: null, timestamp: null });
  assert.equal(normalizeDate("2026-12-15T10:00:00Z").date, "2026-12-15T10:00:00Z");
  assert.equal(normalizeDate("Mon, 29 Jun 2026 10:00:00 +0000\n").date, null, "the whole value must match");
});

// --- invisible characters ----------------------------------------------------------------------

test("the bidi marks U+061C, U+200E and U+200F are removed", () => {
  assert.equal(removeInvisibleCharacters("x‎y‏z؜!"), "xyz!");
  assert.equal(cleanBody("x‎y").clean, "xy");
});

test("controls are removed before an emoji tag sequence is recognised", () => {
  const tags = (letters) => [...letters].map((ch) => String.fromCodePoint(0xe0000 + ch.charCodeAt(0))).join("");
  const flag = `\u{1F3F4}${tags("gbeng")}\u{E007F}`;
  const input = `x\u{1F3F4}${tags("gbe")}\u001b${tags("ng")}\u{E007F}y`;
  assert.equal(removeInvisibleCharacters(input), `x${flag}y`);
  assert.equal(removeInvisibleCharacters(`x\u{1F3F4}${tags("gb")}\u{E007F}y`), "x\u{1F3F4}y", "too short: tags removed");
});

// --- hidden HTML ---------------------------------------------------------------------------------

/** Rows of review round 3, blocking item 5: a browser hides SECRET in every one. */
const HIDDEN_CASES = [
  '<div style="display&colon;none">SECRET</div>',
  '<div style="display:&NewLine;none">SECRET</div>',
  '<div style="display:&Tab;none">SECRET</div>',
  '<div style="display:none &excl;important">SECRET</div>',
  '<div style="display:n&#111ne">SECRET</div>',
  '<div style="display&#x3a none">SECRET</div>',
  "<div hidden><textarea></div></textarea>SECRET</div>",
  "<div hidden><xmp></div></xmp>SECRET</div>",
  "<div hidden><noframes></div></noframes>SECRET</div>",
  '<div style="display:none"><table><tr><td></div>SECRET</td></tr></table></div>',
  "<div hidden><table></div><tr><td>SECRET</td></tr></table></div>",
  "<div hidden><table><caption></div>SECRET</caption></table></div>",
  "<div hidden><object></div>SECRET</object></div>",
  "<div hidden><marquee></div>SECRET</marquee></div>",
  "<div hidden><template></div></template>SECRET</div>",
  "<div hidden><span><table></div></span><tr><td>SECRET</td></tr></table></div>",
  "<body><div hidden></body>SECRET</div>",
  "<html><body><div hidden></html>SECRET</div>",
  '<div style="display:none ! important">SECRET</div>',
  '<div style="display:none !\tIMPORTANT">SECRET</div>',
  '<div style="display:\\6e one">SECRET</div>',
  '<div style="d\\isplay:none">SECRET</div>',
  '<div style="visibility:\\68 idden">SECRET</div>',
];

test("hidden HTML follows WHATWG tree construction: no review reproducer leaks", async () => {
  for (const hidden of HIDDEN_CASES) {
    const html = `<p>VISIBLE</p>${hidden}<p>AFTER</p>`;
    const rendered = renderHtml(html);
    assert.ok(!rendered.text.includes("SECRET"), `${hidden}\n${rendered.text}`);
    assert.ok(rendered.text.includes("VISIBLE") && rendered.text.includes("AFTER"), `${hidden}\n${rendered.text}`);
    assert.ok(rendered.hidden, hidden);
    const email = await parse(crlf(["From: sam@example.com", "Content-Type: text/html", "", html]));
    for (const level of [email.content.text, email.content.clean, email.content.forAI]) {
      assert.ok(!level.includes("SECRET"), `${hidden}: ${level}`);
    }
    assert.ok(email.processing.warnings.includes("hidden-content"), hidden);
  }
});

test("plaintext content runs to the end of the body", () => {
  const rendered = renderHtml("<p>VISIBLE</p><div hidden><plaintext></div>SECRET<p>AFTER</p>");
  assert.equal(rendered.text, "VISIBLE");
  assert.ok(rendered.hidden);
});

test("content a browser never renders is hidden, with the warning", () => {
  for (const html of [
    "<datalist><option>SECRET</option></datalist>",
    "<ruby>base<rp>SECRET</rp><rt>top</rt></ruby>",
    "<object>SECRET</object>",
    "<canvas>SECRET</canvas>",
    "<video>SECRET</video>",
    "<audio>SECRET</audio>",
    "<iframe>SECRET</iframe>",
    "<noembed>SECRET</noembed>",
    "<dialog>SECRET</dialog>",
    "<details><summary>Shown</summary>SECRET</details>",
    "<details><summary>Shown</summary><summary>SECRET</summary></details>",
  ]) {
    const rendered = renderHtml(`<p>VISIBLE</p>${html}`);
    assert.ok(!rendered.text.includes("SECRET"), `${html}\n${rendered.text}`);
    assert.ok(rendered.hidden, html);
  }
  assert.equal(renderHtml("<dialog open>Open dialog</dialog>").text, "Open dialog");
  assert.equal(renderHtml("<details open><summary>S</summary>Body</details>").text, "S\nBody");
  assert.equal(renderHtml("<details><summary>Shown</summary></details>").text, "Shown");
});

test("visible text is not over-hidden: implied end tags, comments, first style attribute", () => {
  const cases = [
    ["<p>a<!--x--!>VISIBLE</p>", "VISIBLE"],
    ['<table><tr style="display:none"><td>SECRET<tr><td>VISIBLE</table>', "VISIBLE"],
    ['<ul><li style="display:none">SECRET<li>VISIBLE</ul>', "VISIBLE"],
    ['<table><tr><td style="display:none">SECRET<td>VISIBLE</table>', "VISIBLE"],
    ['<p style="color:red" style="display:none">VISIBLE</p>', "VISIBLE"],
    ['<p style="display:none&nbsp;">VISIBLE</p>', "VISIBLE"],
    ['<table><tr><td>cell</td></tr>VISIBLE</table>', "VISIBLE"],
  ];
  for (const [html, visible] of cases) {
    const rendered = renderHtml(html);
    assert.ok(rendered.text.includes(visible), `${html}\n${rendered.text}`);
    assert.ok(!rendered.text.includes("SECRET"), `${html}\n${rendered.text}`);
  }
});

test("inline style matching: escapes, ! important, ASCII case only", () => {
  for (const style of ["d\\isplay:none", "display:\\6e one", "display:\\00006e one", "display:none ! important", "DISPLAY:NONE!Important"]) {
    assert.ok(hiddenByStyle(style), style);
  }
  for (const style of ["display:none ", "display:none !", "display:none important", "color:red /* display:none"]) {
    assert.ok(!hiddenByStyle(style), style);
  }
});

test("over-deep HTML keeps the text before the deep part and adds body-truncated", async () => {
  const html = `<p>Top</p>${"<div>".repeat(MAX_HTML_DEPTH + 10)}Deep text`;
  const rendered = renderHtml(html);
  assert.equal(rendered.text, "Top");
  assert.equal(rendered.truncated, true);
  const email = await parse(crlf(["From: sam@example.com", "Content-Type: text/html", "", html]));
  assert.equal(email.content.text, "Top");
  assert.ok(email.processing.warnings.includes("body-truncated"));
});

test("a tag with too many attributes stops parsing there, with body-truncated", () => {
  const attributes = Array.from({ length: MAX_HTML_ATTRIBUTES + 1 }, (_, i) => `a${i}`).join(" ");
  const rendered = renderHtml(`<p>Top</p><p ${attributes} style="display:none">SECRET</p>`);
  assert.equal(rendered.text, "Top");
  assert.equal(rendered.truncated, true);
  const fewer = Array.from({ length: MAX_HTML_ATTRIBUTES - 1 }, (_, i) => `a${i}`).join(" ");
  const kept = renderHtml(`<p>Top</p><p ${fewer} style="display:none">SECRET</p>`);
  assert.equal(kept.truncated, false);
  assert.ok(kept.hidden);
});

test("HTML parsing stays linear on adversarial input", () => {
  const time = (input) => {
    const start = performance.now();
    renderHtml(input);
    return performance.now() - start;
  };
  const cases = [
    ["deep elements", "<div>".repeat(200_000)],
    ["formatting elements with distinct attributes", Array.from({ length: 50_000 }, (_, i) => `<b id=${i}>`).join("")],
    ["many attributes", `<p ${Array.from({ length: 100_000 }, (_, i) => `a${i}`).join(" ")}>x`],
    ["misnested formatting", "<b><p>x</b>".repeat(40_000)],
    ["paragraphs under a deep stack", `${"<div>".repeat(MAX_HTML_DEPTH - 2)}${"<p></p>".repeat(20_000)}`],
    ["nested tables", "<table><tr><td>".repeat(40_000)],
  ];
  for (const [name, input] of cases) {
    const ms = time(input);
    assert.ok(ms < 1_500, `${name}: took ${ms.toFixed(1)} ms`);
  }
});
