import type { RawHeaders, ThreadIdSource } from "./types.js";

/**
 * The Unicode White_Space property (AECS-1 §5). JavaScript's trim() and \s differ from it:
 * they include U+FEFF and leave out U+0085, so the set is spelled out.
 */
export const WHITE_SPACE = "\t\n\u000b\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000";
const IS_WS = new RegExp(`^[${WHITE_SPACE}]$`);
const WS_OR_CONTROL = new RegExp(`[${WHITE_SPACE}\\p{Cc}]`, "u");

/** Trim characters with the Unicode White_Space property from both ends (AECS-1 §5). */
export function trimWhiteSpace(value: string): string {
  // A scan from each end, not an anchored regex: linear on long runs of whitespace.
  let start = 0;
  let end = value.length;
  while (start < end && IS_WS.test(value[start]!)) start++;
  while (end > start && IS_WS.test(value[end - 1]!)) end--;
  return value.slice(start, end);
}

/** Trim surrounding whitespace and strip one optional pair of enclosing angle brackets (AECS-1 §5.1). */
export function normalizeMessageId(raw: string | null | undefined): string | null {
  if (!raw) return null;
  let value = trimWhiteSpace(unfoldHeader(raw));
  if (value.length >= 2 && value.startsWith("<") && value.endsWith(">")) value = value.slice(1, -1);
  return value || null;
}

/**
 * The normalised value when `raw` is a valid Message-ID under AECS-1 §5.1, otherwise null.
 * Valid means: non-empty after normalising, no whitespace (Unicode White_Space) and no control
 * character (general category Cc), and exactly one "@" with at least one character on each
 * side. Deliberately the minimal test only: §5.1 forbids the threadId result depending on any
 * stricter grammar.
 */
export function validMessageId(raw: string | null | undefined): string | null {
  const value = normalizeMessageId(raw);
  if (!value || WS_OR_CONTROL.test(value)) return null;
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

const BRACKETED = new RegExp(`<([^<>${WHITE_SPACE}]+)>`, "g");
const SEPARATORS = new RegExp(`[${WHITE_SPACE},]+`);

/**
 * Extract message IDs from a References or In-Reply-To value (AECS-1 §5.2): every `<id>` with no whitespace
 * or bracket inside; failing that, the whitespace- and comma-separated pieces that contain no
 * bracket. Comments are removed first, and an unclosed comment runs to the end.
 */
export function extractMessageIds(raw: string | null | undefined): string[] {
  if (!raw) return [];
  const text = removeComments(unfoldHeader(raw));
  const bracketed = [...text.matchAll(BRACKETED)].map((match) => match[1]!);
  if (bracketed.length) return bracketed;
  return text.split(SEPARATORS).filter((piece) => piece && !piece.includes("<") && !piece.includes(">"));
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
  // AECS-1 §5.5: from_email is the addr-spec, lowercased; the subject is trimmed with the
  // White_Space set, then lowercased. toLowerCase is the full default mapping, final sigma included.
  const from = (headers.from ?? "").toLowerCase().normalize("NFC");
  const subject = trimWhiteSpace(headers.subject ?? "").toLowerCase().normalize("NFC");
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
// [0-9] and [A-Za-z], never \d or \w: digits and zone letters are ASCII (AECS-1 §6.1).
// Hour, minute and second have two digits.
const RFC5322_DATE =
  /^(?:[A-Za-z]+ ?, ?)?([0-9]{1,2}) ([A-Za-z]{3}) ([0-9]{2,4}) ([0-9]{2}) ?: ?([0-9]{2})(?: ?: ?([0-9]{2}))? ?([+-][0-9]{4}|[A-Za-z]+)$/;
const ISO_DATE =
  /^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$/;
/** 0001-01-01T00:00:00Z and 9999-12-31T23:59:59Z: the bounds on the UTC instant (AECS-1 §6.1). */
const MIN_INSTANT = -62135596800;
const MAX_INSTANT = 253402300799;

const NULL_DATE = { date: null, timestamp: null } as const;

/** Parse a Date header per AECS-1 §6.1. Unparseable input gives nulls. */
export function normalizeDate(raw: string | null | undefined): {
  date: string | null;
  timestamp: number | null;
} {
  if (!raw) return NULL_DATE;
  const text = removeComments(unfoldHeader(raw)).replace(/[ \t]+/g, " ").replace(/^ | $/g, "");

  const iso = ISO_DATE.exec(text);
  if (iso) {
    const [, y, mo, d, h, mi, s, zone] = iso;
    const offset = zone === "Z" ? 0 : numericZone(zone![0]!, zone!.slice(1, 3), zone!.slice(4, 6));
    if (offset === null) return NULL_DATE;
    return fromParts(Number(y), Number(mo), Number(d), Number(h), Number(mi), Number(s), offset);
  }

  const match = RFC5322_DATE.exec(text);
  if (!match) return NULL_DATE;
  const [, day, mon, yearText, hour, minute, second, zone] = match;
  const month = MONTHS[mon!.toLowerCase()];
  if (!month) return NULL_DATE;
  let year = Number(yearText);
  if (yearText!.length === 2) year += year < 50 ? 2000 : 1900;
  else if (yearText!.length === 3) year += 1900;
  const offset = /^[+-]/.test(zone!)
    ? numericZone(zone![0]!, zone!.slice(1, 3), zone!.slice(3, 5))
    : (ZONES[zone!.toLowerCase()] ?? 0);
  if (offset === null) return NULL_DATE;
  return fromParts(year, month, Number(day), Number(hour), Number(minute), Number(second ?? 0), offset);
}

/** A numeric zone in minutes; hours 00 to 23 and minutes 00 to 59, else null (AECS-1 §6.1). */
function numericZone(sign: string, hours: string, minutes: string): number | null {
  const h = Number(hours);
  const m = Number(minutes);
  if (h > 23 || m > 59) return null;
  return (sign === "-" ? -1 : 1) * (h * 60 + m);
}

function fromParts(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  second: number,
  offsetMinutes: number,
): { date: string | null; timestamp: number | null } {
  // AECS-1 §6.1: seconds of 60 are 59, in both the RFC 5322 and the ISO 8601 form.
  if (second === 60) second = 59;
  if (year < 1 || year > 9999 || month < 1 || month > 12) return NULL_DATE;
  if (hour > 23 || minute > 59 || second > 59) return NULL_DATE;
  if (day < 1 || day > daysInMonth(year, month)) return NULL_DATE;
  const timestamp =
    daysFromCivil(year, month, day) * 86_400 + hour * 3_600 + minute * 60 + second - offsetMinutes * 60;
  // The bounds apply to the UTC instant, after the zone.
  if (timestamp < MIN_INSTANT || timestamp > MAX_INSTANT) return NULL_DATE;
  return { date: toIsoUtcSeconds(new Date(timestamp * 1000)), timestamp };
}

/** Days from 1970-01-01 to a proleptic Gregorian date, in integer arithmetic. */
function daysFromCivil(year: number, month: number, day: number): number {
  const y = month <= 2 ? year - 1 : year;
  const era = Math.floor(y / 400);
  const yoe = y - era * 400;
  const doy = Math.floor((153 * (month + (month > 2 ? -3 : 9)) + 2) / 5) + day - 1;
  const doe = yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy;
  return era * 146_097 + doe - 719_468;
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
