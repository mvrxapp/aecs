import type { RawHeaders, ThreadIdSource } from "./types.js";

/** Trim surrounding whitespace and strip one optional pair of enclosing angle brackets (AECS-1 §5.1). */
export function normalizeMessageId(raw: string | null | undefined): string | null {
  if (!raw) return null;
  let value = unfoldHeader(raw).trim();
  if (value.length >= 2 && value.startsWith("<") && value.endsWith(">")) value = value.slice(1, -1).trim();
  return value || null;
}

/**
 * The normalised value when `raw` is a valid Message-ID under AECS-1 §5.1, otherwise null.
 * Valid means: non-empty after normalising, with exactly one "@" and at least one character
 * on each side. Deliberately the minimal test only: §5.1 forbids the threadId result
 * depending on any stricter grammar, so whitespace or other characters are not checked.
 */
export function validMessageId(raw: string | null | undefined): string | null {
  const value = normalizeMessageId(raw);
  if (!value) return null;
  const at = value.indexOf("@");
  return at > 0 && at === value.lastIndexOf("@") && at < value.length - 1 ? value : null;
}

export function isValidMessageId(raw: string | null | undefined): raw is string {
  return validMessageId(raw) !== null;
}

/** Unfold a header value: a line break followed by whitespace is removed (RFC 5322 §2.2.3). */
export function unfoldHeader(value: string): string {
  return value.replace(/\r?\n(?=[ \t])/g, "");
}

/** Remove RFC 5322 comments (parenthesised, nestable, backslash-escaped). */
export function removeComments(value: string): string {
  let out = "";
  let depth = 0;
  let escaped = false;
  for (const ch of value) {
    if (escaped) {
      escaped = false;
      if (depth === 0) out += ch;
      continue;
    }
    if (ch === "\\") {
      escaped = true;
      if (depth === 0) out += ch;
      continue;
    }
    if (ch === "(") {
      depth += 1;
      continue;
    }
    if (ch === ")" && depth > 0) {
      depth -= 1;
      continue;
    }
    if (depth === 0) out += ch;
  }
  return out;
}

/** Extract message IDs from a References or In-Reply-To value (AECS-1 §5.2). */
export function extractMessageIds(raw: string | null | undefined): string[] {
  if (!raw) return [];
  const text = removeComments(unfoldHeader(raw));
  const bracketed = [...text.matchAll(/<([^<>\s]+)>/g)].map((match) => match[1]!);
  if (bracketed.length) return bracketed;
  return text.split(/[\s,]+/).filter(Boolean);
}

export function parseReferences(raw: string | string[] | null | undefined): string[] {
  const values = Array.isArray(raw) ? raw : raw ? [raw] : [];
  return values.flatMap(extractMessageIds);
}

/**
 * threadId per AECS-1 §5.3. `references` holds IDs already extracted per §5.2;
 * `inReplyTo` and `messageId` are whole header values, tested for validity as they stand.
 */
export async function resolveThreadIdWithSource(
  headers: RawHeaders,
): Promise<{ threadId: string; threadIdSource: ThreadIdSource }> {
  for (const reference of headers.references) {
    const id = validMessageId(reference);
    if (id) return { threadId: id, threadIdSource: "references" };
  }
  const inReplyTo = validMessageId(headers.inReplyTo);
  if (inReplyTo) return { threadId: inReplyTo, threadIdSource: "in-reply-to" };
  const messageId = validMessageId(headers.messageId);
  if (messageId) return { threadId: messageId, threadIdSource: "message-id" };
  return { threadId: await fallbackThreadId(headers), threadIdSource: "fallback" };
}

export async function resolveThreadId(headers: RawHeaders): Promise<string> {
  return (await resolveThreadIdWithSource(headers)).threadId;
}

export async function fallbackThreadId(headers: RawHeaders): Promise<string> {
  const from = (headers.from ?? "").trim().toLowerCase().normalize("NFC");
  const subject = (headers.subject ?? "").trim().toLowerCase().normalize("NFC");
  const date = (headers.date ?? "").normalize("NFC");
  return sha256Hex(new TextEncoder().encode(`${from}:${subject}:${date}`));
}

/** Synthetic message ID over the original message octets (AECS-1 §4.1.1). */
export async function generatedMessageId(raw: Uint8Array | string): Promise<string> {
  const bytes = typeof raw === "string" ? new TextEncoder().encode(raw) : raw;
  const hash = await sha256Hex(bytes);
  return `generated-${hash.slice(0, 32)}@aecs.local`;
}

const MONTHS: Record<string, number> = {
  jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12,
};
const ZONES: Record<string, number> = {
  ut: 0, gmt: 0, z: 0, est: -300, edt: -240, cst: -360, cdt: -300, mst: -420, mdt: -360, pst: -480, pdt: -420,
};
const RFC5322_DATE =
  /^(?:[A-Za-z]+\s*,\s*)?(\d{1,2})\s+([A-Za-z]{3})\s+(\d{2,4})\s+(\d{1,2})\s*:\s*(\d{1,2})(?:\s*:\s*(\d{1,2}))?\s*([+-]\d{4}|[A-Za-z]+)$/;
const ISO_DATE =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/;

const NULL_DATE = { date: null, timestamp: null } as const;

/** Parse a Date header per AECS-1 §6.1. Unparseable input gives nulls. */
export function normalizeDate(raw: string | null | undefined): {
  date: string | null;
  timestamp: number | null;
} {
  if (!raw) return NULL_DATE;
  const text = removeComments(unfoldHeader(raw)).split(/\s+/).filter(Boolean).join(" ");

  const iso = ISO_DATE.exec(text);
  if (iso) {
    const [, y, mo, d, h, mi, s, zone] = iso;
    const offset = zone === "Z" ? 0 : zoneOffsetMinutes(zone!.replace(":", ""));
    return fromParts(Number(y), Number(mo), Number(d), Number(h), Number(mi), Number(s ?? 0), offset, false);
  }

  const match = RFC5322_DATE.exec(text);
  if (!match) return NULL_DATE;
  const [, day, mon, yearText, hour, minute, second, zone] = match;
  const month = MONTHS[mon!.toLowerCase()];
  if (!month) return NULL_DATE;
  let year = Number(yearText);
  if (yearText!.length === 2) year += year < 50 ? 2000 : 1900;
  else if (yearText!.length === 3) year += 1900;
  const offset = /^[+-]/.test(zone!) ? zoneOffsetMinutes(zone!) : (ZONES[zone!.toLowerCase()] ?? 0);
  return fromParts(year, month, Number(day), Number(hour), Number(minute), Number(second ?? 0), offset, true);
}

function zoneOffsetMinutes(zone: string): number {
  const minutes = Number(zone.slice(1, 3)) * 60 + Number(zone.slice(3, 5));
  return zone.startsWith("-") ? -minutes : minutes;
}

function fromParts(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  second: number,
  offsetMinutes: number,
  clampLeapSecond: boolean,
): { date: string | null; timestamp: number | null } {
  if (clampLeapSecond && second === 60) second = 59;
  if (year < 1 || year > 9999 || hour > 23 || minute > 59 || second > 59) return NULL_DATE;
  if (day < 1 || day > daysInMonth(year, month)) return NULL_DATE;
  // setUTCFullYear keeps years below 100 literal, unlike Date.UTC.
  const local = new Date(0);
  local.setUTCFullYear(year, month - 1, day);
  local.setUTCHours(hour, minute, second, 0);
  const utcMillis = local.getTime() - offsetMinutes * 60_000;
  const timestamp = Math.floor(utcMillis / 1000);
  return { date: toIsoUtcSeconds(new Date(timestamp * 1000)), timestamp };
}

function daysInMonth(year: number, month: number): number {
  if (month === 2) return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0 ? 29 : 28;
  return [4, 6, 9, 11].includes(month) ? 30 : 31;
}

export function toIsoUtcSeconds(date: Date): string {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

async function sha256Hex(input: Uint8Array): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", input as Uint8Array<ArrayBuffer>);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
