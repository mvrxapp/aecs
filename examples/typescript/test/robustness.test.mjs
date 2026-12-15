// Property tests: random and adversarial input never throws, always yields an object with the
// basic shape the AECS-1 schema requires, and the same input always yields the same object.
// The generator is seeded, so a failure reproduces; the seed and case number are in the message.
import assert from "node:assert/strict";
import test from "node:test";
import { HeaderLimitError, parse, removeInvisibleCharacters } from "../dist/index.js";

const SEED = 0x5eed_aec5;
const RANDOM_CASES = 600;
const STRUCTURED_CASES = 900;
const MUTATED_CASES = 600;
const FOR_AI_MAX = 400;

/** mulberry32: a small deterministic PRNG. */
function rng(seed) {
  let state = seed >>> 0;
  const next = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const int = (n) => Math.floor(next() * n);
  const pick = (list) => list[int(list.length)];
  const chance = (p) => next() < p;
  return { next, int, pick, chance };
}

const REGISTERED = new Set([
  "message-id-synthesized", "date-unparseable", "duplicate-header", "charset-fallback", "malformed-mime",
  "body-truncated", "opaque-body", "hidden-content", "alternative-mismatch",
]);
const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const SEGMENT_KINDS = new Set(["authored", "quoted-context", "forwarded", "omission-marker"]);
const INVISIBLE = /[\u0000-\u0008\u000B-\u001F\u007F-\u009F​‪-‮⁦-⁩﻿]/;

const isNullableString = (value) => value === null || value === undefined || typeof value === "string";

function checkAddress(address, where) {
  assert.equal(typeof address, "object", where);
  assert.ok(address !== null, where);
  assert.equal(typeof address.email, "string", where);
  assert.ok(address.email.length > 0, `${where}: empty email`);
  assert.ok(address.name === null || typeof address.name === "string", where);
}

/** Basic invariants of the published schema plus the derivations that are cheap to check. */
function checkInvariants(email, input) {
  assert.equal(typeof email.messageId, "string");
  assert.ok(email.messageId.length > 0);
  assert.equal(typeof email.threadId, "string");
  assert.ok(email.threadId.length > 0);

  const m = email.metadata;
  if (m.from !== null) checkAddress(m.from, "from");
  if (m.sender !== null && m.sender !== undefined) checkAddress(m.sender, "sender");
  for (const key of ["replyTo", "to", "cc", "bcc"]) {
    assert.ok(Array.isArray(m[key]), key);
    m[key].forEach((address) => checkAddress(address, key));
  }
  for (const key of ["subject", "autoSubmitted", "listId"]) assert.ok(isNullableString(m[key]), key);
  assert.ok(m.date === null || INSTANT.test(m.date), `date ${m.date}`);
  assert.ok(m.timestamp === null || Number.isInteger(m.timestamp));
  assert.equal(m.date === null, m.timestamp === null);
  if (m.date !== null) assert.equal(new Date(m.timestamp * 1000).toISOString().replace(".000Z", "Z"), m.date);

  const c = email.content;
  const octets =
    c.rawFullEncoding === "base64" ? Uint8Array.from(Buffer.from(c.rawFull, "base64")) : new TextEncoder().encode(c.rawFull);
  assert.ok(Buffer.from(octets).equals(Buffer.from(input)), "rawFull is octet-faithful");
  for (const key of ["raw", "html", "text", "clean", "forAI"]) assert.ok(isNullableString(c[key]), key);
  if (c.text === null) {
    assert.equal(c.clean, null);
    assert.equal(c.forAI, null);
    assert.ok(email.processing.warnings.includes("opaque-body"));
  }
  for (const key of ["clean", "forAI"]) {
    if (c[key]) {
      assert.ok(!INVISIBLE.test(c[key]), `${key} keeps an invisible character`);
      // AECS-1 §4.3.4: no stray Tag character or stacked variation selector survives.
      assert.equal(removeInvisibleCharacters(c[key]), c[key], `${key} breaks the invisible-character rule`);
    }
  }
  if (c.forAI !== null) assert.ok(Array.from(c.forAI).length <= FOR_AI_MAX, "forAI is within its limit");
  if (c.text && c.text.trim()) assert.ok(c.clean && c.clean.trim(), "a non-empty text never gives an empty clean");
  if (Array.isArray(c.segments)) {
    assert.equal(c.segments.map((segment) => segment.text).join("\n"), c.clean, "segments partition clean");
    c.segments.forEach((segment, index) => {
      assert.equal(segment.id, `s${index}`);
      assert.ok(SEGMENT_KINDS.has(segment.kind));
    });
  }

  const t = email.thread;
  assert.equal(t.position, null);
  assert.ok(isNullableString(t.inReplyTo));
  assert.ok(Array.isArray(t.references) && t.references.every((ref) => typeof ref === "string"));
  assert.ok(["references", "in-reply-to", "message-id", "fallback"].includes(t.threadIdSource));

  assert.ok(Array.isArray(email.attachments));
  for (const attachment of email.attachments) {
    assert.equal(typeof attachment.id, "string");
    assert.equal(typeof attachment.filename, "string");
    assert.ok(typeof attachment.contentType === "string" && attachment.contentType.length > 0);
    assert.ok(Number.isInteger(attachment.size) && attachment.size >= 0);
    assert.ok(attachment.cid === null || typeof attachment.cid === "string");
  }

  const p = email.processing;
  assert.ok(INSTANT.test(p.processedAt));
  assert.equal(p.specVersion, "1.2");
  assert.ok(Array.isArray(p.warnings));
  assert.equal(new Set(p.warnings).size, p.warnings.length, "warnings are unique");
  for (const warning of p.warnings) assert.ok(REGISTERED.has(warning) || warning.startsWith("x_"), warning);
  assert.ok([null, "text/plain", "text/html"].includes(p.textSource ?? null));
  assert.equal(typeof email.forAI(), "string");
}

/** The object as JSON, without the one field that legitimately changes between runs. */
function stable(email) {
  return JSON.stringify({ ...email, processing: { ...email.processing, processedAt: null } });
}

async function check(input, label) {
  let first;
  let second;
  try {
    first = await parse(input, { forAIMaxChars: FOR_AI_MAX });
    second = await parse(input, { forAIMaxChars: FOR_AI_MAX });
  } catch (error) {
    assert.fail(`${label}: parse threw: ${error?.stack ?? error}`);
  }
  try {
    checkInvariants(first, input);
  } catch (error) {
    error.message = `${label}: ${error.message}`;
    throw error;
  }
  assert.equal(stable(first), stable(second), `${label}: output is not deterministic`);
}

// --- generators ---------------------------------------------------------------------------

const CHARSETS = ["utf-8", "UTF-8", "iso-8859-1", "windows-1252", "utf-7", "x-unknown", "iso-2022-kr", "shift_jis", "utf-16", "", '"utf-8"', "gb18030"];
const ENCODINGS = ["7bit", "8bit", "base64", "quoted-printable", "binary", "x-uuencode", "BASE64"];
const TYPES = ["text/plain", "text/html", "text/calendar", "application/pdf", "image/png", "message/rfc822", "application/pkcs7-mime", "text/PLAIN", "bogus", ""];
const MULTIPART = ["mixed", "alternative", "related", "signed", "encrypted", "digest", "report"];
const NASTY = ["\u0000", "\r", "\n", "\r\n", "=0D=0A", "‮", "​", "\u{E0041}", "\u{E007F}", "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}", "\uFE0F", "\uFE0F\uFE0E", "\u200D", "é", "€", "😀", "<", ">", '"', "(", ")", ";", ":", "@", "=?", "?=", "--", "\t", " "];

function word(r) {
  let out = "";
  const length = 1 + r.int(10);
  for (let i = 0; i < length; i++) out += r.chance(0.15) ? r.pick(NASTY) : String.fromCharCode(97 + r.int(26));
  return out;
}

function encodedWord(r) {
  const charset = r.pick(CHARSETS) || "utf-8";
  const encoding = r.pick(["Q", "B", "q", "b", "X"]);
  const payload = encoding.toUpperCase() === "B" ? Buffer.from(word(r)).toString("base64") : r.pick(["caf=C3=A9", "a=0D=0Ab", "x_y", "=ZZ", "=E9", "=00"]);
  return `=?${charset}?${encoding}?${payload}?=`;
}

function headerValue(r) {
  const pieces = [];
  const count = 1 + r.int(5);
  for (let i = 0; i < count; i++) pieces.push(r.chance(0.3) ? encodedWord(r) : word(r));
  return pieces.join(r.pick([" ", "", "\r\n ", "\r\n\t", ", "]));
}

function address(r) {
  return r.pick([
    () => `${word(r)}@example.com`,
    () => `"${headerValue(r)}" <${word(r)}@Example.COM>`,
    () => `${encodedWord(r)} <${word(r)}@example.com>`,
    () => `Group: ${word(r)}@example.com, ${word(r)}@example.com;`,
    () => "undisclosed-recipients:;",
    () => word(r),
    () => "<>",
    () => "",
  ])();
}

function messageId(r) {
  return r.pick([`<${word(r)}@example.com>`, `${word(r)}@example.com`, `<${word(r)}>`, `<a@b> <c@d>`, "", `<${word(r)} @x>`]);
}

function headers(r, top) {
  const out = [];
  if (top) {
    const pool = [
      () => `From: ${address(r)}`,
      () => `To: ${Array.from({ length: 1 + r.int(4) }, () => address(r)).join(", ")}`,
      () => `Cc: ${address(r)}`,
      () => `Reply-To: ${address(r)}`,
      () => `Sender: ${address(r)}`,
      () => `Subject: ${headerValue(r)}`,
      () => `Date: ${r.pick(["Mon, 29 Jun 2026 14:32:00 +0000", "29 Jun 26 14:32 EST", "garbage", "Mon, 31 Feb 2026 10:00:00 +0000", "2026-06-29T14:32:00Z", ""])}`,
      () => `Message-ID: ${messageId(r)}`,
      () => `In-Reply-To: ${messageId(r)} ${r.chance(0.3) ? messageId(r) : ""}`,
      () => `References: ${Array.from({ length: r.int(4) }, () => messageId(r)).join(r.pick([" ", ",", "\r\n "]))}`,
      () => `Auto-Submitted: ${headerValue(r)}`,
      () => `List-Id: ${headerValue(r)} <${word(r)}>`,
      () => `List-Unsubscribe: <mailto:${word(r)}@example.com>`,
      () => `X-${word(r)}: ${headerValue(r)}`,
    ];
    const count = r.int(12);
    for (let i = 0; i < count; i++) out.push(r.pick(pool)());
  }
  if (r.chance(0.05)) out.push(`${word(r)}`); // a line that is not a header field
  return out;
}

function leafBody(r, type) {
  if (type.startsWith("text/html")) {
    const tags = ["<p>", "</p>", "<div style='display:none'>", "</div>", "<span hidden>", "</span>", "<script>", "</script>", "<style>", "<!--", "-->", "<blockquote>", "</blockquote>", "<br>", "<a href='https://example.com'>", "</a>", "&amp;", "&#x1F600;", "&#0;", "<title>", "<template>", "<"];
    return Array.from({ length: r.int(30) }, () => (r.chance(0.5) ? r.pick(tags) : word(r))).join(r.pick(["", " ", "\r\n"]));
  }
  const lines = ["> quoted", "On Mon, Bob wrote:", "-----Original Message-----", "From: x@example.com", "Sent: today", "-- ", "Sent from my iPhone", "---------- Forwarded message ---------", "[cid:image001.png@01D]", "Thanks,"];
  return Array.from({ length: r.int(12) }, () => (r.chance(0.4) ? r.pick(lines) : headerValue(r))).join("\r\n");
}

function encodeBody(r, body, encoding) {
  const enc = encoding.toLowerCase();
  if (enc === "base64") return r.chance(0.8) ? Buffer.from(body).toString("base64").replace(/.{76}/g, "$&\r\n") : `${word(r)}!!==${word(r)}`;
  if (enc === "quoted-printable") return body.replace(/=/g, "=3D") + (r.chance(0.3) ? "=" : "") + (r.chance(0.2) ? "=G1=\r\n" : "");
  return body;
}

function part(r, depth, top) {
  const lines = headers(r, top);
  if (depth < 6 && r.chance(top ? 0.6 : 0.35)) {
    const boundary = r.chance(0.1) ? "" : `b${depth}${word(r).replace(/[^a-z]/g, "")}`;
    lines.push(`Content-Type: multipart/${r.pick(MULTIPART)}; boundary="${boundary}"`);
    lines.push("");
    if (r.chance(0.3)) lines.push("preamble text");
    const children = r.int(5);
    for (let i = 0; i < children; i++) {
      lines.push(r.chance(0.05) ? `--${boundary}x` : `--${boundary}`);
      lines.push(part(r, depth + 1, false));
    }
    if (r.chance(0.8)) lines.push(`--${boundary}--`);
    if (r.chance(0.2)) lines.push("epilogue");
    return lines.join("\r\n");
  }
  const type = r.pick(TYPES);
  const charset = r.pick(CHARSETS);
  const encoding = r.pick(ENCODINGS);
  if (type) lines.push(`Content-Type: ${type}${charset ? `; charset=${charset}` : ""}${r.chance(0.2) ? "; format=flowed; delsp=yes" : ""}${r.chance(0.2) ? `; name*=utf-8''${encodeURIComponent(word(r))}` : ""}`);
  if (r.chance(0.6)) lines.push(`Content-Transfer-Encoding: ${encoding}`);
  if (r.chance(0.2)) lines.push(`Content-Disposition: ${r.pick(["attachment", "inline"])}; filename="${headerValue(r)}"`);
  if (r.chance(0.1)) lines.push(`Content-ID: <${word(r)}@example.com>`);
  lines.push("");
  lines.push(encodeBody(r, leafBody(r, type), encoding));
  return lines.join(r.chance(0.1) ? "\n" : "\r\n");
}

function toBytes(r, text) {
  // Mostly UTF-8; sometimes raw latin-1 octets (invalid UTF-8) in headers and bodies.
  return r.chance(0.2) ? Uint8Array.from(Buffer.from(text, "latin1")) : new TextEncoder().encode(text);
}

function randomBytes(r) {
  const length = r.int(r.chance(0.1) ? 20_000 : 600);
  const alphabet = r.chance(0.5) ? null : Buffer.from("From: <>@\r\n:;=?-\"()boundary multipart/mixed\x00\xff ");
  return Uint8Array.from({ length }, () => (alphabet ? alphabet[r.int(alphabet.length)] : r.int(256)));
}

function mutate(r, input) {
  const bytes = Array.from(input);
  const edits = 1 + r.int(8);
  for (let i = 0; i < edits; i++) {
    const at = r.int(bytes.length + 1);
    const op = r.int(4);
    if (op === 0) bytes.splice(at, 1);
    else if (op === 1) bytes.splice(at, 0, r.int(256));
    else if (op === 2 && bytes.length) bytes[at % bytes.length] = r.pick([0x00, 0x0d, 0x0a, 0x2d, 0x3c, 0x3e, 0x3d, 0xff, 0xe9]);
    else bytes.splice(at, r.int(40));
  }
  return Uint8Array.from(bytes);
}

test("random bytes never throw and always give a well-formed, deterministic object", async () => {
  const r = rng(SEED);
  for (let i = 0; i < RANDOM_CASES; i++) await check(randomBytes(r), `random seed=${SEED} case=${i}`);
});

test("generated messages with hostile structure never throw and stay well-formed and deterministic", async () => {
  const r = rng(SEED + 1);
  for (let i = 0; i < STRUCTURED_CASES; i++) await check(toBytes(r, part(r, 0, true)), `structured seed=${SEED + 1} case=${i}`);
});

test("mutated messages never throw and stay well-formed and deterministic", async () => {
  const r = rng(SEED + 2);
  for (let i = 0; i < MUTATED_CASES; i++) await check(mutate(r, toBytes(r, part(r, 0, true))), `mutated seed=${SEED + 2} case=${i}`);
});

test("adversarial shapes: deep nesting, many parts, huge parts and headers, NULs, duplicates", async () => {
  const cases = {
    deepNesting: (() => {
      let raw = "From: a@example.com\r\n";
      for (let i = 0; i < 2_000; i++) raw += `Content-Type: multipart/mixed; boundary="d${i}"\r\n\r\n--d${i}\r\n`;
      return `${raw}Content-Type: text/plain\r\n\r\nleaf`;
    })(),
    sameBoundaryNesting: `From: a@example.com\r\n${"Content-Type: multipart/mixed; boundary=s\r\n\r\n--s\r\n".repeat(500)}text`,
    manyParts: `From: a@example.com\r\nContent-Type: multipart/mixed; boundary=p\r\n\r\n${"--p\r\n\r\nx\r\n".repeat(5_000)}--p--`,
    hugePart: `From: a@example.com\r\nContent-Type: multipart/mixed; boundary=h\r\n\r\n--h\r\nContent-Type: text/plain\r\n\r\n${"line of text > quoted\r\n".repeat(50_000)}`,
    hugeBase64: `From: a@example.com\r\nContent-Type: application/octet-stream\r\nContent-Transfer-Encoding: base64\r\n\r\n${"QUJD".repeat(500_000)}`,
    hugePartHeader: `From: a@example.com\r\nContent-Type: multipart/mixed; boundary=q\r\n\r\n--q\r\nX-Big: ${"s".repeat(1_000_000)}\r\nContent-Type: text/plain\r\n\r\npart\r\n--q--`,
    manyPartHeaders: `From: a@example.com\r\nContent-Type: multipart/mixed; boundary=q\r\n\r\n--q\r\n${"X-H: v\r\n".repeat(50_000)}\r\npart\r\n--q--`,
    unterminatedBoundaries: `From: a@example.com\r\nContent-Type: multipart/mixed; boundary=u\r\n\r\n--u\r\nContent-Type: multipart/alternative; boundary=v\r\n\r\n--v\r\nContent-Type: text/html\r\n\r\n<p>never closed`,
    noBoundary: "From: a@example.com\r\nContent-Type: multipart/mixed\r\n\r\nbody",
    nuls: "From: a\u0000@example.com\r\nSubject: a\u0000b\r\n\u0000: x\r\n\r\nbo\u0000dy\u0000",
    duplicates: "From: a@example.com\r\nFrom: b@example.com\r\nSubject: one\r\nSubject: two\r\nMessage-ID: <1@x>\r\nMessage-ID: <2@x>\r\nDate: Mon, 29 Jun 2026 14:32:00 +0000\r\nDate: nonsense\r\n\r\nbody",
    missingHeaders: "\r\n\r\n",
    empty: "",
    onlyHeaders: "From: a@example.com",
    encodedCrlf: "From: =?utf-8?q?A=0D=0ABcc:_x@example.com?= <a@example.com>\r\nSubject: =?utf-8?b?" + Buffer.from("a\r\nX-Evil: 1").toString("base64") + "?=\r\n\r\nx",
    badCharsets: "From: a@example.com\r\nSubject: =?utf-7?q?+ADw-?= =?bogus?b?////?=\r\nContent-Type: text/plain; charset=\"replacement\"\r\n\r\n\xff\xfe",
    deepHtml: `From: a@example.com\r\nContent-Type: text/html\r\n\r\n${"<div>".repeat(50_000)}deep text`,
    unclosedComment: "From: a@example.com\r\nContent-Type: text/html\r\n\r\n<p>a</p><!-- never closed <p>secret",
    longAddressList: `From: a@example.com\r\nTo: ${"\"x, y\" <x@example.com>, ".repeat(10_000)}\r\n\r\nx`,
    longLine: `From: a@example.com\r\n\r\n${"x".repeat(2_000_000)}`,
    quotedChain: `From: a@example.com\r\n\r\n${"> q\r\nanswer\r\n".repeat(20_000)}`,
  };
  for (const [name, raw] of Object.entries(cases)) {
    const started = performance.now();
    await check(typeof raw === "string" ? new TextEncoder().encode(raw) : raw, `adversarial ${name}`);
    assert.ok(performance.now() - started < 5_000, `adversarial ${name} took too long`);
  }
});

// AECS-1 §4.3.2: a producer MUST fail rather than derive messageId, threadId or metadata.date
// from a truncated header section. These top-level header sections are past a limit, so parse
// rejects, quickly and deterministically, instead of returning an object.
test("adversarial header sections past a limit are refused, never truncated", async () => {
  const cases = {
    hugeHeader: `From: a@example.com\r\nSubject: ${"s".repeat(1_000_000)}\r\n\r\nbody`,
    manyHeaders: `${"X-H: v\r\n".repeat(50_000)}From: a@example.com\r\n\r\nbody`,
    hugeAddressList: `From: a@example.com\r\nTo: ${"\"x, y\" <x@example.com>, ".repeat(20_000)}\r\n\r\nx`,
    hugeFoldedReferences: `From: a@example.com\r\nReferences:${" <r@example.com>\r\n".repeat(20_000)}\r\nbody`,
  };
  for (const [name, raw] of Object.entries(cases)) {
    const started = performance.now();
    await assert.rejects(parse(raw), HeaderLimitError, `adversarial ${name}`);
    assert.ok(performance.now() - started < 5_000, `adversarial ${name} took too long`);
  }
});
