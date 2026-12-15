"""Charset labels and decoding (AECS-1 §4.2, §4.3.2), as the WHATWG Encoding Standard does it.

A message-supplied label is only ever looked up in the WHATWG label table below, never passed
to Python's own alias lookup, which knows labels such as ``utf_7`` or ``unicode_escape``. The
same reading as specs/conformance/verify.py.
"""

from __future__ import annotations

import codecs
from typing import Dict, Optional, Tuple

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

# The Python codec for each WHATWG encoding. The single-byte codecs agree with the WHATWG
# indexes except for SINGLE_BYTE_OVERRIDES, and except that an octet 0x80 to 0x9F a codec
# leaves undefined is, in WHATWG, the C1 code point of the same value.
CODECS = {
    "UTF-8": "utf-8", "IBM866": "cp866", "ISO-8859-2": "iso8859_2", "ISO-8859-3": "iso8859_3",
    "ISO-8859-4": "iso8859_4", "ISO-8859-5": "iso8859_5", "ISO-8859-6": "iso8859_6",
    "ISO-8859-7": "iso8859_7", "ISO-8859-8": "iso8859_8", "ISO-8859-8-I": "iso8859_8",
    "ISO-8859-10": "iso8859_10", "ISO-8859-13": "iso8859_13", "ISO-8859-14": "iso8859_14",
    "ISO-8859-15": "iso8859_15", "ISO-8859-16": "iso8859_16", "KOI8-R": "koi8_r", "KOI8-U": "koi8_u",
    "macintosh": "mac_roman", "windows-874": "cp874", "windows-1250": "cp1250", "windows-1251": "cp1251",
    "windows-1252": "cp1252", "windows-1253": "cp1253", "windows-1254": "cp1254", "windows-1255": "cp1255",
    "windows-1256": "cp1256", "windows-1257": "cp1257", "windows-1258": "cp1258",
    "x-mac-cyrillic": "mac_cyrillic", "GBK": "gb18030", "gb18030": "gb18030", "Big5": "big5hkscs",
    "EUC-JP": "euc_jp", "ISO-2022-JP": "iso2022_jp", "Shift_JIS": "cp932", "EUC-KR": "cp949",
    "UTF-16BE": "utf-16-be", "UTF-16LE": "utf-16-le",
}
MULTI_OCTET = {"UTF-8", "GBK", "gb18030", "Big5", "EUC-JP", "ISO-2022-JP", "Shift_JIS", "EUC-KR",
               "UTF-16BE", "UTF-16LE"}
SINGLE_BYTE_OVERRIDES = {"KOI8-U": {0xAE: "ў", 0xBE: "Ў"}, "windows-1255": {0xCA: "ֺ"}}
# A byte order mark selects its encoding and is removed (WHATWG "decode", BOM sniffing).
BOMS = ((b"\xef\xbb\xbf", "UTF-8"), (b"\xfe\xff", "UTF-16BE"), (b"\xff\xfe", "UTF-16LE"))
_ASCII_WS = "\t\n\f\r "
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# Single-byte decoding tables, built on first use: (256-character table, octets with a mapping).
_TABLES: Dict[str, Tuple[str, bytes, bool]] = {}


def encoding_for_label(label: Optional[str]) -> Tuple[Optional[str], bool]:
    """``(WHATWG encoding name or None, label was ignored)``: WHATWG "get an encoding". The
    label is trimmed of ASCII whitespace, ASCII-lowercased and looked up in the table. An
    empty label is no label."""
    key = (label or "").strip(_ASCII_WS).translate(_ASCII_LOWER)
    name = LABELS.get(key)
    if name in UNKNOWN_ENCODINGS:
        name = None
    return name, bool(key) and name is None


def _table(name: str) -> Tuple[str, bytes, bool]:
    """The decoding table of a single-byte encoding: each octet's character, the octets that
    have one, and whether any octet has none (it then decodes to U+FFFD)."""
    if name not in _TABLES:
        overrides = SINGLE_BYTE_OVERRIDES.get(name, {})
        chars, mapped = [], bytearray()
        for octet in range(256):
            if octet in overrides:
                chars.append(overrides[octet])
                mapped.append(octet)
                continue
            try:
                chars.append(bytes([octet]).decode(CODECS[name]))
                mapped.append(octet)
            except UnicodeDecodeError:
                if 0x80 <= octet <= 0x9F:
                    chars.append(chr(octet))
                    mapped.append(octet)
                else:
                    chars.append("�")
        _TABLES[name] = ("".join(chars), bytes(mapped), len(mapped) < 256)
    return _TABLES[name]


def decode_with(octets: bytes, name: str) -> Tuple[str, bool]:
    """Decode with a known WHATWG encoding: ``(text, replacement character used)``."""
    if name in MULTI_OCTET:
        try:
            return octets.decode(CODECS[name]), False
        except UnicodeDecodeError:
            return octets.decode(CODECS[name], errors="replace"), True
    table, mapped, has_unmapped = _table(name)
    text = codecs.charmap_decode(octets, "strict", table)[0]
    # Deleting every octet that has a mapping leaves the ones that became U+FFFD.
    return text, has_unmapped and bool(octets.translate(None, mapped))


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
    try:
        return octets.decode("utf-8"), ignored
    except UnicodeDecodeError:
        return decode_with(octets, "windows-1252")[0], True


def decode_windows_1252(octets: bytes) -> str:
    """WHATWG windows-1252: the five octets Python's cp1252 leaves undefined are C1 controls."""
    return decode_with(octets, "windows-1252")[0]
