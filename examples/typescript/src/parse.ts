import { addressParser } from "postal-mime";
import { buildAttachmentContext } from "./attachments.js";
import { buildSegments, cleanBody, type CleanResult, deriveForAI, makeForAI, removeInvisibleCharacters } from "./content.js";
import { renderHtml } from "./html.js";
import {
  HeaderLimitError,
  type MimePart,
  Warnings,
  checkDuplicateHeaders,
  decodeEncodedWords,
  decodedBody,
  filenameOf,
  firstHeader,
  parseHeaderBlock,
  parseMime,
  selectBody,
} from "./mime.js";
import {
  extractMessageIds,
  generatedMessageId,
  normalizeDate,
  resolveThreadIdWithSource,
  toIsoUtcSeconds,
  trimWhiteSpace,
  validMessageId,
} from "./threading.js";
import type {
  Address,
  Attachment,
  AttachmentError,
  ForAIOptions,
  NormalizedEmail,
  ParseOptions,
  ParsedEmail,
  RawHeaders,
  ThreadIdSource,
} from "./types.js";

export type EmailSource =
  | string
  | ArrayBuffer
  | Uint8Array
  | ReadableStream<Uint8Array>
  | { raw: ReadableStream<Uint8Array> };

/** processing.producer for objects this package produces. Kept in step with package.json. */
export const PRODUCER = { name: "@mvrx/aecs", version: "0.3.0" } as const;

const DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024;
/** Non-registered warning: an internal error was caught and a minimal object returned. */
const INTERNAL_ERROR = "x_aecsts_internal-error";

/**
 * Normalise one RFC 5322 message into a NormalizedEmail (AECS-1 §3, §4).
 *
 * Malformed or hostile input never throws: what cannot be determined is left null and each
 * fallback is recorded in processing.warnings. It rejects only for a stream longer than
 * maxBodyBytes, a failing user callback (cleaner, threadIdResolver), or a top-level header
 * section past MAX_HEADER_BYTES or MAX_HEADER_FIELDS (HeaderLimitError): AECS-1 §4.3.2 says to
 * fail rather than derive messageId, threadId or metadata.date from a truncated header section.
 */
export async function parse(source: EmailSource, options: ParseOptions = {}): Promise<ParsedEmail> {
  const raw = await sourceToBytes(source, options.maxBodyBytes ?? DEFAULT_MAX_BODY_BYTES);
  const warnings = new Warnings();
  let built: Built;
  try {
    built = await build(raw, options, warnings);
  } catch (error) {
    if (error instanceof CallbackError) throw error.cause;
    if (error instanceof HeaderLimitError) throw error;
    warnings.add("malformed-mime");
    warnings.add(INTERNAL_ERROR);
    built = await minimal(raw, options, warnings);
  }
  const { email, lines } = built;

  const attachmentErrors: AttachmentError[] = [];
  email.processing.x_attachmentErrors = attachmentErrors;
  if (options.onAttachment) {
    for (const attachment of email.attachments) {
      try {
        await options.onAttachment(attachment, { messageId: email.messageId });
      } catch (error) {
        attachmentErrors.push({
          filename: attachment.filename,
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }
  }

  // Rendering for a model (wrapper, attachment text) happens here, never in the stored object.
  Object.defineProperty(email, "forAI", {
    enumerable: false,
    value: (forAIOptions: ForAIOptions = {}) => {
      const merged = { ...options, ...forAIOptions };
      let out = makeForAI(email.content.clean, email, merged, lines) ?? "";
      if (options.attachmentsInForAI) {
        const attachmentContext = buildAttachmentContext(email.attachments, options.attachmentsForAIOptions);
        if (attachmentContext) out = out ? `${out}\n\n${attachmentContext}` : attachmentContext;
      }
      return out;
    },
  });

  return email as ParsedEmail;
}

interface Built {
  email: NormalizedEmail;
  lines: CleanResult["lines"];
}

/** Wraps an error thrown by a user callback, so it is rethrown rather than absorbed. */
class CallbackError extends Error {
  constructor(readonly cause: unknown) {
    super("callback failed");
  }
}

async function build(raw: Uint8Array, options: ParseOptions, warnings: Warnings): Promise<Built> {
  // parseMime adds duplicate-header for the message header and every MIME part header.
  const root = parseMime(raw, warnings);
  const headers = root.headers;
  const header = (name: string) => firstHeader(headers, name);

  const ownMessageId = validMessageId(header("message-id"));
  const messageId = ownMessageId ?? (await generatedMessageId(raw));
  if (!ownMessageId) warnings.add("message-id-synthesized");
  const date = normalizeDate(header("date"));
  if (header("date") !== null && date.date === null) warnings.add("date-unparseable");

  const from = firstMailbox(header("from"), warnings);
  const subject = decodedHeader(header("subject"), warnings);
  const references = extractMessageIds(header("references"));
  const inReplyToIds = extractMessageIds(header("in-reply-to"));
  const { threadId, threadIdSource } = await threadIdFor(
    {
      messageId: header("message-id"),
      // AECS-1 §5.2: threading tests the whole In-Reply-To value; the stored value is its first ID.
      inReplyTo: header("in-reply-to"),
      references,
      from: from?.email ?? null,
      subject,
      date: date.date,
    },
    options,
  );

  const body = selectBody(root, warnings);
  let text: string | null = null;
  let rawBody: string | null = null;
  let textSource: "text/plain" | "text/html" | null = null;
  let hidden = false;
  if (body.leaves.length) {
    text = body.leaves
      .map((leaf) => {
        if (leaf.kind === "plain") return leaf.text;
        const rendered = renderHtml(leaf.text);
        hidden ||= rendered.hidden;
        return rendered.text;
      })
      .join("\n\n");
    rawBody = body.leaves.map((leaf) => leaf.raw).join("\n\n");
    textSource = body.leaves.some((leaf) => leaf.kind === "html") ? "text/html" : "text/plain";
  } else {
    warnings.add("opaque-body");
  }
  const html = body.html ?? (textSource === "text/plain" ? body.alternativeHtml : null);
  if (textSource === "text/plain" && body.alternativeHtml !== null) {
    const alternative = renderHtml(body.alternativeHtml);
    hidden ||= alternative.hidden;
    if (mismatch(text ?? "", alternative.text)) warnings.add("alternative-mismatch");
  } else if (textSource === "text/html" && body.alternativePlain !== null) {
    if (mismatch(body.alternativePlain, text ?? "")) warnings.add("alternative-mismatch");
  }
  if (hidden) warnings.add("hidden-content");

  const cleaned = await clean(text, options);
  const derived = deriveForAI(cleaned.clean, options.forAIMaxChars ?? 8_000, cleaned.lines);

  const attachments = body.attachments.map((part, index) => toAttachment(part, `${messageId}:${index}`, warnings));
  const forward = cleaned.clean === null ? null : isForward(cleaned);
  const { rawFull, rawFullEncoding } = encodeRawFull(raw);

  const email: NormalizedEmail = {
    messageId,
    threadId,
    metadata: {
      from,
      sender: addresses(header("sender"))[0] ?? null,
      replyTo: addresses(header("reply-to")),
      to: addresses(header("to")),
      cc: addresses(header("cc")),
      bcc: addresses(header("bcc")),
      subject,
      date: date.date,
      timestamp: date.timestamp,
      receivedAt: instant(options.receivedAt),
      autoSubmitted: autoSubmitted(header("auto-submitted")),
      listId: listId(decodedHeader(header("list-id"), warnings)),
    },
    content: {
      rawFull,
      rawFullEncoding,
      raw: rawBody,
      html,
      text,
      clean: cleaned.clean,
      forAI: derived.forAI,
      ...(cleaned.clean !== null && !cleaned.fallback && !options.cleaner ? { segments: buildSegments(cleaned.lines) } : {}),
    },
    thread: {
      // AECS-1 §4.4: position needs the whole thread; EmailThread.from() sets it.
      position: null,
      inReplyTo: inReplyToIds[0] ?? null,
      references,
      ...(threadIdSource ? { threadIdSource } : {}),
    },
    attachments,
    signals: {
      isReply: inReplyToIds.length > 0 || references.length > 0,
      ...(forward === null ? {} : { isForward: forward }),
      hasListUnsubscribe: header("list-unsubscribe") !== null,
    },
    security: {
      // A fact this producer computed itself, over exactly the octets of rawFull (AECS-1 §4.8).
      sourceDigest: { alg: "sha-256", value: await sha256Hex(raw) },
    },
    processing: processing(options, warnings, {
      textSource,
      ...(cleaned.fallback ? { cleanFallback: true } : {}),
      ...(derived.truncated ? { forAITruncated: true } : {}),
    }),
  };
  return { email, lines: options.cleaner ? [] : cleaned.lines };
}

/** The smallest conformant object, from the top-level headers alone. */
async function minimal(raw: Uint8Array, options: ParseOptions, warnings: Warnings): Promise<Built> {
  let headers: ReturnType<typeof parseHeaderBlock>["headers"] = [];
  try {
    headers = parseHeaderBlock(raw, 0, raw.length, new Warnings(), true).headers;
  } catch (error) {
    if (error instanceof HeaderLimitError) throw error;
    headers = [];
  }
  checkDuplicateHeaders(headers, warnings);
  const header = (name: string) => firstHeader(headers, name);
  const ownMessageId = validMessageId(header("message-id"));
  const messageId = ownMessageId ?? (await generatedMessageId(raw));
  if (!ownMessageId) warnings.add("message-id-synthesized");
  const date = normalizeDate(header("date"));
  if (header("date") !== null && date.date === null) warnings.add("date-unparseable");
  let from: Address | null = null;
  let subject: string | null = null;
  try {
    from = firstMailbox(header("from"), warnings);
    subject = decodedHeader(header("subject"), warnings);
  } catch {
    // Leave them null.
  }
  const references = extractMessageIds(header("references"));
  const { threadId, threadIdSource } = await threadIdFor(
    {
      messageId: header("message-id"),
      inReplyTo: header("in-reply-to"),
      references,
      from: from?.email ?? null,
      subject,
      date: date.date,
    },
    options,
  );
  const { rawFull, rawFullEncoding } = encodeRawFull(raw);
  const email: NormalizedEmail = {
    messageId,
    threadId,
    metadata: { from, to: [], cc: [], bcc: [], subject, date: date.date, timestamp: date.timestamp },
    content: { rawFull, rawFullEncoding, raw: null, html: null, text: null, clean: null, forAI: null },
    thread: {
      position: null,
      inReplyTo: extractMessageIds(header("in-reply-to"))[0] ?? null,
      references,
      ...(threadIdSource ? { threadIdSource } : {}),
    },
    attachments: [],
    processing: processing(options, warnings, {}),
  };
  return { email, lines: [] };
}

async function threadIdFor(
  headers: RawHeaders,
  options: ParseOptions,
): Promise<{ threadId: string; threadIdSource?: ThreadIdSource }> {
  if (!options.threadIdResolver) return resolveThreadIdWithSource(headers);
  try {
    return { threadId: await options.threadIdResolver(headers) };
  } catch (error) {
    throw new CallbackError(error);
  }
}

async function clean(text: string | null, options: ParseOptions): Promise<CleanResult> {
  if (!options.cleaner || text === null) return cleanBody(text);
  let cleaned: string;
  try {
    cleaned = await options.cleaner(text);
  } catch (error) {
    throw new CallbackError(error);
  }
  const value = removeInvisibleCharacters(cleaned.replace(/\r\n?/g, "\n")).trim();
  // AECS-1 §4.3.1 rule 6: never turn a non-empty body into an empty clean view.
  if (!value && text.trim()) return { clean: removeInvisibleCharacters(text), fallback: true, lines: [] };
  return { clean: value, fallback: false, lines: [] };
}

function processing(
  options: ParseOptions,
  warnings: Warnings,
  extra: Partial<NormalizedEmail["processing"]>,
): NormalizedEmail["processing"] {
  const producer = options.producer === undefined ? { ...PRODUCER } : options.producer;
  return {
    processedAt: toIsoUtcSeconds(new Date()),
    specVersion: options.specVersion ?? "1.2",
    ...(producer ? { producer } : {}),
    ...extra,
    warnings: warnings.list,
  };
}

function isForward(cleaned: CleanResult): boolean {
  if (cleaned.lines.some(([, kind]) => kind === "forwarded")) return true;
  return (cleaned.clean ?? "")
    .split("\n")
    .some((line) => /^(?:[-_]{2,}\s*Forwarded message\s*[-_]{2,}|Begin forwarded message:)$/i.test(line.trim()));
}

// --- headers ------------------------------------------------------------------------------

/**
 * An unstructured header value with encoded words decoded, trimmed with the White_Space set.
 * Decoded text is kept as it is: a CR or LF from an encoded word stays in the value and never
 * starts a header (AECS-1 §4.2, §5.5).
 */
function decodedHeader(value: string | null, warnings: Warnings): string | null {
  if (value === null) return null;
  return trimWhiteSpace(decodeEncodedWords(trimWhiteSpace(value), warnings));
}

/**
 * `metadata.from`: the first mailbox in a `From` value (AECS-1 §4.2), or null.
 *
 * Entries are split on commas outside quoted strings, comments and angle brackets. An entry's
 * addr-spec is the text inside its `<...>`, otherwise the entry with comments removed,
 * trimmed. It is a mailbox only if it has no whitespace or control character and an `@` with a
 * character on each side; other entries are skipped. The rule 4 thread hash uses this address
 * (§5.5), so it is exact and deliberately simple: `MAILER-DAEMON`, `Mailer <>` and `a@` hold no
 * mailbox. `name` is the display name before the `<`, unquoted and decoded, or null.
 */
export function firstMailbox(value: string | null, warnings?: Warnings): Address | null {
  if (value === null) return null;
  for (const entry of splitEntries(value)) {
    const email = entry.angle ?? trimWhiteSpace(entry.outside);
    if (!isMailbox(email)) continue;
    let name: string | null = null;
    if (entry.angle !== null) {
      const display = decodeEncodedWords(trimWhiteSpace(entry.display), warnings);
      name = trimWhiteSpace(display.replace(/[\r\n]+/g, "")) || null;
    }
    return { name, email };
  }
  return null;
}

/** No White_Space or Cc character, and an `@` with a character on each side. */
function isMailbox(value: string): boolean {
  if (/[\p{White_Space}\p{Cc}]/u.test(value)) return false;
  for (let at = value.indexOf("@"); at >= 0; at = value.indexOf("@", at + 1)) {
    if (at > 0 && at < value.length - 1) return true;
  }
  return false;
}

interface FromEntry {
  /** Text inside the entry's first `<...>` outside quotes and comments, or null. */
  angle: string | null;
  /** The entry with comments removed (quoted strings kept as written). */
  outside: string;
  /** Text before the `<`, comments removed, quoted strings unquoted. */
  display: string;
}

/** Split a From value into entries on commas outside quoted strings, comments and `<...>`. */
function splitEntries(value: string): FromEntry[] {
  const entries: FromEntry[] = [];
  let entry: FromEntry & { inAngle: boolean; angleText: string; closed: boolean } = fresh();
  function fresh() {
    return { angle: null, outside: "", display: "", inAngle: false, angleText: "", closed: false };
  }
  const finish = () => {
    entries.push({ angle: entry.closed ? entry.angleText : null, outside: entry.outside, display: entry.display });
    entry = fresh();
  };
  let quoted = false;
  let comment = 0;
  for (let i = 0; i < value.length; i++) {
    const ch = value[i]!;
    if (entry.inAngle) {
      // Inside <...>: everything up to the next ">" is the addr-spec, a comma included.
      // A later <...> in the same entry does not replace the first.
      if (ch === ">") {
        entry.inAngle = false;
        entry.closed = true;
      } else if (!entry.closed) entry.angleText += ch;
      entry.outside += ch;
      continue;
    }
    if (quoted) {
      if (ch === "\\" && i + 1 < value.length) {
        entry.outside += ch + value[i + 1];
        if (!entry.closed) entry.display += value[i + 1];
        i++;
        continue;
      }
      entry.outside += ch;
      if (ch === '"') quoted = false;
      else if (!entry.closed) entry.display += ch;
      continue;
    }
    if (comment) {
      if (ch === "\\") i++;
      else if (ch === "(") comment++;
      else if (ch === ")") comment--;
      continue;
    }
    if (ch === '"') {
      quoted = true;
      entry.outside += ch;
    } else if (ch === "(") comment = 1;
    else if (ch === ",") finish();
    else if (ch === "<") {
      entry.inAngle = true;
      entry.outside += ch;
    } else {
      entry.outside += ch;
      if (!entry.closed) entry.display += ch;
    }
  }
  finish();
  return entries;
}

/** Most mailboxes read from one address header. */
export const MAX_ADDRESSES = 1_000;

/**
 * Mailboxes in an address header; groups are flattened, an empty group contributes nothing.
 * The list is split here in one linear pass, and each mailbox is parsed on its own, so a
 * header with thousands of entries costs linear time.
 */
function addresses(value: string | null): Address[] {
  if (!value) return [];
  const out: Address[] = [];
  for (const chunk of splitAddressList(value)) {
    for (const item of addressParser(chunk, { flatten: true })) {
      // AECS-1 §4.2: the addr-spec as written. Only the fallback thread hash lowercases it.
      const email = trimWhiteSpace((item.address ?? "").replace(/[\r\n]+/g, ""));
      if (!email) continue;
      const name = (item.name ?? "").replace(/[\r\n]+/g, "").trim();
      out.push({ name: name || null, email });
      if (out.length >= MAX_ADDRESSES) return out;
    }
  }
  return out;
}

/** Split an address list on top-level "," and ";", dropping group display names ("Team:"). */
function splitAddressList(value: string): string[] {
  const chunks: string[] = [];
  let current = "";
  let quoted = false;
  let comment = 0;
  let angle = false;
  for (let i = 0; i < value.length; i++) {
    const ch = value[i]!;
    if (quoted) {
      current += ch;
      if (ch === "\\" && i + 1 < value.length) current += value[++i];
      else if (ch === '"') quoted = false;
      continue;
    }
    if (comment) {
      current += ch;
      if (ch === "\\" && i + 1 < value.length) current += value[++i];
      else if (ch === "(") comment++;
      else if (ch === ")") comment--;
      continue;
    }
    if (ch === '"') quoted = true;
    else if (ch === "(") comment = 1;
    else if (ch === "<") angle = true;
    else if (ch === ">") angle = false;
    else if (!angle && (ch === "," || ch === ";")) {
      if (current.trim()) chunks.push(current);
      current = "";
      if (chunks.length >= MAX_ADDRESSES) return chunks;
      continue;
    } else if (!angle && ch === ":") {
      current = ""; // a group's display name
      continue;
    }
    current += ch;
  }
  if (current.trim()) chunks.push(current);
  return chunks;
}

function autoSubmitted(value: string | null): string | null {
  if (value === null) return null;
  return value.split(";")[0]!.trim().toLowerCase() || null;
}

function listId(value: string | null): string | null {
  const match = value === null ? null : /<([^<>]*)>/.exec(value);
  return match ? match[1]!.trim() || null : null;
}

/** A transport receipt time as an AECS-1 §6 instant, or null. Never derived from Date. */
function instant(value: ParseOptions["receivedAt"]): string | null {
  if (value === null || value === undefined) return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : toIsoUtcSeconds(value);
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    const date = new Date(Math.floor(value) * 1000);
    return Number.isNaN(date.getTime()) ? null : toIsoUtcSeconds(date);
  }
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) return value;
  return normalizeDate(value).date;
}

// --- body -----------------------------------------------------------------------------------

function words(text: string): string[] {
  return (text.toLowerCase().match(/[\p{L}\p{N}_]+/gu) ?? []).slice(0, 5_000);
}

/** True when two alternatives' visible words differ materially (AECS-1 §7.1). */
function mismatch(plain: string, htmlText: string): boolean {
  const a = words(plain);
  const b = words(htmlText);
  if (!a.length || !b.length) return Boolean(a.length) !== Boolean(b.length);
  const counts = new Map<string, number>();
  for (const word of a) counts.set(word, (counts.get(word) ?? 0) + 1);
  let matches = 0;
  for (const word of b) {
    const left = counts.get(word) ?? 0;
    if (left > 0) {
      matches++;
      counts.set(word, left - 1);
    }
  }
  return (2 * matches) / (a.length + b.length) < 0.6;
}

function toAttachment(part: MimePart, id: string, warnings: Warnings): Attachment {
  const container = part.contentType.startsWith("multipart/") || part.contentType.startsWith("message/");
  // Containers are not transfer-decoded: their size is the body as received.
  const bytes = container ? part.body : decodedBody(part);
  const contentId = firstHeader(part.headers, "content-id");
  let cid = contentId === null ? null : contentId.trim();
  if (cid && cid.startsWith("<") && cid.endsWith(">")) cid = cid.slice(1, -1).trim();
  return {
    id,
    filename: filenameOf(part, warnings),
    contentType: part.contentType,
    size: bytes.byteLength,
    cid: cid || null,
    content: async () => bytes,
  };
}

/** Valid UTF-8 with no 0x00 octet as text, anything else as base64 (AECS-1 §4.3 rawFull fidelity). */
function encodeRawFull(raw: Uint8Array): { rawFull: string; rawFullEncoding: "utf8" | "base64" } {
  try {
    if (raw.includes(0x00)) throw new Error("NUL octet");
    return { rawFull: new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw), rawFullEncoding: "utf8" };
  } catch {
    let binary = "";
    for (let i = 0; i < raw.length; i += 0x8000) {
      binary += String.fromCharCode(...raw.subarray(i, i + 0x8000));
    }
    return { rawFull: btoa(binary), rawFullEncoding: "base64" };
  }
}

async function sha256Hex(input: Uint8Array): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", input as Uint8Array<ArrayBuffer>);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

// --- sources ----------------------------------------------------------------------------------

async function sourceToBytes(source: EmailSource, maxBytes: number): Promise<Uint8Array> {
  if (typeof source === "string") return new TextEncoder().encode(source);
  if (source instanceof Uint8Array) return source;
  if (source instanceof ArrayBuffer) return new Uint8Array(source);
  if (isCloudflareEmail(source)) return streamToBytes(source.raw, maxBytes);
  return streamToBytes(source, maxBytes);
}

function isCloudflareEmail(source: EmailSource): source is { raw: ReadableStream<Uint8Array> } {
  return typeof source === "object" && source !== null && "raw" in source;
}

async function streamToBytes(stream: ReadableStream<Uint8Array>, maxBytes: number): Promise<Uint8Array> {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    if (!value) continue;
    total += value.byteLength;
    if (total > maxBytes) {
      await reader.cancel().catch(() => undefined);
      throw new Error(`email source exceeds maxBodyBytes (${maxBytes})`);
    }
    chunks.push(value);
  }
  const out = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}
