import PostalMime, {
  type Address as PostalAddress,
  type Attachment as PostalAttachment,
  type Email as PostalEmail,
} from "postal-mime";
import { buildAttachmentContext } from "./attachments.js";
import {
  deriveForAI,
  htmlToText,
  makeForAI,
  normalizeText,
  removeInvisibleCharacters,
  stripQuotedChains,
  stripSignature,
} from "./content.js";
import {
  extractMessageIds,
  generatedMessageId,
  normalizeDate,
  normalizeMessageId,
  resolveThreadIdWithSource,
  toIsoUtcSeconds,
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

const DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024;

export async function parse(source: EmailSource, options: ParseOptions = {}): Promise<ParsedEmail> {
  const raw = await sourceToBytes(source, options.maxBodyBytes ?? DEFAULT_MAX_BODY_BYTES);
  const { rawFull, rawFullEncoding } = encodeRawFull(raw);
  const parsed = await PostalMime.parse(raw, { attachmentEncoding: "arraybuffer" });
  const warnings: string[] = [];
  const header = firstHeaders(parsed, warnings);
  const date = normalizeDate(header("date"));
  if (header("date") && date.date === null) warnings.push("date-unparseable");
  const references = extractMessageIds(header("references"));
  // §5.2: the stored value is the first extracted ID; threading tests the whole value.
  const inReplyTo = extractMessageIds(header("in-reply-to"))[0] ?? null;
  const ownMessageId = validOrNull(header("message-id"));
  const messageId = ownMessageId ?? (await generatedMessageId(raw));
  if (!ownMessageId) warnings.push("message-id-synthesized");
  const rawHeaders: RawHeaders = {
    messageId: ownMessageId,
    inReplyTo: normalizeMessageId(header("in-reply-to")),
    references,
    from: firstAddress(parsed.from)?.email ?? null,
    subject: parsed.subject ?? null,
    date: date.date,
  };
  let threadId: string;
  let threadIdSource: ThreadIdSource | undefined;
  if (options.threadIdResolver) {
    threadId = await options.threadIdResolver(rawHeaders);
  } else {
    ({ threadId, threadIdSource } = await resolveThreadIdWithSource(rawHeaders));
  }

  const text = parsed.text ? normalizeText(parsed.text) : parsed.html ? htmlToText(parsed.html) : null;
  // AECS-1 §4.3: raw is the decoded body with quoted history still present.
  const rawBody = parsed.text ?? text;
  const cleaned = text ? await cleanText(text, options.cleaner) : null;
  // AECS-1 §4.3.1: never turn a non-empty body into an empty clean view.
  const cleanFallback = text !== null && text.trim() !== "" && !cleaned;
  const clean = cleanFallback ? text : cleaned || null;
  const forAIMaxChars = options.forAIMaxChars ?? 8_000;
  const derived = deriveForAI(clean, forAIMaxChars);

  const attachments = parsed.attachments.map((attachment, index) =>
    toAttachment(attachment, `${messageId}:${index}`),
  );
  const attachmentErrors: AttachmentError[] = [];

  const email: NormalizedEmail = {
    messageId,
    threadId,
    metadata: {
      from: firstAddress(parsed.from) ?? { name: null, email: "" },
      to: addressList(parsed.to),
      cc: addressList(parsed.cc),
      bcc: addressList(parsed.bcc),
      subject: parsed.subject ?? null,
      date: date.date,
      timestamp: date.timestamp,
    },
    content: {
      rawFull,
      rawFullEncoding,
      raw: rawBody,
      html: parsed.html ?? null,
      text,
      clean,
      forAI: derived.forAI,
    },
    thread: {
      position: null,
      inReplyTo,
      references,
      ...(threadIdSource ? { threadIdSource } : {}),
    },
    attachments,
    processing: {
      processedAt: toIsoUtcSeconds(new Date()),
      specVersion: options.specVersion ?? "1.2",
      ...(cleanFallback ? { cleanFallback } : {}),
      ...(derived.truncated ? { forAITruncated: true } : {}),
      warnings,
      x_attachmentErrors: attachmentErrors,
    },
  };

  if (options.onAttachment) {
    for (const attachment of attachments) {
      try {
        await options.onAttachment(attachment, { messageId });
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
      let out = makeForAI(email.content.clean, email, merged) ?? "";
      if (options.attachmentsInForAI) {
        const attachmentContext = buildAttachmentContext(email.attachments, options.attachmentsForAIOptions);
        if (attachmentContext) out = out ? `${out}\n\n${attachmentContext}` : attachmentContext;
      }
      return out;
    },
  });

  return email as ParsedEmail;
}

async function cleanText(
  rawBody: string,
  cleaner?: (text: string) => string | Promise<string>,
): Promise<string> {
  const cleaned = cleaner ? await cleaner(rawBody) : stripSignature(stripQuotedChains(rawBody));
  return removeInvisibleCharacters(normalizeText(cleaned));
}

/** UTF-8 octets as text, anything else as base64 (AECS-1 §4.3 rawFull fidelity). */
function encodeRawFull(raw: Uint8Array): { rawFull: string; rawFullEncoding: "utf8" | "base64" } {
  try {
    return { rawFull: new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw), rawFullEncoding: "utf8" };
  } catch {
    let binary = "";
    for (let i = 0; i < raw.length; i += 0x8000) {
      binary += String.fromCharCode(...raw.subarray(i, i + 0x8000));
    }
    return { rawFull: btoa(binary), rawFullEncoding: "base64" };
  }
}

const SINGLE_HEADERS = new Set([
  "from", "sender", "reply-to", "to", "cc", "bcc", "subject", "date", "message-id", "in-reply-to", "references",
]);

/** First occurrence of each header; duplicates of single-instance headers are warned (AECS-1 §4.2). */
function firstHeaders(parsed: PostalEmail, warnings: string[]): (name: string) => string | null {
  const seen = new Map<string, string>();
  let duplicate = false;
  for (const { key, value } of parsed.headers) {
    const name = key.toLowerCase();
    if (seen.has(name)) {
      if (SINGLE_HEADERS.has(name)) duplicate = true;
      continue;
    }
    seen.set(name, value);
  }
  if (duplicate) warnings.push("duplicate-header");
  return (name) => seen.get(name) ?? null;
}

function validOrNull(raw: string | null): string | null {
  const ids = extractMessageIds(raw);
  const id = ids.length === 1 ? normalizeMessageId(ids[0]) : null;
  return id && /^[^@\s<>]+@[^@\s<>]+$/.test(id) ? id : null;
}

function firstAddress(input: PostalAddress | undefined): Address | null {
  if (!input) return null;
  if ("group" in input) return input.group?.[0] ? toAddress(input.group[0]) : null;
  return toAddress(input);
}

function addressList(input: PostalEmail["to"]): Address[] {
  return (input ?? []).flatMap((address) => {
    if ("group" in address) return address.group?.map(toAddress) ?? [];
    return [toAddress(address)];
  });
}

function toAddress(input: { name?: string; address?: string }): Address {
  return {
    name: input.name?.trim() || null,
    email: input.address?.trim().toLowerCase() ?? "",
  };
}

function toAttachment(input: PostalAttachment, id: string): Attachment {
  const bytes = attachmentBytes(input.content);
  return {
    id,
    filename: input.filename ?? "",
    contentType: input.mimeType,
    size: bytes.byteLength,
    cid: normalizeMessageId(input.contentId) ?? null,
    content: async () => bytes,
  };
}

function attachmentBytes(content: PostalAttachment["content"]): Uint8Array {
  if (content instanceof Uint8Array) return content;
  if (content instanceof ArrayBuffer) return new Uint8Array(content);
  return new TextEncoder().encode(content);
}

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
    if (total > maxBytes) throw new Error(`email source exceeds maxBodyBytes (${maxBytes})`);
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
