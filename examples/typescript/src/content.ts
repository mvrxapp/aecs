/**
 * Cleanup, forAI and segments (AECS-1 §4.3.1, §4.3.3, §4.3.4, §4.3.5).
 *
 * Lines are classified once and carried as [text, kind] pairs, so `segments` and the
 * truncation order of `forAI` come from what the cleaner decided, never from re-reading text
 * a sender could have typed (an omission marker, for example).
 */
import { renderHtml } from "./html.js";
import type { ForAIOptions, NormalizedEmail, Segment, SegmentKind } from "./types.js";

export type LineKind = SegmentKind | "blank";
export type Line = [text: string, kind: LineKind];

export const TRUNCATION_MARKER = "[truncated]";
export const DEFAULT_FOR_AI_MAX_CHARS = 8_000;
/** Quoted lines kept, per quoted block, as context for the authored line that follows (§4.3.1 rule 3). */
const QUOTE_CONTEXT_LINES = 3;
/** Largest trailing block, in non-empty lines, that signature rules may remove (§4.3.1 rule 5). */
const MAX_SIGNATURE_LINES = 10;
const MAX_DISCLAIMER_LINES = 15;

// --- HTML (§4.3.3) --------------------------------------------------------------------

/** Text rendering of an HTML body. Hidden and non-content elements are left out. */
export function htmlToText(html: string): string {
  return renderHtml(html).text;
}

// --- invisible characters (§4.3.4) --------------------------------------------------------

/**
 * Characters the SHOULD clause of AECS-1 §4.3.4 lists: the Unicode Bidi_Control characters
 * (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069) and the zero-width U+200B,
 * U+2060 and U+FEFF.
 */
const SHOULD_REMOVE = new Set([
  0x061c, 0x200b, 0x200e, 0x200f, 0x202a, 0x202b, 0x202c, 0x202d, 0x202e, 0x2060, 0x2066, 0x2067, 0x2068, 0x2069,
  0xfeff,
]);
const WAVING_BLACK_FLAG = 0x1f3f4;
const CANCEL_TAG = 0xe007f;

const isTag = (cp: number): boolean => cp >= 0xe0000 && cp <= 0xe007f;
/** A tag spec character of an emoji tag sequence: TAG DIGIT ZERO..NINE or TAG LATIN SMALL LETTER A..Z. */
const isTagSpec = (cp: number): boolean => (cp >= 0xe0030 && cp <= 0xe0039) || (cp >= 0xe0061 && cp <= 0xe007a);
const isVariationSelector = (cp: number): boolean => (cp >= 0xfe00 && cp <= 0xfe0f) || (cp >= 0xe0100 && cp <= 0xe01ef);
/** C0 controls except tab and LF, DEL and C1 controls. */
const isControl = (cp: number): boolean => (cp <= 0x1f && cp !== 0x09 && cp !== 0x0a) || (cp >= 0x7f && cp <= 0x9f);

/**
 * Length, in code points, of the emoji tag sequence starting at `cps[i]` (U+1F3F4, then 3 to 6
 * tag spec characters, then U+E007F), or 0 when there is none.
 */
function tagSequenceLength(cps: number[], i: number): number {
  if (cps[i] !== WAVING_BLACK_FLAG) return 0;
  let j = i + 1;
  while (j < cps.length && j - i - 1 < 7 && isTagSpec(cps[j]!)) j++;
  const specs = j - i - 1;
  return specs >= 3 && specs <= 6 && cps[j] === CANCEL_TAG ? j - i + 1 : 0;
}

/**
 * The invisible-character rule (AECS-1 §4.3.4), its steps in order, each on the result of the
 * one before:
 *
 * 1. C0 controls except tab and LF, DEL and C1 controls are removed.
 * 2. Every Unicode Tag character outside an emoji tag sequence (U+1F3F4, 3 to 6 of
 *    U+E0030-U+E0039 or U+E0061-U+E007A, U+E007F, kept whole) is removed; as the rule
 *    recommends, so are bidirectional controls (U+061C, U+200E, U+200F, U+202A to U+202E,
 *    U+2066 to U+2069), U+200B, U+2060 and U+FEFF.
 * 3. Every variation selector that directly follows another is removed, so at most one follows
 *    a base character. "Follows" is judged on the output of step 2.
 *
 * U+200C (ZWNJ) and U+200D (ZWJ) are kept because scripts and emoji need them.
 */
export function removeInvisibleCharacters(value: string): string {
  const cps: number[] = [];
  for (const ch of value) {
    const cp = ch.codePointAt(0)!;
    if (!isControl(cp)) cps.push(cp);
  }
  let out = "";
  let lastWasSelector = false;
  for (let i = 0; i < cps.length; i++) {
    const cp = cps[i]!;
    const sequence = tagSequenceLength(cps, i);
    if (sequence) {
      for (let k = i; k < i + sequence; k++) out += String.fromCodePoint(cps[k]!);
      i += sequence - 1;
      lastWasSelector = false;
      continue;
    }
    if (isTag(cp) || SHOULD_REMOVE.has(cp)) continue;
    const selector = isVariationSelector(cp);
    if (selector && lastWasSelector) continue;
    lastWasSelector = selector;
    out += String.fromCodePoint(cp);
  }
  return out;
}

// --- line patterns (§4.3.1) ------------------------------------------------------------------

const ATTRIBUTION = /^On\b[\s\S]+wrote:$/i;
const ATTRIBUTION_START = /^On\b[\s\S]+$/i;
const WROTE = /^[\s\S]*wrote:$/i;
const ORIGINAL = /^-{2,}\s*Original Message\s*-{2,}$/i;
const HEADER_FROM = /^From:\s+\S+/i;
const HEADER_NEXT = /^(?:Sent|Date|To|Subject):\s+/i;
const FORWARD_MARKER = /^(?:[-_]{2,}\s*Forwarded message\s*[-_]{2,}|Begin forwarded message:)$/i;
const DIVIDER = /^[-_=*~#.+]{3,}$/;
const MOBILE =
  /^(?:Sent from my (?:iPhone|iPad|Android|Pixel|Samsung|Galaxy|BlackBerry|mobile(?: device)?|phone)|Sent from (?:Outlook|Mail|Yahoo Mail|Gmail) for \w+|Get Outlook for (?:iOS|Android))\b.*$/i;
const DISCLAIMER =
  /^(?:confidentiality notice|confidential:|this (?:e-?mail|message).*(?:confidential|intended only)|the information contained in this (?:e-?mail|message)).*$/i;
const SALUTATION =
  /^(?:best|best regards|best wishes|regards|kind regards|warm regards|thanks|thank you|many thanks|cheers|sincerely|yours sincerely|yours truly)[,.!]?$/i;

function isAttribution(lines: string[], index: number): boolean {
  const line = lines[index]!.trim();
  if (ATTRIBUTION.test(line)) return true;
  if (!ATTRIBUTION_START.test(line) || index + 1 >= lines.length) return false;
  const following = lines[index + 1]!.trim();
  const after = (lines[index + 2] ?? "").trim();
  return WROTE.test(following) && following.length <= 80 && (after === "" || after.startsWith(">"));
}

/** A "From: …" line followed within five lines by Sent:/Date:/To:/Subject:. */
function isHeaderBlock(lines: string[], index: number): boolean {
  if (index < 0 || index >= lines.length || !HEADER_FROM.test(lines[index]!.trim())) return false;
  return lines
    .slice(index + 1, index + 6)
    .map((line) => line.trim())
    .some((line) => line && HEADER_NEXT.test(line));
}

function previousNonBlank(lines: string[], index: number): number {
  for (let i = index - 1; i >= 0; i--) if (lines[i]!.trim()) return i;
  return -1;
}

/** Index of the first line of unprefixed history, or lines.length. */
function historyStart(lines: string[]): number {
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index]!.trim();
    if (ORIGINAL.test(line)) return withDivider(lines, index);
    if (isHeaderBlock(lines, index)) {
      const previous = previousNonBlank(lines, index);
      if (previous >= 0 && FORWARD_MARKER.test(lines[previous]!.trim())) continue; // forwarded content is authored
      return withDivider(lines, index);
    }
  }
  return lines.length;
}

/** A divider line directly above a history marker belongs to the history (§4.3.1 rule 4 keeps a lone one). */
function withDivider(lines: string[], index: number): number {
  const previous = previousNonBlank(lines, index);
  return previous >= 0 && DIVIDER.test(lines[previous]!.trim()) ? previous : index;
}

// --- clean (§4.3.1) ----------------------------------------------------------------------------

/** Collapse blank runs, drop leading and trailing blanks and, by default, strip trailing whitespace. */
function tidy(lines: Line[], trimEnd = true): Line[] {
  const out: Line[] = [];
  for (const [raw, kind] of lines) {
    const text = trimEnd ? raw.trimEnd() : raw;
    if (!text.trim()) {
      if (!out.length || out.at(-1)![1] === "blank") continue;
      out.push(["", "blank"]);
    } else out.push([text, kind]);
  }
  while (out.length && out.at(-1)![1] === "blank") out.pop();
  return out;
}

function stripQuoted(source: string[]): Line[] {
  const lines = source.slice(0, historyStart(source));
  let forwardedFrom = lines.findIndex((line) => FORWARD_MARKER.test(line.trim()));
  if (forwardedFrom < 0) forwardedFrom = lines.length;

  const kinds: Array<"blank" | "quoted" | "attribution" | "authored"> = [];
  lines.forEach((raw, index) => {
    const line = raw.trim();
    if (!line) kinds.push("blank");
    else if (line.startsWith(">")) kinds.push("quoted");
    else if (isAttribution(lines, index) || (index > 0 && WROTE.test(line) && kinds[index - 1] === "attribution")) {
      kinds.push("attribution");
    } else kinds.push("authored");
  });
  const lastAuthored = kinds.lastIndexOf("authored");
  if (lastAuthored < 0) return [];

  // The forwarded-message marker line and every line after it are forwarded (§4.3.5).
  const kindOf = (index: number, kind: LineKind): LineKind => (index >= forwardedFrom ? "forwarded" : kind);
  const out: Line[] = [];
  let run: number[] = [];
  const flush = () => {
    const quoted = run.filter((index) => kinds[index] === "quoted");
    const dropped = new Set(quoted.length > QUOTE_CONTEXT_LINES ? quoted.slice(0, -QUOTE_CONTEXT_LINES) : []);
    let marked = false;
    for (const index of run) {
      if (dropped.has(index)) {
        if (!marked) {
          const count = dropped.size;
          out.push([`> [${count} quoted line${count === 1 ? "" : "s"} omitted]`, kindOf(index, "omission-marker")]);
          marked = true;
        }
      } else if (kinds[index] === "quoted" || kinds[index] === "attribution") {
        out.push([lines[index]!, kindOf(index, "quoted-context")]);
      }
    }
    run = [];
  };
  for (let index = 0; index <= lastAuthored; index++) {
    const kind = kinds[index];
    if (kind === "quoted" || kind === "attribution") run.push(index);
    else if (kind === "authored") {
      flush();
      out.push([lines[index]!, kindOf(index, "authored")]);
    } else if (!run.length) out.push(["", "blank"]);
  }
  return out;
}

/** Index where a trailing signature block starts, or -1. Linear in the line count. */
function signatureCut(lines: Line[]): number {
  const count = lines.length;
  let firstAuthored = lines.findIndex(([, kind]) => kind === "authored" || kind === "forwarded");
  if (firstAuthored < 0) firstAuthored = count;
  // A signature block is trailing: it holds no quoted context or omission marker.
  let lastQuoted = -1;
  lines.forEach(([, kind], index) => {
    if (kind === "quoted-context" || kind === "omission-marker") lastQuoted = index;
  });
  const after = new Array<number>(count + 1).fill(0); // non-blank lines after each index
  for (let index = count - 2; index >= 0; index--) after[index] = after[index + 1]! + (lines[index + 1]![1] !== "blank" ? 1 : 0);
  const allowed = (index: number, limit: number) => index > firstAuthored && index > lastQuoted && after[index]! <= limit;

  for (let index = 0; index < count; index++) {
    const [text, kind] = lines[index]!;
    if (kind === "blank" || !allowed(index, MAX_DISCLAIMER_LINES)) continue;
    const stripped = text.trim();
    if (stripped === "--") {
      // The RFC 3676 delimiter is "-- "; a bare "--" is accepted only before a short block.
      if (allowed(index, text.startsWith("-- ") ? MAX_SIGNATURE_LINES : 4)) return index;
    } else if (MOBILE.test(stripped)) {
      if (allowed(index, 0)) return index;
    } else if (DISCLAIMER.test(stripped)) {
      return index;
    }
  }
  const nonBlank = lines.flatMap(([, kind], index) => (kind === "blank" ? [] : [index]));
  for (const index of nonBlank.slice(-4)) {
    if (!SALUTATION.test(lines[index]![0].trim())) continue;
    const tail = lines
      .slice(index + 1)
      .filter(([, kind]) => kind !== "blank")
      .map(([text]) => text.trim())
      .join(" ");
    if (allowed(index, 2) && tail.length <= 80 && !tail.includes("?")) return index;
  }
  return -1;
}

function stripSignatureLines(input: Line[]): Line[] {
  let lines = input;
  for (let round = 0; round < 4; round++) {
    const cut = signatureCut(lines);
    if (cut < 0) break;
    lines = lines.slice(0, cut);
    // Quoted context is kept only above an authored line (§4.3.1 rule 3).
    while (lines.length && ["quoted-context", "omission-marker", "blank"].includes(lines.at(-1)![1])) lines.pop();
  }
  return lines;
}

export interface CleanResult {
  clean: string | null;
  /** True when cleanup would have emptied a non-empty body (§4.3.1 rule 6). */
  fallback: boolean;
  /** The classified lines of `clean`; empty when `fallback` is true. */
  lines: Line[];
}

const toLines = (text: string): string[] => text.replace(/\r\n?/g, "\n").split("\n");
const render = (lines: Line[]): string => lines.map(([text]) => text).join("\n");

/** Derive `clean` from `text` under AECS-1 §4.3.1. Never throws for string input. */
export function cleanBody(text: string | null): CleanResult {
  if (text === null) return { clean: null, fallback: false, lines: [] };
  const source = toLines(removeInvisibleCharacters(text.replace(/\r\n?/g, "\n")));
  const lines = tidy(stripSignatureLines(tidy(stripQuoted(source), false)));
  const clean = render(lines);
  if (!clean.trim()) {
    // Rule 6: clean equals text. The invisible-character rule of §4.3.4 still applies to clean.
    if (text.trim()) return { clean: removeInvisibleCharacters(text.replace(/\r\n?/g, "\n")), fallback: true, lines: [] };
    return { clean: "", fallback: false, lines: [] };
  }
  return { clean, fallback: false, lines };
}

/**
 * Normalise whitespace: LF line endings, runs of spaces and tabs collapsed, trailing
 * whitespace removed, blank-line runs collapsed, leading and trailing blank lines removed.
 */
export function normalizeText(text: string): string {
  const lines = toLines(text).map((line) => line.replace(/[ \t\f\v]+/g, " ").trimEnd());
  const out: string[] = [];
  for (const line of lines) {
    if (!line.trim() && (!out.length || !out.at(-1)!.trim())) continue;
    out.push(line);
  }
  while (out.length && !out.at(-1)!.trim()) out.pop();
  return out.join("\n").trim();
}

/**
 * Remove quoted reply history while keeping every authored line (AECS-1 §4.3.1). Quoted
 * lines directly above an authored line are kept as context (at most three per block, with
 * an omission marker for the rest); trailing quotes, attributions and unprefixed history go.
 */
export function stripQuotedChains(text: string): string {
  return render(tidy(stripQuoted(toLines(text))));
}

/** Remove a short trailing signature block; a lookalike before a long block is kept (§4.3.1 rule 5). */
export function stripSignature(text: string): string {
  const lines = tidy(
    toLines(text).map((line): Line => [line, line.trim() ? "authored" : "blank"]),
    false,
  );
  return render(tidy(stripSignatureLines(lines)));
}

// --- segments (§4.3.5) -------------------------------------------------------------------------

export function buildSegments(lines: Line[]): Segment[] {
  const segments: Array<[SegmentKind, string[]]> = [];
  let currentKind: SegmentKind | null = null;
  let current: string[] = [];
  for (const [text, kind] of lines) {
    if (kind === "blank") {
      current.push(text);
      continue;
    }
    if (currentKind !== null && kind !== currentKind) {
      segments.push([currentKind, current]);
      current = [];
    }
    currentKind = kind; // leading blank lines, if any, join the first segment
    current.push(text);
  }
  if (current.length) segments.push([currentKind ?? "authored", current]);
  return segments.map(([kind, body], index) => ({ id: `s${index}`, kind, text: body.join("\n") }));
}

// --- forAI (§4.3.4) ----------------------------------------------------------------------------

/** `[^\][\s]`: a run never crosses another `[`, so repeated `[cid:` is linear, not quadratic. */
const CID = /\[cid:([^\][\s]*)\]/gi;
const FORWARD_HEADER = /^(?:From|Date|Sent|Subject|To|Cc):\s.*$/i;

function codePoints(value: string): number {
  let count = 0;
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < value.length) {
      const next = value.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) i++;
    }
    count++;
  }
  return count;
}

function collapseForwardHeaders(lines: Line[]): Line[] {
  const out: Line[] = [];
  for (let index = 0; index < lines.length; ) {
    const [text, kind] = lines[index]!;
    if (kind !== "blank" && FORWARD_MARKER.test(text.trim())) {
      const headers: string[] = [];
      let cursor = index + 1;
      while (cursor < lines.length && lines[cursor]![1] !== "blank" && FORWARD_HEADER.test(lines[cursor]![0].trim())) {
        headers.push(lines[cursor]![0].trim());
        cursor++;
      }
      out.push([`[Forwarded message]${headers.length ? ` ${headers.join("; ")}` : ""}`, kind]);
      index = cursor;
      continue;
    }
    out.push([text, kind]);
    index++;
  }
  return out;
}

/** Replace each run of the given kinds (with the blank lines inside it) by one marker line. */
function dropKinds(lines: Line[], kinds: LineKind[]): Line[] {
  const out: Line[] = [];
  let inRun = false;
  for (const [text, kind] of lines) {
    if (kinds.includes(kind)) {
      if (!inRun) out.push([TRUNCATION_MARKER, "omission-marker"]);
      inRun = true;
      continue;
    }
    if (kind === "blank" && inRun) continue;
    inRun = false;
    out.push([text, kind]);
  }
  return out;
}

/** Keep the start of forwarded content, as much as fits, and mark the cut. */
function cutForwarded(lines: Line[], limit: number): Line[] {
  const start = lines.findIndex(([, kind]) => kind === "forwarded");
  if (start < 0) return lines;
  const before = lines.slice(0, start);
  const forwarded = lines.slice(start);
  const budget = limit - codePoints(render(before)) - TRUNCATION_MARKER.length - 2;
  const kept: Line[] = [forwarded[0]!];
  let used = codePoints(forwarded[0]![0]);
  for (const line of forwarded.slice(1)) {
    const size = codePoints(line[0]);
    if (used + 1 + size > budget) break;
    kept.push(line);
    used += 1 + size;
  }
  if (kept.length === forwarded.length) return lines;
  while (kept.length && kept.at(-1)![1] === "blank") kept.pop();
  return [...before, ...kept, [TRUNCATION_MARKER, "omission-marker"]];
}

/**
 * Cut text to maxChars code points, keeping its beginning and end, with a "[truncated]"
 * line at the cut. Never splits a code point.
 */
export function truncateCodePoints(value: string, maxChars: number): { forAI: string; truncated: boolean } {
  const points = Array.from(value);
  if (points.length <= maxChars) return { forAI: value, truncated: false };
  if (maxChars <= TRUNCATION_MARKER.length) return { forAI: TRUNCATION_MARKER, truncated: true };
  const marker = `\n${TRUNCATION_MARKER}\n`;
  const budget = Math.max(0, maxChars - marker.length);
  const headLength = Math.ceil(budget * 0.75);
  const tailLength = budget - headLength;
  // A cut can split an emoji tag sequence; the rule is applied again to each side so the
  // Tag characters of a broken sequence are removed (AECS-1 §4.3.4).
  const head = removeInvisibleCharacters(points.slice(0, headLength).join("")).trimEnd();
  const tail = tailLength > 0 ? removeInvisibleCharacters(points.slice(points.length - tailLength).join("")).trimStart() : "";
  if (!tail) return { forAI: head ? `${head}\n${TRUNCATION_MARKER}` : TRUNCATION_MARKER, truncated: true };
  return { forAI: head ? `${head}${marker}${tail}` : `${TRUNCATION_MARKER}\n${tail}`, truncated: true };
}

/**
 * The stored forAI value (AECS-1 §4.3.4): derived only from `clean`, with no wrapper or
 * added material. `lines` are the classified lines of `clean` from cleanBody(); without
 * them every line counts as authored. Limits count Unicode code points. When the text is
 * over the limit it is reduced in the spec's order: quoted context first, then forwarded
 * content beyond its start, then the middle of what remains, each cut marked "[truncated]".
 */
export function deriveForAI(
  clean: string | null,
  maxChars = DEFAULT_FOR_AI_MAX_CHARS,
  lines?: Line[],
): { forAI: string | null; truncated: boolean } {
  if (clean === null) return { forAI: null, truncated: false };
  const classified =
    lines && render(lines) === clean
      ? lines
      : toLines(clean).map((line): Line => [line, line.trim() ? "authored" : "blank"]);
  const rendered = tidy(
    collapseForwardHeaders(
      classified.map(([text, kind]): Line => [
        removeInvisibleCharacters(text).replace(CID, (_match, id: string) => {
          const name = id.split("@")[0]!.trim();
          return name ? `[image: ${name}]` : "";
        }),
        kind,
      ]),
    ),
  );
  const output = render(rendered);
  const limit = Math.max(0, Math.floor(maxChars));
  if (codePoints(output) <= limit) return { forAI: output, truncated: false };
  if (limit <= TRUNCATION_MARKER.length) return { forAI: TRUNCATION_MARKER, truncated: true };
  let reduced = tidy(dropKinds(rendered, ["quoted-context", "omission-marker"]));
  if (codePoints(render(reduced)) <= limit) return { forAI: render(reduced), truncated: true };
  reduced = cutForwarded(reduced, limit);
  if (codePoints(render(reduced)) <= limit) return { forAI: render(reduced), truncated: true };
  return truncateCodePoints(render(reduced), limit);
}

/** Render forAI for a model: the stored derivation plus an optional wrapper. Never stored. */
export function makeForAI(
  clean: string | null,
  email: NormalizedEmail,
  options: ForAIOptions = {},
  lines?: Line[],
): string | null {
  const { forAI } = deriveForAI(clean, options.forAIMaxChars, lines);
  if (forAI === null) return null;
  return options.wrapper ? options.wrapper.wrap(forAI, email) : forAI;
}
