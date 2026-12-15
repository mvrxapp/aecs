// AECS-1 1.2 rules added or tightened in review round 4: linear HTML parsing on adversarial
// input, cut tags, the document mode from the DOCTYPE, U+0000 in HTML, the Content-Type
// grammar, base64 decoding, charset label trimming, the WHATWG multi-octet decoders, the
// divider above an Original Message separator and the threadId driver operation.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { cleanBody, parse, renderHtml } from "../dist/index.js";
import { decodeBytes, encodingForLabel } from "../dist/charsets.js";
import { BIG5_RUNS, BIG5_SIZE, EUC_KR_RUNS, EUC_KR_SIZE, JIS0208_RUNS, JIS0208_SIZE, JIS0212_RUNS, JIS0212_SIZE } from "../dist/cjk-tables.js";
import { doctypeIsQuirks } from "../dist/html.js";
import { base64Malformed, decodeBase64, parseMediaType } from "../dist/mime.js";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const bytes = (...values) => Uint8Array.from(values.flat());
const ascii = (text) => Array.from(text, (ch) => ch.charCodeAt(0));
const codePoints = (text) => Array.from(text, (ch) => ch.codePointAt(0));

const message = (headers, body) =>
  Buffer.concat([
    Buffer.from(
      ["From: Sam <sam@example.com>", "Date: Mon, 29 Jun 2026 09:15:00 +0800", "Message-ID: <m@example.com>", ...headers, "", ""].join("\r\n"),
      "latin1",
    ),
    Buffer.isBuffer(body) ? body : Buffer.from(body, "utf8"),
  ]);

// --- B2: linear HTML parsing -------------------------------------------------------------

/** `prefix` then `unit(i)` repeated to about `size` characters. */
const repeat = (prefix, unit, size = 1_000_000) => {
  const parts = [];
  let length = prefix.length;
  for (let i = 0; length < size; i++) {
    const piece = unit(i);
    parts.push(piece);
    length += piece.length;
  }
  return prefix + parts.join("");
};

const ADVERSARIAL = {
  "<body> with a new attribute each time": () => repeat("", (i) => `<body a${i}=1>`),
  "text, then <body> with new attributes": () => repeat("x", (i) => `<body a${i}=1>`),
  "a paragraph, then <html> with new attributes": () => repeat("<p>hello</p>", (i) => `<html a${i}=1>`),
  "<table>, then x<br>": () => repeat("<table>", () => "x<br>"),
  "x<table>": () => repeat("", () => "x<table>"),
  "<p><table>x": () => repeat("", () => "<p><table>x"),
  "<a><table><a>": () => repeat("", () => "<a><table><a>"),
  "<table>, then <img>x": () => repeat("<table>", () => "<img>x"),
  "<table>, then <span>x</span>y": () => repeat("<table>", () => "<span>x</span>y"),
  "<table>, then <a>x": () => repeat("<table>", () => "<a>x"),
};

for (const [name, make] of Object.entries(ADVERSARIAL)) {
  test(`§4.3.3: about 1 MB of ${name} renders in under 2 seconds`, () => {
    const html = make();
    const start = performance.now();
    renderHtml(html);
    const ms = performance.now() - start;
    assert.ok(ms < 2000, `${(html.length / 1e6).toFixed(2)} MB took ${ms.toFixed(0)} ms`);
  });
}

test("§4.3.3: a repeated body start tag still adds only attributes the body lacks", () => {
  assert.deepEqual(renderHtml("<p>shown</p><body hidden>"), { text: "", hidden: true, truncated: false });
  assert.equal(renderHtml('<body style="color:red"><p>shown</p><body style="display:none">').text, "shown");
  assert.equal(renderHtml("<p>a</p><html a=1><html a=2 hidden><p>b</p>").text, "");
});

test("§4.3.3: foster-parented text and elements keep their order before the table", () => {
  assert.equal(renderHtml("<table>a<b>b</b>c<tr><td>d</td></tr></table>").text, "abc\n\nd");
  assert.equal(renderHtml("<table>x<br>y<br>z<tr><td>cell</td></tr></table>").text, "x\ny\nz\n\ncell");
});

// --- cut tags ------------------------------------------------------------------------------

test("§4.3.3: the first frameset, select, svg, math, template or noscript start tag ends the content", () => {
  for (const tag of ["frameset", "select", "svg", "math", "template", "noscript", "SVG", "Select"]) {
    const rendered = renderHtml(`<p>before</p><${tag}>SECRET</${tag}><p>after</p>`);
    assert.deepEqual(rendered, { text: "before", hidden: true, truncated: false }, tag);
  }
  assert.deepEqual(renderHtml("<head></head><noscript hidden>SECRET</noscript>AFTER"), {
    text: "",
    hidden: true,
    truncated: false,
  });
  assert.equal(renderHtml("<div hidden><select></div>SECRET").text, "");
  assert.equal(renderHtml("<template><body>SECRET</template>").text, "");
});

test("§4.3.3: a cut tag name in a comment, an attribute or raw text is not a cut tag", () => {
  for (const html of [
    "<!-- <svg> -->visible",
    '<p title="<svg>">visible</p>',
    "<textarea><svg></textarea>visible",
    "<title><select></title>visible",
    "<style><math></style>visible",
    "</svg>visible",
  ]) {
    const rendered = renderHtml(html);
    assert.equal(rendered.hidden, false, html);
    assert.ok(rendered.text.endsWith("visible"), html);
  }
});

test("§4.3.3: a cut adds hidden-content through parse()", async () => {
  const email = await parse(message(["Content-Type: text/html; charset=utf-8"], "<p>Hello</p><svg><text>SECRET</text></svg>"));
  assert.equal(email.content.text, "Hello");
  assert.ok(email.processing.warnings.includes("hidden-content"));
});

// --- document mode -------------------------------------------------------------------------

const QUIRKS_PROBE = "<p hidden>SECRET<table><tr><td>CELL</td></tr></table>AFTER";

test("§4.3.3: a no-quirks DOCTYPE lets <table> close an open <p>; quirks mode does not", () => {
  const xhtml =
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">';
  assert.equal(renderHtml(`<!DOCTYPE html>${QUIRKS_PROBE}`).text, "CELL\n\nAFTER");
  assert.equal(renderHtml(`${xhtml}\n${QUIRKS_PROBE}`).text, "CELL\n\nAFTER");
  assert.equal(renderHtml(`<!-- c -->\n <!doctype HTML >${QUIRKS_PROBE}`).text, "CELL\n\nAFTER");
  assert.equal(renderHtml(QUIRKS_PROBE).text, "");
  assert.equal(renderHtml(`<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">${QUIRKS_PROBE}`).text, "");
  // Not the plain form: quirks, although a browser would read these as no-quirks.
  assert.equal(renderHtml(`<!DOCTYPEhtml>${QUIRKS_PROBE}`).text, "");
  assert.equal(renderHtml(`<!DOCTYPE html SYSTEM "about:legacy-compat" x>${QUIRKS_PROBE}`).text, "");
  // A DOCTYPE after text or an element is not read.
  assert.equal(renderHtml(`x<!DOCTYPE html>${QUIRKS_PROBE}`).text, "x");
});

test("§4.3.3: doctypeIsQuirks reads only the plain form and the WHATWG lists", () => {
  assert.equal(doctypeIsQuirks("<!DOCTYPE html>"), false);
  assert.equal(doctypeIsQuirks("<!doctype\nHtml\tsystem 'about:legacy-compat'>"), false);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN" "x">'), false);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">'), true);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html PUBLIC "-//W3O//DTD W3 HTML Strict 3.0//EN//">'), true);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html SYSTEM "http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd">'), true);
  assert.equal(doctypeIsQuirks("<!DOCTYPE svg>"), true);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html PUBLIC "a\0b">'), true);
  assert.equal(doctypeIsQuirks('<!DOCTYPE html PUBLIC>'), true);
  assert.equal(doctypeIsQuirks("<!DOCTYPE html"), true);
  assert.equal(doctypeIsQuirks("<!DOCTYPE htſml>"), true);
});

// --- U+0000 ------------------------------------------------------------------------------

test("§4.3.3: U+0000 is dropped from text, U+FFFD in raw text, and never counts as hidden", () => {
  assert.deepEqual(renderHtml("a\0b"), { text: "ab", hidden: false, truncated: false });
  assert.deepEqual(renderHtml("<p>x</p><div hidden>\0</div>"), { text: "x", hidden: false, truncated: false });
  assert.deepEqual(renderHtml("<p>x</p><div hidden>�</div>"), { text: "x", hidden: false, truncated: false });
  assert.equal(renderHtml("<textarea>a\0b</textarea>").text, "a�b");
  assert.equal(renderHtml("<p>x</p><div hidden>\0y</div>").hidden, true);
});

// --- Content-Type grammar ------------------------------------------------------------------

test("§4.3.2: Content-Type values that match the grammar", () => {
  const read = (value) => {
    const media = parseMediaType(value);
    return media && media !== "malformed" ? [media.type, Object.fromEntries(media.params)] : media;
  };
  assert.equal(read(null), null);
  assert.deepEqual(read("text/plain"), ["text/plain", {}]);
  assert.deepEqual(read(' Text / Plain (body); format="flowed;x"; CHARSET=windows-1251 (Cyrillic)'), [
    "text/plain",
    { format: "flowed;x", charset: "windows-1251" },
  ]);
  assert.deepEqual(read("text/plain; charset=windows-1251; charset=utf-8"), ["text/plain", { charset: "windows-1251" }]);
  assert.deepEqual(read("text/plain; charset*=utf-8''x"), ["text/plain", { "charset*": "utf-8''x" }]);
  assert.deepEqual(read("text/plain;; charset=\"a\\\"b\" ;"), ["text/plain", { charset: 'a"b' }]);
  assert.deepEqual(read("text/plain; charset=\"(not a comment)\""), ["text/plain", { charset: "(not a comment)" }]);
  assert.deepEqual(read("text/plain (unclosed; charset=x"), ["text/plain", {}]);
});

test("§4.3.2: Content-Type values that do not match are malformed", () => {
  for (const value of [
    "",
    " ",
    "text",
    "text/",
    "/plain",
    "text/plain charset=windows-1251",
    "text/html\0",
    "text/plain; charset= windows-1251",
    'text/plain; charset="windows-1251',
    'text/plain; charset="windows-1251" x',
    "text/plain; charset",
    "text/plain; charset=",
    "text/plain; =x",
    "text/pl@in",
  ]) {
    assert.equal(parseMediaType(value), "malformed", JSON.stringify(value));
  }
});

test("§4.3.2: a malformed Content-Type makes the body opaque, with malformed-mime", async () => {
  for (const value of ["", "text/plain charset=windows-1251", 'text/plain; charset="windows-1251']) {
    const email = await parse(message([`Content-Type: ${value}`], "Hello"));
    assert.equal(email.content.text, null, value);
    assert.ok(email.processing.warnings.includes("malformed-mime"), value);
    assert.ok(email.processing.warnings.includes("opaque-body"), value);
    assert.equal(email.attachments.length, 1, value);
    assert.equal(email.attachments[0].contentType, "application/octet-stream", value);
  }
});

test("§4.3.2: charset* is ignored, and a charset label is trimmed of ASCII whitespace only", async () => {
  const cyrillic = Buffer.from([0xcf, 0xf0, 0xe8, 0xe2, 0xe5, 0xf2]); // "Привет" in windows-1251
  const starred = await parse(message(["Content-Type: text/plain; charset*=windows-1251''"], cyrillic));
  assert.equal(starred.content.text, "Ïðèâåò");
  const spaced = await parse(message(['Content-Type: text/plain; charset=" windows-1251\t"'], cyrillic));
  assert.equal(spaced.content.text, "Привет");
  const nbsp = await parse(message(['Content-Type: text/plain; charset=" windows-1251"'], cyrillic));
  assert.equal(nbsp.content.text, "Ïðèâåò");
  assert.ok(nbsp.processing.warnings.includes("charset-fallback"));
  for (const label of [" utf-8", "utf-8 ", "\vutf-8", "﻿utf-8", "utf-8\u0085"]) {
    assert.deepEqual(encodingForLabel(label), { name: null, ignored: true }, JSON.stringify(label));
  }
  assert.deepEqual(encodingForLabel(" \t\n\f\rUTF-8\r\n"), { name: "UTF-8", ignored: false });
});

// --- base64 ------------------------------------------------------------------------------

test("§4.3.2: base64 skips characters outside the alphabet and stops at the first '='", () => {
  const text = (value) => Buffer.from(decodeBase64(Buffer.from(value, "latin1"))).toString("latin1");
  assert.equal(text("aGVs bG8g\r\n\td29y\nbGQ="), "hello world");
  assert.equal(text("aGVsbG8=\r\nd29ybGQ="), "hello");
  assert.equal(text("aGVsbG8gd29ybGQ=\r\n-- \r\nfooter text"), "hello world");
  assert.equal(text("aGVsbG8-_"), "hello");
  assert.equal(text("aGVsbA"), "hell");
  assert.equal(text("aGVsb"), "hel");
});

test("§4.3.2: base64 is well formed only as complete padded groups", () => {
  for (const value of ["", "aGVs", "aGVsbG8=", "aGVsbA==", "aGU=", "aA==", "aGVs\r\nbG8g\r\n d29y bGQ=\r\n"]) {
    assert.equal(base64Malformed(Buffer.from(value, "latin1")), false, JSON.stringify(value));
  }
  for (const value of ["aGVsbG8", "aGVsbG8=\r\nd29ybGQ=", "aGVsbG8gd29ybGQ=\r\n-- \r\nfooter", "aA=", "a===", "aGV*", "aGVsbG8-", "=aGV"]) {
    assert.equal(base64Malformed(Buffer.from(value, "latin1")), true, JSON.stringify(value));
  }
});

test("§4.3.2: a malformed base64 body decodes once and adds malformed-mime", async () => {
  const headers = ["Content-Transfer-Encoding: base64", "Content-Type: text/plain; charset=UTF-8"];
  const padded = await parse(message(headers, "aGVsbG8=\r\nd29ybGQ=\r\n"));
  assert.equal(padded.content.text.trim(), "hello");
  assert.ok(padded.processing.warnings.includes("malformed-mime"));
  const clean = await parse(message(headers, "aGVs bG8g\r\n\td29y\r\nbGQ=\r\n"));
  assert.equal(clean.content.text.trim(), "hello world");
  assert.ok(!clean.processing.warnings.includes("malformed-mime"));
});

// --- B4: WHATWG multi-octet decoders --------------------------------------------------------

test("§4.3.2: EUC-KR and Big5 decode as the WHATWG decoders do", () => {
  const decode = (octets, label) => decodeBytes(Uint8Array.from(octets), label);
  // 똠방각하 in cp949, the Unified Hangul extension of EUC-KR.
  assert.deepEqual(decode([0x8c, 0x63, 0xb9, 0xe6, 0xb0, 0xa2, 0xc7, 0xcf], "euc-kr"), { text: "똠방각하", fallback: false });
  assert.deepEqual(decode([0x94, 0xee], "ks_c_5601-1987"), { text: "뷁", fallback: false });
  assert.deepEqual(decode([0xa2, 0xe6], "windows-949"), { text: "€", fallback: false });
  assert.deepEqual(decode([0x87, 0x40], "big5"), { text: "䏰", fallback: false });
  assert.deepEqual(decode([0x88, 0x62, 0x88, 0x64], "big5-hkscs"), { text: "Ê̄Ê̌", fallback: false });
  // An invalid trail: U+FFFD, and an ASCII trail is read again.
  assert.deepEqual(decode([0x81, 0x41 - 1, 0x41], "euc-kr"), { text: "�@A", fallback: true });
  assert.deepEqual(decode([0xfe], "big5"), { text: "�", fallback: true });
});

test("§4.3.2: ISO-2022-JP, EUC-JP and Shift_JIS decode as the WHATWG decoders do", () => {
  const decode = (octets, label) => decodeBytes(Uint8Array.from(octets), label).text;
  assert.equal(decode([...ascii("10"), 0x1b, 0x24, 0x42, 0x3b, 0x7e, 0x21, 0x41, 0x1b, 0x28, 0x42, ...ascii("12"), 0x1b, 0x24, 0x42, 0x3b, 0x7e, 0x1b, 0x28, 0x42], "iso-2022-jp"), "10時～12時");
  assert.equal(decode([0x1b, 0x24, 0x42, 0x2d, 0x21, 0x2d, 0x22, 0x2d, 0x6a, 0x1b, 0x28, 0x42], "csiso2022jp"), "①②㈱");
  assert.equal(decode([0xa1, 0xc1, 0xad, 0xa1, 0xa1, 0xdd], "euc-jp"), "～①－");
  assert.equal(decode([0x1a, 0x1c, 0x7f, 0x80, 0x81, 0x60], "shift_jis"), "\x1a\x1c\x7f\x80～");
});

/** An index's code point per pointer, from the runs in cjk-tables.js. */
function expand(runs, size) {
  const table = new Array(size).fill(null);
  for (const [first, text] of runs) codePoints(text).forEach((codePoint, offset) => (table[first + offset] = codePoint));
  return table;
}

test("§4.3.2: the generated indexes equal the WHATWG index data the reference checker carries", () => {
  const indexes = JSON.parse(readFileSync(`${root}specs/conformance/encoding/whatwg-indexes.json`, "utf8")).indexes;
  for (const [name, runs, size] of [
    ["euc-kr", EUC_KR_RUNS, EUC_KR_SIZE],
    ["big5", BIG5_RUNS, BIG5_SIZE],
    ["jis0208", JIS0208_RUNS, JIS0208_SIZE],
    ["jis0212", JIS0212_RUNS, JIS0212_SIZE],
  ]) {
    const expected = indexes[name].codePoints;
    const actual = expand(runs, size);
    for (let pointer = 0; pointer < size; pointer++) {
      assert.equal(actual[pointer], expected[pointer] ?? null, `${name} pointer ${pointer}`);
    }
  }
});

/** Deterministic pseudo-random octets. */
function* random(seed) {
  let state = seed;
  for (;;) {
    state = (state * 1103515245 + 12345) & 0x7fffffff;
    yield state >> 16;
  }
}

const python = spawnSync("python3", ["--version"]).status === 0;

test(
  "§4.3.2: every multi-octet encoding agrees with the reference checker's WHATWG decoders",
  { skip: python ? false : "python3 is not installed" },
  () => {
    // Every label this package sends to TextDecoder, and each encoding it decodes itself.
    const labels = ["utf-8", "gbk", "gb18030", "utf-16be", "utf-16le", "euc-kr", "big5", "shift_jis", "euc-jp", "iso-2022-jp"];
    const cases = [];
    for (let lead = 0x80; lead <= 0xff; lead++) for (let trail = 0; trail <= 0xff; trail++) cases.push([lead, trail]);
    const next = random(42);
    const pool = [0x00, 0x1b, 0x24, 0x28, 0x30, 0x39, 0x40, 0x42, 0x41, 0x7e, 0x7f, 0x80, 0x81, 0x8e, 0x8f, 0xa1, 0xd8, 0xdc, 0xdf, 0xe0, 0xed, 0xf0, 0xfe, 0xff];
    for (let i = 0; i < 4000; i++) {
      const length = 1 + (next.next().value % 9);
      cases.push(Array.from({ length }, () => {
        const value = next.next().value;
        return value % 3 ? pool[value % pool.length] : value & 0xff;
      }));
    }
    for (let i = 0; i < 4000; i++) {
      const v = () => next.next().value;
      cases.push([0x81 + (v() % 0x7e), 0x30 + (v() % 10), 0x81 + (v() % 0x7e), 0x30 + (v() % 10)]);
    }
    const script = [
      "import base64, json, sys",
      "sys.path.insert(0, sys.argv[1])",
      "import verify",
      "request = json.load(sys.stdin)",
      "out = {}",
      "for label in request['labels']:",
      "    out[label] = [verify.decode_text(base64.b64decode(c), label) for c in request['cases']]",
      "json.dump(out, sys.stdout)",
    ].join("\n");
    const encoded = cases.map((octets) => Buffer.from(octets).toString("base64"));
    const result = spawnSync("python3", ["-I", "-c", script, `${root}specs/conformance`], {
      input: JSON.stringify({ labels, cases: encoded }),
      encoding: "utf8",
      maxBuffer: 1 << 30,
    });
    assert.equal(result.status, 0, result.stderr);
    const expected = JSON.parse(result.stdout);
    for (const label of labels) {
      let differ = 0;
      let first = null;
      cases.forEach((octets, index) => {
        const [text, fallback] = expected[label][index];
        const got = decodeBytes(Uint8Array.from(octets), label);
        if (got.text !== text || got.fallback !== fallback) {
          differ++;
          first ??= { octets: Buffer.from(octets).toString("hex"), want: codePoints(text), got: codePoints(got.text) };
        }
      });
      assert.equal(differ, 0, `${label}: ${differ} of ${cases.length} differ, first ${JSON.stringify(first)}`);
    }
  },
);

// --- content and driver --------------------------------------------------------------------

test("§4.3.1: a divider directly above an Original Message separator is history", () => {
  const { clean } = cleanBody(
    ["Thanks, that works.", "", "________________________________", "-----Original Message-----", "From: Alex", "Old text"].join("\n"),
  );
  assert.equal(clean, "Thanks, that works.");
});

test("DRIVER.md: a references element is a whole header value, its IDs extracted and concatenated", () => {
  const requests = [
    { op: "threadId", references: ["<a@example.com> <c@example.org>"], inReplyTo: "<p@example.net>", messageId: null, from: null, subject: null, date: null },
    { op: "threadId", references: ["junk", "x <b@example.com>"], inReplyTo: null, messageId: null, from: null, subject: null, date: null },
    { op: "threadId", references: [], inReplyTo: null, messageId: null, from: " Sam@Example.com ", subject: "s", date: null },
    { op: "threadId", references: [], inReplyTo: null, messageId: null, from: "sam@example.com", subject: "s", date: null },
  ];
  const result = spawnSync(process.execPath, ["conformance/drivers/typescript.mjs"], {
    cwd: root,
    input: requests.map((request) => JSON.stringify(request)).join("\n") + "\n",
    encoding: "utf8",
  });
  const [multi, later, spaced, plain] = result.stdout.trim().split("\n").map((line) => JSON.parse(line));
  assert.deepEqual(multi, { threadId: "a@example.com", threadIdSource: "references" });
  assert.deepEqual(later, { threadId: "b@example.com", threadIdSource: "references" });
  // `from` is used as given: not trimmed, so the spaces change the fallback hash.
  assert.equal(spaced.threadIdSource, "fallback");
  assert.notEqual(spaced.threadId, plain.threadId);
});
