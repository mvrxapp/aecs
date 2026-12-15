/**
 * The WHATWG Encoding Standard's decoders for EUC-KR, Big5, Shift_JIS, EUC-JP and
 * ISO-2022-JP, over the WHATWG indexes in cjk-tables.ts (AECS-1 §4.3.2). Node's TextDecoder
 * uses ICU converters for these, which differ from the WHATWG decoders on valid input (the
 * Unified Hangul extension of EUC-KR, the HKSCS part of Big5) and on invalid input (how many
 * U+FFFD and where decoding resumes).
 *
 * Each decoder follows the standard's handler step by step: an error is U+FFFD (replacement
 * error mode) and "restore to the queue" steps back over the octets restored. `replaced` is
 * true when an error produced U+FFFD.
 */
import {
  BIG5_RUNS,
  BIG5_SIZE,
  EUC_KR_RUNS,
  EUC_KR_SIZE,
  type IndexRuns,
  JIS0208_RUNS,
  JIS0208_SIZE,
  JIS0212_RUNS,
  JIS0212_SIZE,
} from "./cjk-tables.js";

export interface MultiOctetDecoded {
  text: string;
  replaced: boolean;
}

/** An index as a code point per pointer, 0 where the pointer has none (no index maps to U+0000). */
function expandIndex(runs: IndexRuns, size: number): Uint32Array {
  const table = new Uint32Array(size);
  for (const [first, codePoints] of runs) {
    let pointer = first;
    for (const ch of codePoints) table[pointer++] = ch.codePointAt(0)!;
  }
  return table;
}

const tables = new Map<IndexRuns, Uint32Array>();

/** An index, expanded on first use. */
function index(runs: IndexRuns, size: number): Uint32Array {
  let table = tables.get(runs);
  if (table === undefined) {
    table = expandIndex(runs, size);
    tables.set(runs, table);
  }
  return table;
}

/** Collects decoded code points into a string in bounded slices. */
class Output {
  replaced = false;
  private text = "";
  private pending: number[] = [];

  push(codePoint: number): void {
    this.pending.push(codePoint);
    if (this.pending.length >= 0x2000) this.flushPending();
  }

  error(): void {
    this.replaced = true;
    this.push(0xfffd);
  }

  private flushPending(): void {
    this.text += String.fromCodePoint(...this.pending);
    this.pending = [];
  }

  result(): MultiOctetDecoded {
    if (this.pending.length) this.flushPending();
    return { text: this.text, replaced: this.replaced };
  }
}

const isAscii = (byte: number): boolean => byte >= 0 && byte < 0x80;

/** End of queue, as a byte value outside 0 to 0xFF. */
const EOQ = -1;

/** EUC-KR: a leading 0x81 to 0xFE and a trailing 0x41 to 0xFE index index-euc-kr. */
export function decodeEucKr(bytes: Uint8Array): MultiOctetDecoded {
  const table = index(EUC_KR_RUNS, EUC_KR_SIZE);
  const out = new Output();
  let leading = 0;
  for (let i = 0; i <= bytes.length; i++) {
    const byte = i < bytes.length ? bytes[i]! : EOQ;
    if (byte === EOQ) {
      if (leading !== 0) out.error();
      break;
    }
    if (leading !== 0) {
      const pointer = byte >= 0x41 && byte <= 0xfe ? (leading - 0x81) * 190 + (byte - 0x41) : -1;
      leading = 0;
      const codePoint = pointer >= 0 ? table[pointer]! : 0;
      if (codePoint !== 0) {
        out.push(codePoint);
        continue;
      }
      if (isAscii(byte)) i--; // restore byte
      out.error();
      continue;
    }
    if (isAscii(byte)) out.push(byte);
    else if (byte >= 0x81 && byte <= 0xfe) leading = byte;
    else out.error();
  }
  return out.result();
}

/** The four Big5 pointers that decode to two code points each. */
const BIG5_PAIRS = new Map<number, [number, number]>([
  [1133, [0x00ca, 0x0304]],
  [1135, [0x00ca, 0x030c]],
  [1164, [0x00ea, 0x0304]],
  [1166, [0x00ea, 0x030c]],
]);

/**
 * Big5: a leading 0x81 to 0xFE and a trailing 0x40 to 0x7E or 0xA1 to 0xFE index index-big5
 * (HKSCS included); pointers 1133, 1135, 1164 and 1166 give two code points.
 */
export function decodeBig5(bytes: Uint8Array): MultiOctetDecoded {
  const table = index(BIG5_RUNS, BIG5_SIZE);
  const out = new Output();
  let leading = 0;
  for (let i = 0; i <= bytes.length; i++) {
    const byte = i < bytes.length ? bytes[i]! : EOQ;
    if (byte === EOQ) {
      if (leading !== 0) out.error();
      break;
    }
    if (leading !== 0) {
      const offset = byte < 0x7f ? 0x40 : 0x62;
      const pointer =
        (byte >= 0x40 && byte <= 0x7e) || (byte >= 0xa1 && byte <= 0xfe) ? (leading - 0x81) * 157 + (byte - offset) : -1;
      leading = 0;
      const pair = BIG5_PAIRS.get(pointer);
      if (pair !== undefined) {
        out.push(pair[0]);
        out.push(pair[1]);
        continue;
      }
      const codePoint = pointer >= 0 ? table[pointer]! : 0;
      if (codePoint !== 0) {
        out.push(codePoint);
        continue;
      }
      if (isAscii(byte)) i--; // restore byte
      out.error();
      continue;
    }
    if (isAscii(byte)) out.push(byte);
    else if (byte >= 0x81 && byte <= 0xfe) leading = byte;
    else out.error();
  }
  return out.result();
}

/**
 * Shift_JIS: an ASCII octet and 0x80 are themselves, 0xA1 to 0xDF half-width katakana; a
 * leading 0x81 to 0x9F or 0xE0 to 0xFC and a trailing 0x40 to 0x7E or 0x80 to 0xFC index
 * index-jis0208, pointers 8836 to 10715 being private use (Windows EUDC).
 */
export function decodeShiftJis(bytes: Uint8Array): MultiOctetDecoded {
  const table = index(JIS0208_RUNS, JIS0208_SIZE);
  const out = new Output();
  let leading = 0;
  for (let i = 0; i <= bytes.length; i++) {
    const byte = i < bytes.length ? bytes[i]! : EOQ;
    if (byte === EOQ) {
      if (leading !== 0) out.error();
      break;
    }
    if (leading !== 0) {
      const offset = byte < 0x7f ? 0x40 : 0x41;
      const leadingOffset = leading < 0xa0 ? 0x81 : 0xc1;
      const pointer =
        (byte >= 0x40 && byte <= 0x7e) || (byte >= 0x80 && byte <= 0xfc)
          ? (leading - leadingOffset) * 188 + (byte - offset)
          : -1;
      leading = 0;
      if (pointer >= 8836 && pointer <= 10715) {
        out.push(0xe000 - 8836 + pointer);
        continue;
      }
      const codePoint = pointer >= 0 ? table[pointer]! : 0;
      if (codePoint !== 0) {
        out.push(codePoint);
        continue;
      }
      if (isAscii(byte)) i--; // restore byte
      out.error();
      continue;
    }
    if (isAscii(byte) || byte === 0x80) out.push(byte);
    else if (byte >= 0xa1 && byte <= 0xdf) out.push(0xff61 - 0xa1 + byte);
    else if ((byte >= 0x81 && byte <= 0x9f) || (byte >= 0xe0 && byte <= 0xfc)) leading = byte;
    else out.error();
  }
  return out.result();
}

/**
 * EUC-JP: 0x8E then 0xA1 to 0xDF is half-width katakana; 0x8F then two octets 0xA1 to 0xFE
 * index index-jis0212; two octets 0xA1 to 0xFE index index-jis0208.
 */
export function decodeEucJp(bytes: Uint8Array): MultiOctetDecoded {
  const jis0208 = index(JIS0208_RUNS, JIS0208_SIZE);
  const jis0212 = index(JIS0212_RUNS, JIS0212_SIZE);
  const out = new Output();
  let leading = 0;
  let use0212 = false;
  for (let i = 0; i <= bytes.length; i++) {
    const byte = i < bytes.length ? bytes[i]! : EOQ;
    if (byte === EOQ) {
      if (leading !== 0) out.error();
      break;
    }
    if (leading === 0x8e && byte >= 0xa1 && byte <= 0xdf) {
      leading = 0;
      out.push(0xff61 - 0xa1 + byte);
      continue;
    }
    if (leading === 0x8f && byte >= 0xa1 && byte <= 0xfe) {
      use0212 = true;
      leading = byte;
      continue;
    }
    if (leading !== 0) {
      const lead = leading;
      leading = 0;
      let codePoint = 0;
      if (lead >= 0xa1 && lead <= 0xfe && byte >= 0xa1 && byte <= 0xfe) {
        codePoint = (use0212 ? jis0212 : jis0208)[(lead - 0xa1) * 94 + (byte - 0xa1)]!;
      }
      use0212 = false;
      if (codePoint !== 0) {
        out.push(codePoint);
        continue;
      }
      if (isAscii(byte)) i--; // restore byte
      out.error();
      continue;
    }
    if (isAscii(byte)) out.push(byte);
    else if (byte === 0x8e || byte === 0x8f || (byte >= 0xa1 && byte <= 0xfe)) leading = byte;
    else out.error();
  }
  return out.result();
}

const enum Iso2022JpState {
  Ascii,
  Roman,
  Katakana,
  LeadingByte,
  TrailingByte,
  EscapeStart,
  Escape,
}

/** ISO-2022-JP: the standard's state machine, escape sequences and output flag included. */
export function decodeIso2022Jp(bytes: Uint8Array): MultiOctetDecoded {
  const jis0208 = index(JIS0208_RUNS, JIS0208_SIZE);
  const out = new Output();
  let state = Iso2022JpState.Ascii;
  let outputState = Iso2022JpState.Ascii;
  let leading = 0;
  let output = false;
  for (let i = 0; i <= bytes.length; i++) {
    const byte = i < bytes.length ? bytes[i]! : EOQ;
    switch (state) {
      case Iso2022JpState.Ascii:
      case Iso2022JpState.Roman:
        if (byte === 0x1b) {
          state = Iso2022JpState.EscapeStart;
          continue;
        }
        if (byte === EOQ) return out.result();
        output = false;
        if (byte <= 0x7f && byte !== 0x0e && byte !== 0x0f) {
          if (state === Iso2022JpState.Roman && byte === 0x5c) out.push(0x00a5);
          else if (state === Iso2022JpState.Roman && byte === 0x7e) out.push(0x203e);
          else out.push(byte);
        } else out.error();
        continue;
      case Iso2022JpState.Katakana:
        if (byte === 0x1b) {
          state = Iso2022JpState.EscapeStart;
          continue;
        }
        if (byte === EOQ) return out.result();
        output = false;
        if (byte >= 0x21 && byte <= 0x5f) out.push(0xff61 - 0x21 + byte);
        else out.error();
        continue;
      case Iso2022JpState.LeadingByte:
        if (byte === 0x1b) {
          state = Iso2022JpState.EscapeStart;
          continue;
        }
        if (byte === EOQ) return out.result();
        output = false;
        if (byte >= 0x21 && byte <= 0x7e) {
          leading = byte;
          state = Iso2022JpState.TrailingByte;
        } else out.error();
        continue;
      case Iso2022JpState.TrailingByte: {
        if (byte === 0x1b) {
          state = Iso2022JpState.EscapeStart;
          out.error();
          continue;
        }
        state = Iso2022JpState.LeadingByte;
        if (byte >= 0x21 && byte <= 0x7e) {
          const codePoint = jis0208[(leading - 0x21) * 94 + (byte - 0x21)]!;
          if (codePoint !== 0) out.push(codePoint);
          else out.error();
          continue;
        }
        out.error();
        if (byte === EOQ) i--; // the end of the queue is read again
        continue;
      }
      case Iso2022JpState.EscapeStart:
        if (byte === 0x24 || byte === 0x28) {
          leading = byte;
          state = Iso2022JpState.Escape;
          continue;
        }
        i--; // restore byte (or read the end of the queue again)
        output = false;
        state = outputState;
        out.error();
        continue;
      case Iso2022JpState.Escape: {
        const lead = leading;
        leading = 0;
        let next: Iso2022JpState | null = null;
        if (lead === 0x28 && byte === 0x42) next = Iso2022JpState.Ascii;
        else if (lead === 0x28 && byte === 0x4a) next = Iso2022JpState.Roman;
        else if (lead === 0x28 && byte === 0x49) next = Iso2022JpState.Katakana;
        else if (lead === 0x24 && (byte === 0x40 || byte === 0x42)) next = Iso2022JpState.LeadingByte;
        if (next !== null) {
          state = next;
          outputState = next;
          const previous = output;
          output = true;
          if (previous) out.error();
          continue;
        }
        // Restore the leading octet, and the byte unless it is the end of the queue: both are
        // read again, the leading octet first.
        i -= 2;
        output = false;
        state = outputState;
        out.error();
        continue;
      }
    }
  }
  return out.result();
}
