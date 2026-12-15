"""Charset labels and decoding (AECS-1 §4.2, §4.3.2), as the WHATWG Encoding Standard does it.

A message-supplied label is only ever looked up in the WHATWG label table below, never passed
to Python's own alias lookup, which knows labels such as ``utf_7`` or ``unicode_escape``. The
same reading as specs/conformance/verify.py.

Every encoding is decoded with its WHATWG decoder and index (§4.3.2), from the package's own
copy of the index data, whatwg_indexes.json. Python's codecs decode only valid UTF-8 and
UTF-16, where they agree with the standard.
"""

from __future__ import annotations

import base64
import bisect
import codecs
import json
import os
import re
import zlib
from typing import Dict, List, Optional, Tuple

# The WHATWG Encoding Standard label table: encoding name, then its labels.
WHATWG_ENCODINGS = {
    "UTF-8": "unicode-1-1-utf-8 unicode11utf8 unicode20utf8 utf-8 utf8 x-unicode20utf8",
    "IBM866": "866 cp866 csibm866 ibm866",
    "ISO-8859-2": "csisolatin2 iso-8859-2 iso-ir-101 iso8859-2 iso88592 iso_8859-2 iso_8859-2:1987 l2 latin2",
    "ISO-8859-3": "csisolatin3 iso-8859-3 iso-ir-109 iso8859-3 iso88593 iso_8859-3 iso_8859-3:1988 l3 latin3",
    "ISO-8859-4": "csisolatin4 iso-8859-4 iso-ir-110 iso8859-4 iso88594 iso_8859-4 iso_8859-4:1988 l4 latin4",
    "ISO-8859-5": "csisolatincyrillic cyrillic iso-8859-5 iso-ir-144 iso8859-5 iso88595 iso_8859-5 "
                  "iso_8859-5:1988",
    "ISO-8859-6": "arabic asmo-708 csiso88596e csiso88596i csisolatinarabic ecma-114 iso-8859-6 "
                  "iso-8859-6-e iso-8859-6-i iso-ir-127 iso8859-6 iso88596 iso_8859-6 iso_8859-6:1987",
    "ISO-8859-7": "csisolatingreek ecma-118 elot_928 greek greek8 iso-8859-7 iso-ir-126 iso8859-7 "
                  "iso88597 iso_8859-7 iso_8859-7:1987 sun_eu_greek",
    "ISO-8859-8": "csiso88598e csisolatinhebrew hebrew iso-8859-8 iso-8859-8-e iso-ir-138 iso8859-8 "
                  "iso88598 iso_8859-8 iso_8859-8:1988 visual",
    "ISO-8859-8-I": "csiso88598i iso-8859-8-i logical",
    "ISO-8859-10": "csisolatin6 iso-8859-10 iso-ir-157 iso8859-10 iso885910 l6 latin6",
    "ISO-8859-13": "iso-8859-13 iso8859-13 iso885913",
    "ISO-8859-14": "iso-8859-14 iso8859-14 iso885914",
    "ISO-8859-15": "csisolatin9 iso-8859-15 iso8859-15 iso885915 iso_8859-15 l9",
    "ISO-8859-16": "iso-8859-16",
    "KOI8-R": "cskoi8r koi koi8 koi8-r koi8_r",
    "KOI8-U": "koi8-ru koi8-u",
    "macintosh": "csmacintosh mac macintosh x-mac-roman",
    "windows-874": "dos-874 iso-8859-11 iso8859-11 iso885911 tis-620 windows-874",
    "windows-1250": "cp1250 windows-1250 x-cp1250",
    "windows-1251": "cp1251 windows-1251 x-cp1251",
    "windows-1252": "ansi_x3.4-1968 ascii cp1252 cp819 csisolatin1 ibm819 iso-8859-1 iso-ir-100 iso8859-1 "
                    "iso88591 iso_8859-1 iso_8859-1:1987 l1 latin1 us-ascii windows-1252 x-cp1252",
    "windows-1253": "cp1253 windows-1253 x-cp1253",
    "windows-1254": "cp1254 csisolatin5 iso-8859-9 iso-ir-148 iso8859-9 iso88599 iso_8859-9 iso_8859-9:1989 "
                    "l5 latin5 windows-1254 x-cp1254",
    "windows-1255": "cp1255 windows-1255 x-cp1255",
    "windows-1256": "cp1256 windows-1256 x-cp1256",
    "windows-1257": "cp1257 windows-1257 x-cp1257",
    "windows-1258": "cp1258 windows-1258 x-cp1258",
    "x-mac-cyrillic": "x-mac-cyrillic x-mac-ukrainian",
    "GBK": "chinese csgb2312 csiso58gb231280 gb2312 gb_2312 gb_2312-80 gbk iso-ir-58 x-gbk",
    "gb18030": "gb18030",
    "Big5": "big5 big5-hkscs cn-big5 csbig5 x-x-big5",
    "EUC-JP": "cseucpkdfmtjapanese euc-jp x-euc-jp",
    "ISO-2022-JP": "csiso2022jp iso-2022-jp",
    "Shift_JIS": "csshiftjis ms932 ms_kanji shift-jis shift_jis sjis windows-31j x-sjis",
    "EUC-KR": "cseuckr csksc56011987 euc-kr iso-ir-149 korean ks_c_5601-1987 ks_c_5601-1989 ksc5601 "
              "ksc_5601 windows-949",
    "replacement": "csiso2022kr hz-gb-2312 iso-2022-cn iso-2022-cn-ext iso-2022-kr replacement",
    "UTF-16BE": "unicodefffe utf-16be",
    "UTF-16LE": "csunicode iso-10646-ucs-2 ucs-2 unicode unicodefeff utf-16 utf-16le",
    "x-user-defined": "x-user-defined",
}
LABELS = {label: name for name, labels in WHATWG_ENCODINGS.items() for label in labels.split()}
# Listed so that the table is complete, but both count as unknown (§4.3.2).
UNKNOWN_ENCODINGS = {"replacement", "x-user-defined"}

# A byte order mark selects its encoding and is removed (WHATWG "decode", BOM sniffing).
BOMS = ((b"\xef\xbb\xbf", "UTF-8"), (b"\xfe\xff", "UTF-16BE"), (b"\xff\xfe", "UTF-16LE"))
_ASCII_WS = "\t\n\f\r "
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# The WHATWG index each single-byte encoding decodes with.
SINGLE_BYTE_INDEX = {
    "IBM866": "ibm866", "ISO-8859-2": "iso-8859-2", "ISO-8859-3": "iso-8859-3",
    "ISO-8859-4": "iso-8859-4", "ISO-8859-5": "iso-8859-5", "ISO-8859-6": "iso-8859-6",
    "ISO-8859-7": "iso-8859-7", "ISO-8859-8": "iso-8859-8", "ISO-8859-8-I": "iso-8859-8",
    "ISO-8859-10": "iso-8859-10", "ISO-8859-13": "iso-8859-13", "ISO-8859-14": "iso-8859-14",
    "ISO-8859-15": "iso-8859-15", "ISO-8859-16": "iso-8859-16", "KOI8-R": "koi8-r",
    "KOI8-U": "koi8-u", "macintosh": "macintosh", "windows-874": "windows-874",
    "windows-1250": "windows-1250", "windows-1251": "windows-1251", "windows-1252": "windows-1252",
    "windows-1253": "windows-1253", "windows-1254": "windows-1254", "windows-1255": "windows-1255",
    "windows-1256": "windows-1256", "windows-1257": "windows-1257", "windows-1258": "windows-1258",
    "x-mac-cyrillic": "x-mac-cyrillic",
}

# --- WHATWG index data ---------------------------------------------------------------
#
# whatwg_indexes.json is this package's compact copy of the WHATWG Encoding Standard index
# files, at the snapshot AECS-1 names. tools/generate_indexes.py made it, records the source,
# commit and dates in it, and describes the format. Each index is expanded on first use.

_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatwg_indexes.json")
_INDEX_DATA: Optional[dict] = None
_INDEXES: Dict[str, List[Optional[int]]] = {}
_GB18030_RANGES: List[Tuple[int, int]] = []


def _data() -> dict:
    global _INDEX_DATA
    if _INDEX_DATA is None:
        with open(_INDEX_FILE, encoding="utf-8") as handle:
            _INDEX_DATA = json.load(handle)
    return _INDEX_DATA


def index(name: str) -> List[Optional[int]]:
    """The named WHATWG index as a list: position is the pointer, value the code point or None."""
    if name not in _INDEXES:
        packed = base64.b64decode("".join(_data()["indexes"][name]["runs"]))
        points: List[Optional[int]] = []
        pointer, point = -1, 0
        for run in zlib.decompress(packed).decode("ascii").split():
            gap, delta, length = (int(part) for part in run.split(","))
            pointer += gap + 1
            point += delta
            points.extend([None] * (pointer - len(points)))
            points.extend(range(point, point + length))
            pointer += length - 1
            point += length - 1
        _INDEXES[name] = points
    return _INDEXES[name]


def _index_point(points: List[Optional[int]], pointer: Optional[int]) -> Optional[int]:
    if pointer is None or not 0 <= pointer < len(points):
        return None
    return points[pointer]


def _gb18030_ranges_point(pointer: int) -> Optional[int]:
    """The WHATWG "index gb18030 ranges code point"."""
    if 39419 < pointer < 189000 or pointer > 1237575:
        return None
    if pointer == 7457:
        return 0xE7C7
    if not _GB18030_RANGES:
        _GB18030_RANGES.extend(tuple(pair) for pair in _data()["indexes"]["gb18030-ranges"]["ranges"])
    found = bisect.bisect_right(_GB18030_RANGES, (pointer, 0x10FFFF)) - 1
    offset, point = _GB18030_RANGES[found] if found >= 0 else (0, 0)
    return point + pointer - offset


# --- decoders ------------------------------------------------------------------------
#
# Each decoder follows the WHATWG Encoding Standard's algorithm for its encoding: an error is
# one U+FFFD, and where the standard "restores" octets to the input they are read again.
# Runs of ASCII octets are copied in one step where the algorithm returns them unchanged.
# Every decoder reads each octet a bounded number of times, so the work is linear.

_ASCII_RUN = re.compile(rb"[\x00-\x7f]+")
_REPLACEMENT = "\ufffd"


class _Out:
    __slots__ = ("parts", "replaced")

    def __init__(self) -> None:
        self.parts: List[str] = []
        self.replaced = False

    def error(self) -> None:
        self.parts.append(_REPLACEMENT)
        self.replaced = True

    def result(self) -> Tuple[str, bool]:
        return "".join(self.parts), self.replaced


def _ascii_run(octets: bytes, i: int, out: _Out) -> int:
    match = _ASCII_RUN.match(octets, i)
    out.parts.append(match.group().decode("ascii"))
    return match.end()


def _decode_gb18030(octets: bytes) -> Tuple[str, bool]:
    """gb18030 decoder (also GBK's decoder)."""
    points = index("gb18030")
    out, i, n = _Out(), 0, len(octets)
    while i < n:
        first = octets[i]
        if first < 0x80:
            i = _ascii_run(octets, i, out)
            continue
        if first == 0x80:
            out.parts.append("\u20ac")
            i += 1
            continue
        if first == 0xFF or i + 1 >= n:
            out.error()
            i = n if first != 0xFF else i + 1
            continue
        second = octets[i + 1]
        if 0x30 <= second <= 0x39:
            if i + 2 >= n:
                out.error()
                break
            third = octets[i + 2]
            if not 0x81 <= third <= 0xFE:
                out.error()
                i += 1  # the second and third octets are read again
                continue
            if i + 3 >= n:
                out.error()
                break
            fourth = octets[i + 3]
            if not 0x30 <= fourth <= 0x39:
                out.error()
                i += 1  # the second, third and fourth octets are read again
                continue
            point = _gb18030_ranges_point((first - 0x81) * 12600 + (second - 0x30) * 1260
                                          + (third - 0x81) * 10 + fourth - 0x30)
            if point is None:
                out.error()
            else:
                out.parts.append(chr(point))
            i += 4
            continue
        pointer = None
        if 0x40 <= second <= 0x7E or 0x80 <= second <= 0xFE:
            pointer = (first - 0x81) * 190 + second - (0x40 if second < 0x7F else 0x41)
        point = _index_point(points, pointer)
        if point is not None:
            out.parts.append(chr(point))
            i += 2
        else:
            out.error()
            i += 1 if second < 0x80 else 2
    return out.result()


_BIG5_PAIRS = {1133: "\u00ca\u0304", 1135: "\u00ca\u030c", 1164: "\u00ea\u0304",
               1166: "\u00ea\u030c"}


def _decode_big5(octets: bytes) -> Tuple[str, bool]:
    points = index("big5")
    out, i, n = _Out(), 0, len(octets)
    while i < n:
        lead = octets[i]
        if lead < 0x80:
            i = _ascii_run(octets, i, out)
            continue
        if not 0x81 <= lead <= 0xFE or i + 1 >= n:
            out.error()
            i = i + 1 if not 0x81 <= lead <= 0xFE else n
            continue
        byte = octets[i + 1]
        pointer = None
        if 0x40 <= byte <= 0x7E or 0xA1 <= byte <= 0xFE:
            pointer = (lead - 0x81) * 157 + byte - (0x40 if byte < 0x7F else 0x62)
        if pointer in _BIG5_PAIRS:
            out.parts.append(_BIG5_PAIRS[pointer])
            i += 2
            continue
        point = _index_point(points, pointer)
        if point is not None:
            out.parts.append(chr(point))
            i += 2
        else:
            out.error()
            i += 1 if byte < 0x80 else 2
    return out.result()


def _decode_euc_kr(octets: bytes) -> Tuple[str, bool]:
    points = index("euc-kr")
    out, i, n = _Out(), 0, len(octets)
    while i < n:
        lead = octets[i]
        if lead < 0x80:
            i = _ascii_run(octets, i, out)
            continue
        if not 0x81 <= lead <= 0xFE or i + 1 >= n:
            out.error()
            i = i + 1 if not 0x81 <= lead <= 0xFE else n
            continue
        byte = octets[i + 1]
        pointer = (lead - 0x81) * 190 + byte - 0x41 if 0x41 <= byte <= 0xFE else None
        point = _index_point(points, pointer)
        if point is not None:
            out.parts.append(chr(point))
            i += 2
        else:
            out.error()
            i += 1 if byte < 0x80 else 2
    return out.result()


def _decode_euc_jp(octets: bytes) -> Tuple[str, bool]:
    jis0208 = index("jis0208")
    out, i, n = _Out(), 0, len(octets)
    while i < n:
        lead = octets[i]
        if lead < 0x80:
            i = _ascii_run(octets, i, out)
            continue
        if not (lead in (0x8E, 0x8F) or 0xA1 <= lead <= 0xFE):
            out.error()
            i += 1
            continue
        if i + 1 >= n:
            out.error()
            break
        byte = octets[i + 1]
        if lead == 0x8E and 0xA1 <= byte <= 0xDF:
            out.parts.append(chr(0xFF61 - 0xA1 + byte))
            i += 2
            continue
        table = jis0208
        if lead == 0x8F and 0xA1 <= byte <= 0xFE:
            # JIS X 0212: the octet after 0x8F is the lead of the pair that follows.
            if i + 2 >= n:
                out.error()
                break
            table, lead, i = index("jis0212"), byte, i + 1
            byte = octets[i + 1]
        point = None
        if 0xA1 <= lead <= 0xFE and 0xA1 <= byte <= 0xFE:
            point = _index_point(table, (lead - 0xA1) * 94 + byte - 0xA1)
        if point is not None:
            out.parts.append(chr(point))
            i += 2
        else:
            out.error()
            i += 1 if byte < 0x80 else 2
    return out.result()


def _decode_shift_jis(octets: bytes) -> Tuple[str, bool]:
    points = index("jis0208")
    out, i, n = _Out(), 0, len(octets)
    while i < n:
        lead = octets[i]
        if lead < 0x80:
            i = _ascii_run(octets, i, out)
            continue
        if lead == 0x80:
            out.parts.append("\x80")
            i += 1
            continue
        if 0xA1 <= lead <= 0xDF:
            out.parts.append(chr(0xFF61 - 0xA1 + lead))
            i += 1
            continue
        if not (0x81 <= lead <= 0x9F or 0xE0 <= lead <= 0xFC):
            out.error()
            i += 1
            continue
        if i + 1 >= n:
            out.error()
            break
        byte = octets[i + 1]
        pointer = None
        if 0x40 <= byte <= 0x7E or 0x80 <= byte <= 0xFC:
            pointer = ((lead - (0x81 if lead < 0xA0 else 0xC1)) * 188
                       + byte - (0x40 if byte < 0x7F else 0x41))
        if pointer is not None and 8836 <= pointer <= 10715:
            out.parts.append(chr(0xE000 - 8836 + pointer))
            i += 2
            continue
        point = _index_point(points, pointer)
        if point is not None:
            out.parts.append(chr(point))
            i += 2
        else:
            out.error()
            i += 1 if byte < 0x80 else 2
    return out.result()


def _decode_iso_2022_jp(octets: bytes) -> Tuple[str, bool]:
    """ISO-2022-JP decoder: the standard's states, one octet (or the end) at a time."""
    points = index("jis0208")
    out, i, n = _Out(), 0, len(octets)
    state = output_state = "ascii"
    leading, output = 0, False
    while True:
        byte = octets[i] if i < n else None
        i += 1
        if state in ("ascii", "roman", "katakana", "leading"):
            if byte == 0x1B:
                state = "escape start"
                continue
            if byte is None:
                break
            output = False
            if state == "ascii" and byte <= 0x7F and byte not in (0x0E, 0x0F):
                out.parts.append(chr(byte))
            elif state == "roman" and byte <= 0x7F and byte not in (0x0E, 0x0F):
                out.parts.append({0x5C: "\u00a5", 0x7E: "\u203e"}.get(byte, chr(byte)))
            elif state == "katakana" and 0x21 <= byte <= 0x5F:
                out.parts.append(chr(0xFF61 - 0x21 + byte))
            elif state == "leading" and 0x21 <= byte <= 0x7E:
                leading, state = byte, "trailing"
            else:
                out.error()
        elif state == "trailing":
            if byte == 0x1B:
                state = "escape start"
                out.error()
                continue
            state = "leading"
            point = None
            if byte is not None and 0x21 <= byte <= 0x7E:
                point = _index_point(points, (leading - 0x21) * 94 + byte - 0x21)
            if point is None:
                out.error()
            else:
                out.parts.append(chr(point))
            if byte is None:
                i -= 1  # the end is read again, in the leading byte state
        elif state == "escape start":
            if byte in (0x24, 0x28):
                leading, state = byte, "escape"
                continue
            i -= 1  # the octet (or the end) is read again
            output, state = False, output_state
            out.error()
        else:  # escape
            lead, leading = leading, 0
            new_state = None
            if lead == 0x28 and byte == 0x42:
                new_state = "ascii"
            elif lead == 0x28 and byte == 0x4A:
                new_state = "roman"
            elif lead == 0x28 and byte == 0x49:
                new_state = "katakana"
            elif lead == 0x24 and byte in (0x40, 0x42):
                new_state = "leading"
            if new_state is not None:
                state = output_state = new_state
                if output:
                    out.error()
                output = True
                continue
            i -= 2  # the lead, and the octet when there was one, are read again
            output, state = False, output_state
            out.error()
    return out.result()


def _decode_utf8(octets: bytes) -> Tuple[str, bool]:
    """UTF-8 decoder. Valid input is decoded by Python's codec; otherwise the standard's
    algorithm runs, so that the number of U+FFFD is the standard's."""
    try:
        return octets.decode("utf-8"), False
    except UnicodeDecodeError:
        pass
    out, i, n = _Out(), 0, len(octets)
    needed = seen = code = 0
    lower, upper = 0x80, 0xBF
    while i < n:
        byte = octets[i]
        if needed == 0:
            if byte < 0x80:
                i = _ascii_run(octets, i, out)
                continue
            i += 1
            if 0xC2 <= byte <= 0xDF:
                needed, code = 1, byte & 0x1F
            elif 0xE0 <= byte <= 0xEF:
                lower = 0xA0 if byte == 0xE0 else 0x80
                upper = 0x9F if byte == 0xED else 0xBF
                needed, code = 2, byte & 0xF
            elif 0xF0 <= byte <= 0xF4:
                lower = 0x90 if byte == 0xF0 else 0x80
                upper = 0x8F if byte == 0xF4 else 0xBF
                needed, code = 3, byte & 0x7
            else:
                out.error()
            continue
        if not lower <= byte <= upper:
            needed = seen = code = 0
            lower, upper = 0x80, 0xBF
            out.error()  # the octet is read again
            continue
        i += 1
        lower, upper = 0x80, 0xBF
        code = (code << 6) | (byte & 0x3F)
        seen += 1
        if seen == needed:
            out.parts.append(chr(code))
            needed = seen = code = 0
    if needed:
        out.error()
    return out.result()


def _decode_utf16(octets: bytes, big_endian: bool) -> Tuple[str, bool]:
    """UTF-16BE or UTF-16LE decoder: Python's codec for valid input, else the standard's."""
    try:
        return octets.decode("utf-16-be" if big_endian else "utf-16-le"), False
    except UnicodeDecodeError:
        pass
    out, i, n = _Out(), 0, len(octets)
    surrogate = None
    while i + 1 < n:
        first, second = octets[i], octets[i + 1]
        i += 2
        unit = (first << 8) + second if big_endian else (second << 8) + first
        if surrogate is not None:
            lead, surrogate = surrogate, None
            if 0xDC00 <= unit <= 0xDFFF:
                out.parts.append(chr(0x10000 + ((lead - 0xD800) << 10) + unit - 0xDC00))
                continue
            out.error()
            i -= 2  # the two octets are read again
            continue
        if 0xD800 <= unit <= 0xDBFF:
            surrogate = unit
        elif 0xDC00 <= unit <= 0xDFFF:
            out.error()
        else:
            out.parts.append(chr(unit))
    if i < n or surrogate is not None:
        out.error()
    return out.result()


_MULTI_OCTET = {
    "UTF-8": _decode_utf8, "UTF-16BE": lambda octets: _decode_utf16(octets, True),
    "UTF-16LE": lambda octets: _decode_utf16(octets, False), "GBK": _decode_gb18030,
    "gb18030": _decode_gb18030, "Big5": _decode_big5, "EUC-JP": _decode_euc_jp,
    "ISO-2022-JP": _decode_iso_2022_jp, "Shift_JIS": _decode_shift_jis, "EUC-KR": _decode_euc_kr,
}

# Single-byte decoding tables, built on first use: (256-character table, octets with a mapping).
_TABLES: Dict[str, Tuple[str, bytes]] = {}


def _table(name: str) -> Tuple[str, bytes]:
    """The decoding table of a single-byte encoding from its WHATWG index: each octet's
    character (U+FFFD where the index has none) and the octets that have one."""
    if name not in _TABLES:
        points = index(SINGLE_BYTE_INDEX[name])
        chars = [chr(octet) for octet in range(0x80)]
        mapped = bytearray(range(0x80))
        for octet in range(0x80, 0x100):
            point = _index_point(points, octet - 0x80)
            chars.append(_REPLACEMENT if point is None else chr(point))
            if point is not None:
                mapped.append(octet)
        _TABLES[name] = ("".join(chars), bytes(mapped))
    return _TABLES[name]


def encoding_for_label(label: Optional[str]) -> Tuple[Optional[str], bool]:
    """``(WHATWG encoding name or None, label was ignored)``: WHATWG "get an encoding". The
    label is trimmed of ASCII whitespace, ASCII-lowercased and looked up in the table. An
    empty label is no label."""
    key = (label or "").strip(_ASCII_WS).translate(_ASCII_LOWER)
    name = LABELS.get(key)
    if name in UNKNOWN_ENCODINGS:
        name = None
    return name, bool(key) and name is None


def decode_with(octets: bytes, name: str) -> Tuple[str, bool]:
    """Decode with a known WHATWG encoding: ``(text, replacement character used)``."""
    if name in _MULTI_OCTET:
        return _MULTI_OCTET[name](octets)
    table, mapped = _table(name)
    text = codecs.charmap_decode(octets, "strict", table)[0]
    # Deleting every octet that has a mapping leaves the ones that became U+FFFD.
    return text, bool(octets.translate(None, mapped))


def decode(octets: bytes, label: Optional[str]) -> Tuple[str, bool]:
    """Decode octets as §4.3.2 says for a text leaf, an encoded word or (with no label) a
    header field value. Returns ``(text, charset_fallback)``.

    A leading byte order mark is removed and selects UTF-8, UTF-16BE or UTF-16LE. Otherwise
    a known label decodes with its encoding; an unknown or absent label decodes as UTF-8, or
    as windows-1252 when the octets are not valid UTF-8. The fallback is due when a label was
    ignored, windows-1252 was the fallback, or a replacement character was produced.
    """
    name, ignored = encoding_for_label(label)
    for bom, bom_name in BOMS:
        if octets.startswith(bom):
            text, replaced = decode_with(octets[len(bom):], bom_name)
            return text, ignored or replaced
    if name is not None:
        text, replaced = decode_with(octets, name)
        return text, ignored or replaced
    text, replaced = _decode_utf8(octets)
    if not replaced:
        return text, ignored
    return decode_with(octets, "windows-1252")[0], True


def decode_windows_1252(octets: bytes) -> str:
    """WHATWG windows-1252: the five octets Python's cp1252 leaves undefined are C1 controls."""
    return decode_with(octets, "windows-1252")[0]
