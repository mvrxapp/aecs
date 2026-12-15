/**
 * A bounded MIME parser and the AECS-1 §4.3.2 body selection.
 *
 * Every limit below is a hard bound. A top-level header section past MAX_HEADER_BYTES or
 * MAX_HEADER_FIELDS is refused with a HeaderLimitError, because AECS-1 §4.3.2 forbids deriving
 * messageId, threadId or metadata.date from a truncated header section. Past any other limit
 * (deep nesting, thousands of parts, a huge part header) the parser stops, keeps what it read
 * and adds `body-truncated`; malformed structure (missing boundaries) adds `malformed-mime`.
 * Neither throws. Work is linear in the input size times MAX_MIME_DEPTH.
 */
import { type Decoded, decodeBytes, decodeUtf8OrWindows1252 } from "./charsets.js";

/** Deepest multipart nesting that is parsed; deeper content becomes one opaque attachment. */
export const MAX_MIME_DEPTH = 32;
/** Most MIME parts (leaves and containers) parsed in one message; the rest are ignored. */
export const MAX_MIME_PARTS = 512;
/**
 * Largest header block, in octets. A larger top-level header section is refused; in a MIME
 * part header, fields beyond it are ignored.
 */
export const MAX_HEADER_BYTES = 256 * 1024;
/** Most header fields in one header block, with the same consequences as MAX_HEADER_BYTES. */
export const MAX_HEADER_FIELDS = 2_000;

/** Non-registered warning added, with `body-truncated`, when a body limit above was reached. */
export const LIMIT_WARNING = "x_aecsts_limit-reached";

/**
 * Headers RFC 5322 or MIME allow only once. A second occurrence, in the message header or in
 * a MIME part header, is ignored and adds `duplicate-header` (AECS-1 §4.2).
 */
export const SINGLE_INSTANCE_HEADERS = [
  "from", "sender", "reply-to", "to", "cc", "bcc", "subject", "date", "message-id", "in-reply-to", "references",
  "mime-version", "content-type", "content-transfer-encoding", "content-disposition",
] as const;

/**
 * The top-level header section is larger than MAX_HEADER_BYTES or has more than
 * MAX_HEADER_FIELDS fields. Normalisation fails rather than derive identifiers or a date from a
 * truncated header section (AECS-1 §4.3.2).
 */
export class HeaderLimitError extends Error {
  constructor(readonly limit: "header-bytes" | "header-fields") {
    super(
      limit === "header-bytes"
        ? `header section exceeds ${MAX_HEADER_BYTES} octets; refusing to normalise a truncated header section`
        : `header section exceeds ${MAX_HEADER_FIELDS} fields; refusing to normalise a truncated header section`,
    );
    this.name = "HeaderLimitError";
  }
}

/** Add `duplicate-header` when a single-instance header occurs more than once in `headers`. */
export function checkDuplicateHeaders(headers: HeaderField[], warnings: Warnings): void {
  const seen = new Set<string>();
  for (const { name } of headers) {
    if (!(SINGLE_INSTANCE_HEADERS as readonly string[]).includes(name)) continue;
    if (seen.has(name)) {
      warnings.add("duplicate-header");
      return;
    }
    seen.add(name);
  }
}

export interface HeaderField {
  /** Lowercased field name. */
  name: string;
  /** Unfolded value, decoded from UTF-8 (or windows-1252 when the octets are not UTF-8). */
  value: string;
}

export interface MimePart {
  headers: HeaderField[];
  /** Lowercased `type/subtype`. */
  contentType: string;
  params: Record<string, string>;
  disposition: string | null;
  dispositionParams: Record<string, string>;
  /** Body octets as received (still transfer-encoded). */
  body: Uint8Array;
  children: MimePart[];
  /** True when the part is a multipart that could not be split into parts. */
  malformed: boolean;
  decodedBody?: Uint8Array;
  decodedText?: Decoded;
}

export class Warnings {
  readonly list: string[] = [];
  add(warning: string): void {
    if (!this.list.includes(warning)) this.list.push(warning);
  }
  has(warning: string): boolean {
    return this.list.includes(warning);
  }
}

interface Budget {
  parts: number;
}

// --- lines -----------------------------------------------------------------------------

/** Each line in bytes[start, end): content start, content end (CR LF excluded), next line start. */
function* lines(bytes: Uint8Array, start: number, end: number): Generator<[number, number, number]> {
  let pos = start;
  while (pos < end) {
    let lf = bytes.indexOf(0x0a, pos);
    if (lf < 0 || lf >= end) lf = end;
    let contentEnd = lf;
    if (contentEnd > pos && bytes[contentEnd - 1] === 0x0d) contentEnd -= 1;
    yield [pos, contentEnd, Math.min(lf + 1, end)];
    pos = lf + 1;
  }
}

const encoder = new TextEncoder();

function append(target: number[], bytes: Uint8Array): void {
  for (const byte of bytes) target.push(byte);
}

// --- headers ---------------------------------------------------------------------------

/**
 * Unfold a header value: a CRLF or bare LF before a space or tab is removed (RFC 5322 §2.2.3).
 * A line ends only at CRLF or bare LF, so a bare CR is part of the value and stays (AECS-1 §4.2).
 */
function unfold(value: string): string {
  return value.replace(/\r?\n(?=[ \t])/g, "");
}

/**
 * Split a header block from its body. Returns the fields and where the body starts.
 *
 * With `top`, the block is the message's own header section, and a block past
 * MAX_HEADER_BYTES or MAX_HEADER_FIELDS throws HeaderLimitError. Otherwise (a MIME part
 * header) the fields past the limit are ignored and `body-truncated` is added.
 */
export function parseHeaderBlock(
  bytes: Uint8Array,
  start: number,
  end: number,
  warnings: Warnings,
  top = false,
): { headers: HeaderField[]; bodyStart: number } {
  const raw: Array<[number, number]> = []; // byte ranges of logical fields
  let bodyStart = end;
  let limited = false;
  const limit = (kind: HeaderLimitError["limit"]) => {
    if (top) throw new HeaderLimitError(kind);
    limited = true;
  };
  for (const [lineStart, lineEnd, next] of lines(bytes, start, end)) {
    if (lineEnd === lineStart) {
      bodyStart = next;
      break;
    }
    if (lineStart === 0 && isMboxSeparator(bytes, lineStart, lineEnd)) continue;
    const first = bytes[lineStart]!;
    const continuation = (first === 0x20 || first === 0x09) && raw.length > 0;
    if (!continuation && !isFieldLine(bytes, lineStart, lineEnd)) {
      // A line that is neither a field nor a continuation ends the header block.
      warnings.add("malformed-mime");
      bodyStart = lineStart;
      break;
    }
    // The bound covers every octet of the section, continuation lines included, so no single
    // field (a long References, say) is ever cut short.
    if (!limited && lineEnd - start > MAX_HEADER_BYTES) limit("header-bytes");
    if (continuation) {
      if (!limited) raw[raw.length - 1]![1] = lineEnd;
      continue;
    }
    if (!limited && raw.length >= MAX_HEADER_FIELDS) limit("header-fields");
    if (!limited) raw.push([lineStart, lineEnd]);
  }
  if (limited) {
    warnings.add("body-truncated");
    warnings.add(LIMIT_WARNING);
  }
  const headers: HeaderField[] = [];
  for (const [fieldStart, fieldEnd] of raw) {
    const decoded = decodeUtf8OrWindows1252(bytes.subarray(fieldStart, fieldEnd));
    if (decoded.fallback) warnings.add("charset-fallback");
    const colon = decoded.text.indexOf(":");
    headers.push({
      name: decoded.text.slice(0, colon).trim().toLowerCase(),
      // Only the blanks around the value: a bare CR or other character stays (AECS-1 §4.2).
      value: unfold(decoded.text.slice(colon + 1)).replace(/^[ \t]+|[ \t]+$/g, ""),
    });
  }
  return { headers, bodyStart };
}

/** An mbox "From " separator line at the very start of a message (not a header field). */
function isMboxSeparator(bytes: Uint8Array, start: number, end: number): boolean {
  return end - start > 5 && bytes[start] === 0x46 && bytes[start + 1] === 0x72 && bytes[start + 2] === 0x6f &&
    bytes[start + 3] === 0x6d && bytes[start + 4] === 0x20;
}

/** A field line: one or more printable non-colon ASCII characters, optional WSP, then a colon. */
function isFieldLine(bytes: Uint8Array, start: number, end: number): boolean {
  let i = start;
  while (i < end && bytes[i]! > 0x20 && bytes[i]! < 0x7f && bytes[i] !== 0x3a) i++;
  if (i === start) return false;
  while (i < end && (bytes[i] === 0x20 || bytes[i] === 0x09)) i++;
  return i < end && bytes[i] === 0x3a;
}

export function firstHeader(headers: HeaderField[], name: string): string | null {
  for (const field of headers) if (field.name === name) return field.value;
  return null;
}

// --- parameters (RFC 2045, RFC 2231) ------------------------------------------------------

/** Split a structured value on `;` outside quoted strings and comments. */
function splitParams(value: string): string[] {
  const out: string[] = [];
  let current = "";
  let quoted = false;
  let depth = 0;
  for (let i = 0; i < value.length; i++) {
    const ch = value[i]!;
    if (quoted) {
      if (ch === "\\" && i + 1 < value.length) {
        current += value[++i];
        continue;
      }
      if (ch === '"') quoted = false;
      else current += ch;
      continue;
    }
    if (depth) {
      if (ch === "\\") i++;
      else if (ch === "(") depth++;
      else if (ch === ")") depth--;
      continue;
    }
    if (ch === '"') quoted = true;
    else if (ch === "(") depth++;
    else if (ch === ";") {
      out.push(current);
      current = "";
    } else current += ch;
  }
  out.push(current);
  return out;
}

/** Parse `type/subtype; a=b; c*=utf-8''%E2%82%AC` into a lowercased value and decoded params. */
export function parseStructured(value: string | null, warnings: Warnings): {
  value: string;
  params: Record<string, string>;
} {
  const pieces = splitParams(value ?? "");
  const head = (pieces.shift() ?? "").trim().toLowerCase();
  const simple = new Map<string, string>();
  const extended = new Map<string, Array<{ index: number; encoded: boolean; text: string }>>();
  for (const piece of pieces) {
    const eq = piece.indexOf("=");
    if (eq <= 0) continue;
    const key = piece.slice(0, eq).trim().toLowerCase();
    const text = piece.slice(eq + 1).trim();
    const parts = /^([^*]+)(?:\*(\d{1,3}))?(\*)?$/.exec(key);
    if (!parts) continue;
    const name = parts[1]!;
    if (parts[2] === undefined && parts[3] === undefined) {
      if (!simple.has(name)) simple.set(name, text);
      continue;
    }
    const list = extended.get(name) ?? [];
    if (list.length < 64) list.push({ index: Number(parts[2] ?? 0), encoded: parts[3] === "*", text });
    extended.set(name, list);
  }
  const params: Record<string, string> = {};
  for (const [key, text] of simple) params[key] = text;
  for (const [name, list] of extended) {
    list.sort((a, b) => a.index - b.index);
    let charset: string | null = null;
    const bytes: number[] = [];
    list.forEach((segment, position) => {
      let text = segment.text;
      if (segment.encoded && position === 0) {
        const quote = text.indexOf("'");
        const second = quote >= 0 ? text.indexOf("'", quote + 1) : -1;
        if (second >= 0) {
          charset = text.slice(0, quote) || null;
          text = text.slice(second + 1);
        }
      }
      if (segment.encoded) {
        for (let i = 0; i < text.length; i++) {
          if (text[i] === "%" && /^[0-9a-f]{2}$/i.test(text.slice(i + 1, i + 3))) {
            bytes.push(Number.parseInt(text.slice(i + 1, i + 3), 16));
            i += 2;
          } else append(bytes, encoder.encode(text[i]));
        }
      } else append(bytes, encoder.encode(text));
    });
    const decoded = decodeBytes(Uint8Array.from(bytes), charset);
    if (decoded.fallback && charset) warnings.add("charset-fallback");
    params[name] = decoded.text;
  }
  return { value: head, params };
}

// --- encoded words (RFC 2047) ------------------------------------------------------------

const ENCODED_WORD = /=\?([^?\s]+)\?([bBqQ])\?([^?\s]*)\?=/g;

/** Decode RFC 2047 encoded words. Adjacent words (whitespace between) are joined. */
export function decodeEncodedWords(value: string, warnings?: Warnings): string {
  if (!value.includes("=?")) return value;
  let out = "";
  let last = 0;
  let pending: { charset: string; bytes: number[] } | null = null;
  const flush = () => {
    if (!pending) return;
    const decoded = decodeBytes(Uint8Array.from(pending.bytes), pending.charset);
    if (decoded.fallback) warnings?.add("charset-fallback");
    out += decoded.text;
    pending = null;
  };
  for (const match of value.matchAll(ENCODED_WORD)) {
    const between = value.slice(last, match.index);
    if (!(pending && /^[ \t]*$/.test(between))) {
      flush();
      out += between;
    }
    const charset = match[1]!.split("*")[0]!.toLowerCase();
    const bytes = match[2]!.toLowerCase() === "b" ? decodeBase64Text(match[3]!) : decodeQWord(match[3]!);
    if (pending && (pending as { charset: string }).charset === charset) {
      append((pending as { bytes: number[] }).bytes, bytes);
    } else {
      flush();
      pending = { charset, bytes: Array.from(bytes) };
    }
    last = match.index! + match[0].length;
  }
  flush();
  return out + value.slice(last);
}

function decodeQWord(text: string): Uint8Array {
  const out: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]!;
    if (ch === "_") out.push(0x20);
    else if (ch === "=" && /^[0-9a-f]{2}$/i.test(text.slice(i + 1, i + 3))) {
      out.push(Number.parseInt(text.slice(i + 1, i + 3), 16));
      i += 2;
    } else append(out, encoder.encode(ch));
  }
  return Uint8Array.from(out);
}

// --- transfer encodings -------------------------------------------------------------------

const BASE64 = new Int16Array(256).fill(-1);
"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
  .split("")
  .forEach((ch, index) => {
    BASE64[ch.charCodeAt(0)] = index;
  });
BASE64["-".charCodeAt(0)] = 62; // URL-safe alphabet, tolerated
BASE64["_".charCodeAt(0)] = 63;

/** Lenient base64: characters outside the alphabet are skipped; decoding stops at padding. */
export function decodeBase64(input: Uint8Array): Uint8Array {
  const out = new Uint8Array(Math.floor((input.length * 3) / 4) + 3);
  let length = 0;
  let buffer = 0;
  let bits = 0;
  for (let i = 0; i < input.length; i++) {
    const byte = input[i]!;
    if (byte === 0x3d) {
      // "=" padding ends a quantum; a later quantum (concatenated base64) restarts cleanly.
      buffer = 0;
      bits = 0;
      continue;
    }
    const value = BASE64[byte]!;
    if (value < 0) continue;
    buffer = ((buffer << 6) | value) & 0xffffff;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out[length++] = (buffer >> bits) & 0xff;
    }
  }
  return out.subarray(0, length);
}

function decodeBase64Text(text: string): Uint8Array {
  return decodeBase64(encoder.encode(text));
}

const HEX = (byte: number): number => {
  if (byte >= 0x30 && byte <= 0x39) return byte - 0x30;
  if (byte >= 0x41 && byte <= 0x46) return byte - 0x37;
  if (byte >= 0x61 && byte <= 0x66) return byte - 0x57;
  return -1;
};

/** Lenient quoted-printable: soft breaks removed, `=XX` decoded, other `=` kept literally. */
export function decodeQuotedPrintable(input: Uint8Array): Uint8Array {
  const out = new Uint8Array(input.length);
  let length = 0;
  for (let i = 0; i < input.length; i++) {
    const byte = input[i]!;
    if (byte !== 0x3d) {
      out[length++] = byte;
      continue;
    }
    let j = i + 1;
    while (j < input.length && (input[j] === 0x20 || input[j] === 0x09)) j++;
    if (j < input.length && (input[j] === 0x0a || (input[j] === 0x0d && input[j + 1] === 0x0a))) {
      i = input[j] === 0x0d ? j + 1 : j; // soft line break
      continue;
    }
    if (j >= input.length) {
      i = j;
      continue;
    }
    const high = HEX(input[i + 1] ?? 0);
    const low = HEX(input[i + 2] ?? 0);
    if (high >= 0 && low >= 0) {
      out[length++] = (high << 4) | low;
      i += 2;
    } else out[length++] = byte;
  }
  return out.subarray(0, length);
}

export function decodedBody(part: MimePart): Uint8Array {
  if (part.decodedBody) return part.decodedBody;
  const encoding = (firstHeader(part.headers, "content-transfer-encoding") ?? "").trim().toLowerCase();
  part.decodedBody =
    encoding === "base64"
      ? decodeBase64(part.body)
      : encoding === "quoted-printable"
        ? decodeQuotedPrintable(part.body)
        : part.body;
  return part.decodedBody;
}

// --- tree ---------------------------------------------------------------------------------

/**
 * Parse a whole message into a MIME tree. Throws HeaderLimitError when the top-level header
 * section is past a header limit; otherwise never throws for byte input.
 */
export function parseMime(bytes: Uint8Array, warnings: Warnings): MimePart {
  return parsePart(bytes, 0, bytes.length, 0, null, { parts: 0 }, warnings);
}

function parsePart(
  bytes: Uint8Array,
  start: number,
  end: number,
  depth: number,
  parentType: string | null,
  budget: Budget,
  warnings: Warnings,
): MimePart {
  budget.parts += 1;
  const { headers, bodyStart } = parseHeaderBlock(bytes, start, end, warnings, depth === 0 && parentType === null);
  checkDuplicateHeaders(headers, warnings);
  const type = parseStructured(firstHeader(headers, "content-type"), warnings);
  let contentType = /^[!#$%&'*+.^_`|~0-9a-z-]+\/[!#$%&'*+.^_`|~0-9a-z-]+$/.test(type.value) ? type.value : "";
  if (!contentType) {
    if (type.value) warnings.add("malformed-mime");
    contentType = parentType === "multipart/digest" ? "message/rfc822" : "text/plain";
  }
  const disposition = parseStructured(firstHeader(headers, "content-disposition"), warnings);
  const part: MimePart = {
    headers,
    contentType,
    params: contentType === type.value ? type.params : {},
    disposition: disposition.value || null,
    dispositionParams: disposition.params,
    body: bytes.subarray(bodyStart, end),
    children: [],
    malformed: false,
  };
  if (!contentType.startsWith("multipart/")) return part;

  const boundary = part.params.boundary;
  if (!boundary || boundary.length > 200) {
    part.malformed = true;
    warnings.add("malformed-mime");
    return part;
  }
  if (depth >= MAX_MIME_DEPTH) {
    // A body limit, not malformed structure: the nested content is kept as one opaque part.
    part.malformed = true;
    warnings.add("body-truncated");
    warnings.add(LIMIT_WARNING);
    return part;
  }
  const ranges = splitMultipart(bytes, bodyStart, end, encoder.encode(boundary), warnings);
  let truncated = false;
  for (const [childStart, childEnd] of ranges) {
    if (budget.parts >= MAX_MIME_PARTS) {
      truncated = true;
      warnings.add("body-truncated");
      warnings.add(LIMIT_WARNING);
      break;
    }
    part.children.push(parsePart(bytes, childStart, childEnd, depth + 1, contentType, budget, warnings));
  }
  if (!part.children.length && !truncated) {
    part.malformed = true;
    warnings.add("malformed-mime");
  }
  return part;
}

/** Body-part ranges between `--boundary` delimiter lines; preamble and epilogue dropped. */
function splitMultipart(
  bytes: Uint8Array,
  start: number,
  end: number,
  boundary: Uint8Array,
  warnings: Warnings,
): Array<[number, number]> {
  const ranges: Array<[number, number]> = [];
  let partStart = -1;
  let closed = false;
  let previousLineEnd = start; // where the line break before the current line begins
  for (const [lineStart, lineEnd, next] of lines(bytes, start, end)) {
    const kind = delimiter(bytes, lineStart, lineEnd, boundary);
    if (kind) {
      if (partStart >= 0) ranges.push([partStart, Math.max(partStart, previousLineEnd)]);
      if (kind === "close") {
        closed = true;
        break;
      }
      partStart = next;
    }
    previousLineEnd = lineEnd;
  }
  if (!closed) {
    if (partStart >= 0) ranges.push([partStart, end]);
    warnings.add("malformed-mime");
  }
  return ranges;
}

function delimiter(bytes: Uint8Array, start: number, end: number, boundary: Uint8Array): "open" | "close" | null {
  if (end - start < boundary.length + 2 || bytes[start] !== 0x2d || bytes[start + 1] !== 0x2d) return null;
  for (let i = 0; i < boundary.length; i++) if (bytes[start + 2 + i] !== boundary[i]) return null;
  let i = start + 2 + boundary.length;
  let kind: "open" | "close" = "open";
  if (bytes[i] === 0x2d && bytes[i + 1] === 0x2d) {
    kind = "close";
    i += 2;
  }
  for (; i < end; i++) if (bytes[i] !== 0x20 && bytes[i] !== 0x09) return null;
  return kind;
}

// --- body selection (AECS-1 §4.3.2) ------------------------------------------------------

export function filenameOf(part: MimePart, warnings?: Warnings): string {
  const name = part.dispositionParams.filename ?? part.params.name ?? "";
  return decodeEncodedWords(name, warnings).replace(/[\r\n]+/g, "").trim();
}

function isTextLeaf(part: MimePart): boolean {
  return (
    (part.contentType === "text/plain" || part.contentType === "text/html") &&
    part.disposition !== "attachment" &&
    !filenameOf(part)
  );
}

/** Decode a text leaf: transfer encoding, charset, LF line endings, RFC 3676 unflowing. */
export function leafText(part: MimePart): Decoded {
  if (part.decodedText) return part.decodedText;
  const decoded = decodeBytes(decodedBody(part), part.params.charset);
  let text = decoded.text.replace(/\r\n?/g, "\n");
  if (part.contentType === "text/plain" && (part.params.format ?? "").toLowerCase() === "flowed") {
    text = unflow(text, (part.params.delsp ?? "").toLowerCase() === "yes");
  }
  part.decodedText = { text, fallback: decoded.fallback };
  return part.decodedText;
}

/** Undo RFC 3676 format=flowed: join soft line breaks, keep the quote depth. */
export function unflow(text: string, delsp = false): string {
  const out: string[] = [];
  let pending: [number, string] | null = null;
  const quote = (depth: number, body: string) => (depth ? ">".repeat(depth) + (body ? " " : "") + body : body);
  for (const line of text.split("\n")) {
    let depth = 0;
    while (line[depth] === ">") depth++;
    let body = line.slice(depth);
    if (body.startsWith(" ")) body = body.slice(1); // space-stuffing
    const soft = body.endsWith(" ") && body !== "-- ";
    if (soft && delsp) body = body.slice(0, -1);
    if (pending && pending[0] === depth) body = pending[1] + body;
    else if (pending) out.push(quote(pending[0], pending[1]));
    pending = null;
    if (soft) pending = [depth, body];
    else out.push(quote(depth, body));
  }
  if (pending) out.push(quote(pending[0], pending[1]));
  return out.join("\n");
}

export interface SelectedBody {
  /** Selected text leaves in order. */
  leaves: Array<{ kind: "plain" | "html"; text: string; raw: string }>;
  /** First selected text/html leaf. */
  html: string | null;
  /** First unselected text/html alternative. */
  alternativeHtml: string | null;
  /** First unselected text/plain alternative. */
  alternativePlain: string | null;
  attachments: MimePart[];
}

export function selectBody(root: MimePart, warnings: Warnings): SelectedBody {
  const body: SelectedBody = { leaves: [], html: null, alternativeHtml: null, alternativePlain: null, attachments: [] };
  walk(root, body, warnings, true);
  return body;
}

function containsText(part: MimePart, subtype: "plain" | "html", depth: number): boolean {
  if (depth > MAX_MIME_DEPTH || part.contentType.startsWith("message/")) return false;
  if (part.contentType.startsWith("multipart/")) {
    return part.children.some((child) => containsText(child, subtype, depth + 1));
  }
  if (part.contentType !== `text/${subtype}` || !isTextLeaf(part)) return false;
  return subtype === "html" || leafText(part).text.trim() !== "";
}

function walk(part: MimePart, body: SelectedBody, warnings: Warnings, selected: boolean, depth = 0): void {
  const type = part.contentType;
  if (type.startsWith("message/")) {
    body.attachments.push(part); // not descended into
    return;
  }
  if (type.startsWith("multipart/")) {
    if (part.malformed && !part.children.length) {
      body.attachments.push(part);
      return;
    }
    const children = part.children;
    const subtype = type.slice("multipart/".length);
    if (!selected) {
      for (const child of children) walk(child, body, warnings, false, depth + 1);
    } else if (subtype === "alternative") {
      const chosen =
        children.find((child) => containsText(child, "plain", depth + 1)) ??
        children.find((child) => containsText(child, "html", depth + 1));
      for (const child of children) walk(child, body, warnings, child === chosen, depth + 1);
    } else if (subtype === "signed") {
      walk(children[0]!, body, warnings, true, depth + 1); // the signature part is not an attachment
    } else if (subtype === "encrypted") {
      body.attachments.push(part);
    } else {
      for (const child of children) walk(child, body, warnings, true, depth + 1);
    }
    return;
  }
  if (isTextLeaf(part)) {
    const decoded = leafText(part);
    if (selected) {
      if (decoded.fallback) warnings.add("charset-fallback");
      const kind = type === "text/html" ? "html" : "plain";
      const raw = decodeBytes(decodedBody(part), part.params.charset).text;
      body.leaves.push({ kind, text: decoded.text, raw });
      if (kind === "html" && body.html === null) body.html = decoded.text;
    } else if (type === "text/html" && body.alternativeHtml === null) {
      body.alternativeHtml = decoded.text;
    } else if (type === "text/plain" && body.alternativePlain === null) {
      body.alternativePlain = decoded.text;
    }
    return;
  }
  body.attachments.push(part);
}
