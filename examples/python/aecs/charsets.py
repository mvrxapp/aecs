"""Charset label resolution per the WHATWG Encoding Standard (AECS-1 §4.3.2)."""

from __future__ import annotations

import codecs
from typing import Optional, Tuple

# WHATWG labels whose encoding differs from what Python's codec of the same name does.
_WINDOWS_1252 = {
    "ansi_x3.4-1968", "ascii", "cp1252", "cp819", "csisolatin1", "ibm819", "iso-8859-1",
    "iso-ir-100", "iso8859-1", "iso88591", "iso_8859-1", "iso_8859-1:1987", "l1", "latin1",
    "us-ascii", "windows-1252", "x-cp1252",
}
_ALIASES = {
    # windows-1254
    "iso-8859-9": "cp1254", "iso8859-9": "cp1254", "iso88599": "cp1254", "iso_8859-9": "cp1254",
    "iso_8859-9:1989": "cp1254", "latin5": "cp1254", "l5": "cp1254", "csisolatin5": "cp1254",
    "iso-ir-148": "cp1254", "windows-1254": "cp1254", "x-cp1254": "cp1254",
    # windows-874
    "tis-620": "cp874", "iso-8859-11": "cp874", "iso8859-11": "cp874", "iso885911": "cp874",
    "dos-874": "cp874", "windows-874": "cp874",
    # GBK family
    "gb2312": "gbk", "gb_2312": "gbk", "gb_2312-80": "gbk", "chinese": "gbk", "csgb2312": "gbk",
    "csiso58gb231280": "gbk", "iso-ir-58": "gbk", "x-gbk": "gbk", "gbk": "gbk",
    "gb18030": "gb18030",
    # Big5 with HKSCS
    "big5": "big5hkscs", "big5-hkscs": "big5hkscs", "cn-big5": "big5hkscs", "csbig5": "big5hkscs",
    "x-x-big5": "big5hkscs",
    # Japanese and Korean
    "shift_jis": "cp932", "shift-jis": "cp932", "sjis": "cp932", "ms_kanji": "cp932",
    "ms932": "cp932", "windows-31j": "cp932", "csshiftjis": "cp932", "x-sjis": "cp932",
    "euc-kr": "cp949", "ks_c_5601-1987": "cp949", "ks_c_5601-1989": "cp949", "ksc5601": "cp949",
    "ksc_5601": "cp949", "korean": "cp949", "cseuckr": "cp949", "csksc56011987": "cp949",
    "iso-ir-149": "cp949", "windows-949": "cp949",
    # UTF-16 without a BOM is little-endian
    "utf-16": "utf-16-le", "utf-16le": "utf-16-le", "unicode": "utf-16-le", "ucs-2": "utf-16-le",
    "iso-10646-ucs-2": "utf-16-le", "csunicode": "utf-16-le", "unicodefeff": "utf-16-le",
    "utf-16be": "utf-16-be", "unicodefffe": "utf-16-be",
    "utf8": "utf-8", "utf-8": "utf-8", "unicode-1-1-utf-8": "utf-8", "unicode11utf8": "utf-8",
    "unicode20utf8": "utf-8", "x-unicode20utf8": "utf-8",
}
# Labels the Encoding Standard maps to its "replacement" encoding: the whole input decodes to U+FFFD.
_REPLACEMENT = {"csiso2022kr", "hz-gb-2312", "iso-2022-cn", "iso-2022-cn-ext", "iso-2022-kr",
                "replacement"}
_UNSAFE = {"utf-7", "utf7", "x-utf-7"}  # never decode UTF-7: it can hide markup


def _c1_handler(error: UnicodeDecodeError):
    # WHATWG windows-1252 maps the five octets Python leaves undefined to C1 controls.
    octet = error.object[error.start]
    return chr(octet), error.start + 1


codecs.register_error("aecs-c1", _c1_handler)


def decode_windows_1252(octets: bytes) -> str:
    return octets.decode("cp1252", errors="aecs-c1")


def resolve(label: Optional[str]) -> Optional[str]:
    """Return a Python codec name for a charset label, ``"replacement"``, or ``None`` if unknown."""
    if not label:
        return None
    key = label.strip().strip('"').lower()
    if key in _WINDOWS_1252:
        return "windows-1252"
    if key in _REPLACEMENT:
        return "replacement"
    if key in _UNSAFE:
        return None
    if key in _ALIASES:
        return _ALIASES[key]
    try:
        return codecs.lookup(key).name
    except LookupError:
        return None


def decode(octets: bytes, label: Optional[str]) -> Tuple[str, bool]:
    """Decode a text leaf. Returns ``(text, fallback_used)``.

    No charset, or a label that does not resolve: UTF-8, falling back to windows-1252.
    Undecodable octets become U+FFFD and count as a fallback.
    """
    encoding = resolve(label)
    unknown_label = bool(label) and encoding is None
    if encoding == "replacement":
        return ("�" if octets else ""), True
    if encoding is None:
        try:
            return _strip_bom(octets.decode("utf-8")), unknown_label
        except UnicodeDecodeError:
            return decode_windows_1252(octets), True
    if encoding == "windows-1252":
        return decode_windows_1252(octets), False
    try:
        text = octets.decode(encoding)
    except UnicodeDecodeError:
        return _strip_bom(octets.decode(encoding, errors="replace")), True
    except (LookupError, ValueError, TypeError):
        try:
            return _strip_bom(octets.decode("utf-8")), True
        except UnicodeDecodeError:
            return decode_windows_1252(octets), True
    return _strip_bom(text), False


def _strip_bom(text: str) -> str:
    return text[1:] if text.startswith("﻿") else text
