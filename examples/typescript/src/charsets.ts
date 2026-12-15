/**
 * Charset decoding for header and body octets (AECS-1 §4.2, §4.3.2).
 *
 * A label is resolved only through the WHATWG Encoding Standard's label table below, never
 * through a library's own alias lookup: trimmed of ASCII whitespace, ASCII-lowercased and
 * looked up. The labels of `replacement` and `x-user-defined`, and every label not in the
 * table (`utf-7`, `utf_7`, `unicode_escape`), are unknown and ignored.
 *
 * Decoding follows the WHATWG decode algorithm: a leading byte order mark selects UTF-8,
 * UTF-16BE or UTF-16LE and is removed; otherwise a known label decodes with its encoding; an
 * absent or ignored label decodes as UTF-8, or as windows-1252 when the octets are not valid
 * UTF-8. Single-byte encodings use the tables in single-byte.ts; multi-octet encodings use
 * TextDecoder. An ignored label, a fallback to windows-1252 and a U+FFFD replacement are each
 * reported, so the caller can add `charset-fallback`.
 */
import { SINGLE_BYTE } from "./single-byte.js";

export interface Decoded {
  text: string;
  /** True when a label was ignored, windows-1252 was the fallback, or U+FFFD replaced octets. */
  fallback: boolean;
}

/** The WHATWG Encoding Standard label table: encoding name, then its labels. */
const WHATWG_ENCODINGS: Record<string, string> = {
  "UTF-8": "unicode-1-1-utf-8 unicode11utf8 unicode20utf8 utf-8 utf8 x-unicode20utf8",
  IBM866: "866 cp866 csibm866 ibm866",
  "ISO-8859-2": "csisolatin2 iso-8859-2 iso-ir-101 iso8859-2 iso88592 iso_8859-2 iso_8859-2:1987 l2 latin2",
  "ISO-8859-3": "csisolatin3 iso-8859-3 iso-ir-109 iso8859-3 iso88593 iso_8859-3 iso_8859-3:1988 l3 latin3",
  "ISO-8859-4": "csisolatin4 iso-8859-4 iso-ir-110 iso8859-4 iso88594 iso_8859-4 iso_8859-4:1988 l4 latin4",
  "ISO-8859-5": "csisolatincyrillic cyrillic iso-8859-5 iso-ir-144 iso8859-5 iso88595 iso_8859-5 iso_8859-5:1988",
  "ISO-8859-6":
    "arabic asmo-708 csiso88596e csiso88596i csisolatinarabic ecma-114 iso-8859-6 iso-8859-6-e iso-8859-6-i " +
    "iso-ir-127 iso8859-6 iso88596 iso_8859-6 iso_8859-6:1987",
  "ISO-8859-7":
    "csisolatingreek ecma-118 elot_928 greek greek8 iso-8859-7 iso-ir-126 iso8859-7 iso88597 iso_8859-7 " +
    "iso_8859-7:1987 sun_eu_greek",
  "ISO-8859-8":
    "csiso88598e csisolatinhebrew hebrew iso-8859-8 iso-8859-8-e iso-ir-138 iso8859-8 iso88598 iso_8859-8 " +
    "iso_8859-8:1988 visual",
  "ISO-8859-8-I": "csiso88598i iso-8859-8-i logical",
  "ISO-8859-10": "csisolatin6 iso-8859-10 iso-ir-157 iso8859-10 iso885910 l6 latin6",
  "ISO-8859-13": "iso-8859-13 iso8859-13 iso885913",
  "ISO-8859-14": "iso-8859-14 iso8859-14 iso885914",
  "ISO-8859-15": "csisolatin9 iso-8859-15 iso8859-15 iso885915 iso_8859-15 l9",
  "ISO-8859-16": "iso-8859-16",
  "KOI8-R": "cskoi8r koi koi8 koi8-r koi8_r",
  "KOI8-U": "koi8-ru koi8-u",
  macintosh: "csmacintosh mac macintosh x-mac-roman",
  "windows-874": "dos-874 iso-8859-11 iso8859-11 iso885911 tis-620 windows-874",
  "windows-1250": "cp1250 windows-1250 x-cp1250",
  "windows-1251": "cp1251 windows-1251 x-cp1251",
  "windows-1252":
    "ansi_x3.4-1968 ascii cp1252 cp819 csisolatin1 ibm819 iso-8859-1 iso-ir-100 iso8859-1 iso88591 iso_8859-1 " +
    "iso_8859-1:1987 l1 latin1 us-ascii windows-1252 x-cp1252",
  "windows-1253": "cp1253 windows-1253 x-cp1253",
  "windows-1254":
    "cp1254 csisolatin5 iso-8859-9 iso-ir-148 iso8859-9 iso88599 iso_8859-9 iso_8859-9:1989 l5 latin5 " +
    "windows-1254 x-cp1254",
  "windows-1255": "cp1255 windows-1255 x-cp1255",
  "windows-1256": "cp1256 windows-1256 x-cp1256",
  "windows-1257": "cp1257 windows-1257 x-cp1257",
  "windows-1258": "cp1258 windows-1258 x-cp1258",
  "x-mac-cyrillic": "x-mac-cyrillic x-mac-ukrainian",
  GBK: "chinese csgb2312 csiso58gb231280 gb2312 gb_2312 gb_2312-80 gbk iso-ir-58 x-gbk",
  gb18030: "gb18030",
  Big5: "big5 big5-hkscs cn-big5 csbig5 x-x-big5",
  "EUC-JP": "cseucpkdfmtjapanese euc-jp x-euc-jp",
  "ISO-2022-JP": "csiso2022jp iso-2022-jp",
  Shift_JIS: "csshiftjis ms932 ms_kanji shift-jis shift_jis sjis windows-31j x-sjis",
  "EUC-KR":
    "cseuckr csksc56011987 euc-kr iso-ir-149 korean ks_c_5601-1987 ks_c_5601-1989 ksc5601 ksc_5601 windows-949",
  replacement: "csiso2022kr hz-gb-2312 iso-2022-cn iso-2022-cn-ext iso-2022-kr replacement",
  "UTF-16BE": "unicodefffe utf-16be",
  "UTF-16LE": "csunicode iso-10646-ucs-2 ucs-2 unicode unicodefeff utf-16 utf-16le",
  "x-user-defined": "x-user-defined",
};

/** Encodings in the table whose labels count as unknown (AECS-1 §4.3.2). */
const UNKNOWN_ENCODINGS = new Set(["replacement", "x-user-defined"]);

const LABELS = new Map<string, string>();
for (const [name, labels] of Object.entries(WHATWG_ENCODINGS)) {
  for (const label of labels.split(" ")) LABELS.set(label, name);
}

/** The TextDecoder label of each multi-octet encoding (GBK decodes with the gb18030 decoder). */
const MULTI_OCTET: Record<string, string> = {
  "UTF-8": "utf-8",
  GBK: "gb18030",
  gb18030: "gb18030",
  Big5: "big5",
  "EUC-JP": "euc-jp",
  "ISO-2022-JP": "iso-2022-jp",
  Shift_JIS: "shift_jis",
  "EUC-KR": "euc-kr",
  "UTF-16BE": "utf-16be",
  "UTF-16LE": "utf-16le",
};

/** Byte order marks and the encoding each selects (WHATWG "decode", BOM sniffing). */
const BOMS: Array<[number[], string]> = [
  [[0xef, 0xbb, 0xbf], "UTF-8"],
  [[0xfe, 0xff], "UTF-16BE"],
  [[0xff, 0xfe], "UTF-16LE"],
];

/**
 * The WHATWG encoding a label names, or null for no label or an unknown one; `ignored` is true
 * for a label that is non-empty after trimming and unknown.
 */
export function encodingForLabel(label: string | null | undefined): { name: string | null; ignored: boolean } {
  const key = asciiLower(trimAsciiWhitespace(label ?? ""));
  let name = LABELS.get(key) ?? null;
  if (name !== null && UNKNOWN_ENCODINGS.has(name)) name = null;
  return { name, ignored: key !== "" && name === null };
}

/** Decode with TextDecoder. `replaced` is true when U+FFFD replaced octets. */
function decodeWithTextDecoder(bytes: Uint8Array, label: string): { text: string; replaced: boolean } {
  // ignoreBOM: a byte order mark was already handled; any other U+FEFF is text.
  try {
    return { text: new TextDecoder(label, { fatal: true, ignoreBOM: true }).decode(bytes), replaced: false };
  } catch {
    return { text: new TextDecoder(label, { ignoreBOM: true }).decode(bytes), replaced: true };
  }
}

/**
 * Shift_JIS. The ICU decoder behind TextDecoder swaps 0x1A, 0x1C and 0x7F and rejects a lone
 * 0x80, where the WHATWG decoder maps each of these octets, outside a two-octet sequence, to
 * the code point of the same value. Those octets are decoded here; the runs between them go to
 * TextDecoder.
 */
function decodeShiftJis(bytes: Uint8Array): { text: string; replaced: boolean } {
  let text = "";
  let replaced = false;
  let runStart = 0;
  let lead = false;
  for (let i = 0; i < bytes.length; i++) {
    const byte = bytes[i]!;
    if (lead) {
      lead = false;
      if ((byte >= 0x40 && byte <= 0x7e) || (byte >= 0x80 && byte <= 0xfc)) continue; // a trail octet
    }
    if (byte === 0x1a || byte === 0x1c || byte === 0x7f || byte === 0x80) {
      const run = decodeWithTextDecoder(bytes.subarray(runStart, i), "shift_jis");
      text += run.text + String.fromCharCode(byte);
      replaced ||= run.replaced;
      runStart = i + 1;
      continue;
    }
    if ((byte >= 0x81 && byte <= 0x9f) || (byte >= 0xe0 && byte <= 0xfc)) lead = true;
  }
  const run = decodeWithTextDecoder(bytes.subarray(runStart), "shift_jis");
  return { text: text + run.text, replaced: replaced || run.replaced };
}

/** Decode with a known WHATWG encoding. `replaced` is true when U+FFFD replaced octets. */
function decodeWith(bytes: Uint8Array, name: string): { text: string; replaced: boolean } {
  if (name === "Shift_JIS") return decodeShiftJis(bytes);
  const multi = MULTI_OCTET[name];
  if (multi !== undefined) return decodeWithTextDecoder(bytes, multi);
  const high = SINGLE_BYTE[name]!;
  let text = "";
  let replaced = false;
  for (let i = 0; i < bytes.length; i += 0x2000) {
    const codes: number[] = [];
    const end = Math.min(bytes.length, i + 0x2000);
    for (let j = i; j < end; j++) {
      const byte = bytes[j]!;
      if (byte < 0x80) {
        codes.push(byte);
        continue;
      }
      const code = high.charCodeAt(byte - 0x80);
      if (code === 0xfffd) replaced = true;
      codes.push(code);
    }
    text += String.fromCharCode(...codes);
  }
  return { text, replaced };
}

/** WHATWG windows-1252, which defines every octet. */
export function decodeWindows1252(bytes: Uint8Array): string {
  return decodeWith(bytes, "windows-1252").text;
}

/**
 * Decode octets labelled with `label`, absent when there is no charset (as for a header field
 * value), per AECS-1 §4.3.2, byte order mark rule included.
 */
export function decodeBytes(bytes: Uint8Array, label: string | null | undefined): Decoded {
  const { name, ignored } = encodingForLabel(label);
  for (const [bom, bomName] of BOMS) {
    if (bytes.length >= bom.length && bom.every((byte, index) => bytes[index] === byte)) {
      const decoded = decodeWith(bytes.subarray(bom.length), bomName);
      return { text: decoded.text, fallback: ignored || decoded.replaced };
    }
  }
  if (name !== null) {
    const decoded = decodeWith(bytes, name);
    return { text: decoded.text, fallback: ignored || decoded.replaced };
  }
  try {
    return { text: new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes), fallback: ignored };
  } catch {
    return { text: decodeWindows1252(bytes), fallback: true };
  }
}

const isAsciiWhitespace = (ch: string | undefined): boolean =>
  ch === " " || ch === "\t" || ch === "\n" || ch === "\f" || ch === "\r";

/** Trim ASCII whitespace from both ends. A scan: linear on long runs. */
function trimAsciiWhitespace(value: string): string {
  let from = 0;
  let to = value.length;
  while (from < to && isAsciiWhitespace(value[from])) from++;
  while (to > from && isAsciiWhitespace(value[to - 1])) to--;
  return value.slice(from, to);
}

function asciiLower(value: string): string {
  return value.replace(/[A-Z]+/g, (upper) => upper.toLowerCase());
}
