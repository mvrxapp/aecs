/**
 * Charset decoding for header and body octets (AECS-1 §4.3.2).
 *
 * Labels are resolved with the WHATWG Encoding Standard through TextDecoder. A missing,
 * unknown or unsafe label (UTF-7 can hide markup) is treated as no charset: UTF-8, and
 * windows-1252 when the octets are not valid UTF-8. Every fallback or replacement is
 * reported so the caller can add `charset-fallback`.
 */

export interface Decoded {
  text: string;
  /** True when a fallback encoding or U+FFFD replacement was used. */
  fallback: boolean;
}

/** Labels the Encoding Standard maps to its "replacement" encoding: the input decodes to one U+FFFD. */
const REPLACEMENT_LABELS = new Set([
  "csiso2022kr", "hz-gb-2312", "iso-2022-cn", "iso-2022-cn-ext", "iso-2022-kr", "replacement",
]);
/** Never decoded: UTF-7 can carry markup that a UTF-8 reader does not see. */
const UNSAFE_LABELS = new Set(["utf-7", "utf7", "x-utf-7", "unicode-1-1-utf-7", "csunicode11utf7"]);

/** WHATWG windows-1252 for 0x80..0x9F; other octets map to the code point of the same value. */
const WINDOWS_1252_HIGH = [
  0x20ac, 0x81, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021, 0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0x8d, 0x17d, 0x8f,
  0x90, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014, 0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0x9d, 0x17e, 0x178,
];

export function decodeWindows1252(bytes: Uint8Array): string {
  let out = "";
  for (let i = 0; i < bytes.length; i += 0x2000) {
    const codes: number[] = [];
    const end = Math.min(bytes.length, i + 0x2000);
    for (let j = i; j < end; j++) {
      const byte = bytes[j]!;
      codes.push(byte >= 0x80 && byte <= 0x9f ? WINDOWS_1252_HIGH[byte - 0x80]! : byte);
    }
    out += String.fromCharCode(...codes);
  }
  return out;
}

const utf8Fatal = new TextDecoder("utf-8", { fatal: true });

/** UTF-8 when the octets are valid UTF-8 (leading BOM removed), otherwise windows-1252. */
export function decodeUtf8OrWindows1252(bytes: Uint8Array): Decoded {
  try {
    return { text: utf8Fatal.decode(bytes), fallback: false };
  } catch {
    return { text: decodeWindows1252(bytes), fallback: true };
  }
}

/** Resolve a charset label to a TextDecoder, "replacement", or null when unknown or unsafe. */
function resolve(label: string | null | undefined): TextDecoder | "replacement" | null {
  const key = (label ?? "").trim().replace(/^"|"$/g, "").trim().toLowerCase();
  if (!key) return null;
  if (REPLACEMENT_LABELS.has(key)) return "replacement";
  if (UNSAFE_LABELS.has(key)) return null;
  try {
    const decoder = new TextDecoder(key, { fatal: true });
    return decoder.encoding === "utf-7" ? null : decoder;
  } catch {
    return null;
  }
}

/** Decode octets labelled with `label` (absent when the part has no charset). */
export function decodeBytes(bytes: Uint8Array, label: string | null | undefined): Decoded {
  const resolved = resolve(label);
  const unknownLabel = Boolean(label && label.trim()) && resolved === null;
  if (resolved === "replacement") return { text: bytes.length ? "�" : "", fallback: true };
  if (resolved === null) {
    const decoded = decodeUtf8OrWindows1252(bytes);
    return { text: decoded.text, fallback: decoded.fallback || unknownLabel };
  }
  if (resolved.encoding === "windows-1252") return { text: decodeWindows1252(bytes), fallback: false };
  try {
    return { text: resolved.decode(bytes), fallback: false };
  } catch {
    return { text: new TextDecoder(resolved.encoding).decode(bytes), fallback: true };
  }
}
