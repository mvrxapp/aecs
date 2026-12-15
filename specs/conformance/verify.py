#!/usr/bin/env python3
"""
Checker for the AECS-1 conformance fixtures in specs/conformance/.

This is not an implementation of AECS-1. It is an independent, minimal reading of
AECS-1 §4.1.1 (synthetic Message-IDs), §4.2 (header parsing), §4.3 (rawFull), §4.3.2 (body
selection for a single text leaf or a multipart/mixed of leaves, charset labels and
decoding), §4.3.3 (hidden HTML), §5 (threading) and §6 (timestamps), used only to confirm
that the fixtures' "expected" values agree with the specification. It also checks the
content fixtures (specs/conformance/content/*.json) against the line rules in AECS-1 §4.3.1
and the invisible-character rule in §4.3.4: every line a fixture requires to be kept must be
one the spec forbids removing, and every line it requires to be removed must be one the spec
allows removing. For whole messages it computes only the warnings it can determine from the
header section and the body it reads; a fixture may expect only warnings this checker also
finds. Run it whenever a fixture is added or changed:

    python3 specs/conformance/verify.py

Every rule here is written out (label table, character references, HTML tree construction)
rather than taken from a library's lookup, so that it can be ported exactly. The exceptions
are named where they occur: Python's codecs for multi-octet charsets on valid input, and the
WHATWG named character reference table, html.entities.html5.

Standard library only.
"""

import base64
import binascii
import datetime
import glob
import hashlib
import html.entities
import json
import os
import re
import sys
import unicodedata
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))

# --- Character classes ------------------------------------------------------------------

# Unicode White_Space property (AECS-1 §5). Python's str.isspace() and re's \s differ from
# it (they include U+001C to U+001F), so the set is spelled out.
WHITE_SPACE = (
    "\u0009\u000a\u000b\u000c\u000d \u0085  "
    "           "
    "    　"
)
WS_CLASS = "".join(re.escape(ch) for ch in WHITE_SPACE)


ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def strip_ws(value: str) -> str:
    return value.strip(WHITE_SPACE)


def has_ws_or_control(value: str) -> bool:
    return any(ch in WHITE_SPACE or unicodedata.category(ch) == "Cc" for ch in value)


# --- AECS-1 §5.1 validity and §5.3 threading ----------------------------------------------

def strip_id(raw: str) -> str:
    """Surrounding whitespace, then exactly one enclosing pair of angle brackets."""
    value = strip_ws(raw)
    if len(value) >= 2 and value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    return value


def valid_message_id(raw) -> Optional[str]:
    if not raw:
        return None
    value = strip_id(raw)
    if not value or has_ws_or_control(value) or value.count("@") != 1:
        return None
    left, right = value.split("@", 1)
    if not left or not right:
        return None
    return value


def fallback_hash(from_email, subject, date) -> str:
    """AECS-1 §5.5. Python's str.lower() is the full default mapping, final sigma included."""
    from_part = unicodedata.normalize("NFC", (from_email or "").lower())
    subject_part = unicodedata.normalize("NFC", strip_ws(subject or "").lower())
    date_part = unicodedata.normalize("NFC", metadata_date(date) or "")
    basis = f"{from_part}:{subject_part}:{date_part}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def thread_id_and_source(msg: dict):
    """AECS-1 §5.3. Returns (threadId, threadIdSource)."""
    for ref in msg["references"]:
        value = valid_message_id(ref)
        if value:
            return value, "references"
    value = valid_message_id(msg["inReplyTo"])
    if value:
        return value, "in-reply-to"
    value = valid_message_id(msg["messageId"])
    if value:
        return value, "message-id"
    return fallback_hash(msg["from"], msg["subject"], msg["date"]), "fallback"


def thread_id(msg: dict) -> str:
    return thread_id_and_source(msg)[0]


# --- AECS-1 §5.2 Message-ID extraction ----------------------------------------------

def remove_comments(value: str) -> str:
    """Remove RFC 5322 comments. An unclosed comment runs to the end of the value."""
    out, depth, escaped = [], 0, False
    for ch in value:
        if escaped:
            escaped = False
            if depth == 0:
                out.append(ch)
            continue
        if ch == "\\":
            escaped = True
            if depth == 0:
                out.append(ch)
            continue
        if ch == "(":
            depth += 1
            continue
        if ch == ")" and depth > 0:
            depth -= 1
            continue
        if depth == 0:
            out.append(ch)
    return "".join(out)


def unfold(value: str) -> str:
    """Remove each CRLF or bare LF that comes before a space or tab (§4.2, §5.2)."""
    return re.sub(r"\r?\n(?=[ \t])", "", value)


BRACKETED = re.compile(f"<([^<>{WS_CLASS}]+)>")
SEPARATORS = re.compile(f"[{WS_CLASS},]+")


def extract_ids(value) -> list:
    if not value:
        return []
    text = remove_comments(unfold(value))
    found = BRACKETED.findall(text)
    if found:
        return found
    return [piece for piece in SEPARATORS.split(text) if piece and "<" not in piece and ">" not in piece]


# --- AECS-1 §6.1 Date parsing ---------------------------------------------------------

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
ZONES = {"ut": 0, "gmt": 0, "z": 0, "est": -300, "edt": -240, "cst": -360, "cdt": -300,
         "mst": -420, "mdt": -360, "pst": -480, "pdt": -420}
# [0-9] and [A-Za-z], never \d or \w: digits and zone letters are ASCII (§6.1).
# Matched with fullmatch, never with "$", which also matches before a final LF.
RFC5322 = re.compile(
    r"(?:[A-Za-z]+ ?, ?)?([0-9]{1,2}) ([A-Za-z]{3}) ([0-9]{2,4}) "
    r"([0-9]{2}) ?: ?([0-9]{2})(?: ?: ?([0-9]{2}))? ?([+-][0-9]{4}|[A-Za-z]+)"
)
ISO = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})"
)
EPOCH_ORDINAL = datetime.date(1970, 1, 1).toordinal()
MIN_INSTANT = -62135596800   # 0001-01-01T00:00:00Z
MAX_INSTANT = 253402300799   # 9999-12-31T23:59:59Z


def numeric_zone(sign: str, hours: str, minutes: str) -> Optional[int]:
    h, m = int(hours), int(minutes)
    if h > 23 or m > 59:
        return None
    return (-1 if sign == "-" else 1) * (h * 60 + m)


def to_epoch(y, mon, d, h, mi, s, offset) -> Optional[int]:
    """Epoch seconds of a local time and zone offset in minutes, or None when out of range."""
    if s == 60:
        s = 59
    if h > 23 or mi > 59 or s > 59:
        return None
    try:
        days = datetime.date(y, mon, d).toordinal() - EPOCH_ORDINAL
    except ValueError:
        return None
    epoch = days * 86400 + h * 3600 + mi * 60 + s - offset * 60
    if epoch < MIN_INSTANT or epoch > MAX_INSTANT:
        return None
    return epoch


def parse_date(value) -> Optional[int]:
    """Epoch seconds, or None when the value is unparseable. A fraction is dropped (floor)."""
    if not value:
        return None
    text = re.sub(r"[ \t]+", " ", remove_comments(unfold(value))).strip(" \t")
    match = ISO.fullmatch(text)
    if match:
        y, mon, d, h, mi, s, zone = match.groups()
        offset = 0 if zone == "Z" else numeric_zone(zone[0], zone[1:3], zone[4:6])
        if offset is None:
            return None
        return to_epoch(int(y), int(mon), int(d), int(h), int(mi), int(s), offset)
    match = RFC5322.fullmatch(text)
    if not match:
        return None
    day, mon, year, hour, minute, second, zone = match.groups()
    month = MONTHS.get(mon.lower())
    if month is None:
        return None
    y = int(year)
    if len(year) == 2:
        y += 2000 if y < 50 else 1900
    elif len(year) == 3:
        y += 1900
    if zone[0] in "+-":
        offset = numeric_zone(zone[0], zone[1:3], zone[3:5])
        if offset is None:
            return None
    else:
        offset = ZONES.get(zone.lower(), 0)
    sec = int(second) if second is not None else 0
    return to_epoch(y, month, int(day), int(hour), int(minute), sec, offset)


def metadata_date(date):
    epoch = parse_date(date)
    if epoch is None:
        return None
    when = datetime.datetime(1, 1, 1) + datetime.timedelta(seconds=epoch - MIN_INSTANT)
    # Zero-padded by hand: strftime("%Y") gives "1", not "0001", on some platforms.
    return (f"{when.year:04d}-{when.month:02d}-{when.day:02d}"
            f"T{when.hour:02d}:{when.minute:02d}:{when.second:02d}Z")


def metadata_timestamp(date):
    return parse_date(date)


# --- AECS-1 §4.2 header parsing (whole-message fixtures) -------------------------------

SINGLE_INSTANCE = {"from", "sender", "reply-to", "to", "cc", "bcc", "subject", "date", "message-id",
                   "in-reply-to", "references", "mime-version", "content-type",
                   "content-transfer-encoding", "content-disposition"}
# --- AECS-1 §4.3.2 charset labels and decoding ---------------------------------------------

# The WHATWG Encoding Standard label table: encoding name, then its labels. A message-supplied
# label is only ever looked up here, never passed to a library's own alias lookup (which knows
# labels such as utf_7 or unicode_escape). The labels of "replacement" and "x-user-defined"
# are listed so that the table is complete, but both count as unknown (AECS-1 §4.3.2).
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
UNKNOWN_ENCODINGS = {"replacement", "x-user-defined"}

# The Python codec used for each WHATWG encoding. The single-byte codecs agree with the WHATWG
# indexes except where SINGLE_BYTE_OVERRIDES says, and except that an octet 0x80 to 0x9F the
# codec leaves undefined is, in WHATWG, the C1 code point of the same value. The multi-octet
# codecs are used only on valid input: the fixtures hold no invalid multi-octet sequence.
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
SINGLE_BYTE_OVERRIDES = {"KOI8-U": {0xAE: "\u045e", 0xBE: "\u040e"}, "windows-1255": {0xCA: "\u05ba"}}
# A byte order mark selects its encoding and is removed (WHATWG "decode", BOM sniffing).
BOMS = ((b"\xef\xbb\xbf", "UTF-8"), (b"\xfe\xff", "UTF-16BE"), (b"\xff\xfe", "UTF-16LE"))
ASCII_WS = "\t\n\f\r "


def encoding_for_label(label: Optional[str]):
    """(WHATWG encoding name or None, label was ignored). WHATWG "get an encoding": trim ASCII
    whitespace, ASCII-lowercase, look the label up in the table. An empty label is no label."""
    key = (label or "").strip(ASCII_WS).translate(ASCII_LOWER)
    name = LABELS.get(key)
    if name in UNKNOWN_ENCODINGS:
        name = None
    return name, bool(key) and name is None


def decode_with(octets: bytes, name: str):
    """Decode with a known WHATWG encoding. Returns (text, replacement character used)."""
    if name in MULTI_OCTET:
        try:
            return octets.decode(CODECS[name]), False
        except UnicodeDecodeError:
            return octets.decode(CODECS[name], errors="replace"), True
    overrides = SINGLE_BYTE_OVERRIDES.get(name, {})
    out, replaced = [], False
    for b in octets:
        if b in overrides:
            out.append(overrides[b])
            continue
        try:
            out.append(bytes([b]).decode(CODECS[name]))
        except UnicodeDecodeError:
            if 0x80 <= b <= 0x9F:
                out.append(chr(b))
            else:
                out.append("\ufffd")
                replaced = True
    return "".join(out), replaced


def decode_text(octets: bytes, label: Optional[str]):
    """AECS-1 §4.3.2 decoding, used for a text leaf, each encoded word and (with no label) each
    header field value. Returns (text, charset-fallback). A leading byte order mark is removed
    and selects UTF-8, UTF-16BE or UTF-16LE. Otherwise a known label decodes with its encoding;
    an unknown or absent label decodes as UTF-8, or as windows-1252 when the octets are not valid
    UTF-8. The warning is due when a label was ignored, windows-1252 was the fallback, or a
    replacement character was produced."""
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


def split_message(octets: bytes):
    """Header fields [name, unfolded value octets], the body, and whether a header line was
    skipped. A line ends at CRLF, at a bare LF or at the end of the octets, and a CR that ends
    the octets belongs to that last line ending; any other bare CR is part of the value. A line that
    starts with a space or tab continues the last field; before the first field it is read
    like any other line. A line that is neither a continuation nor contains ":" is skipped
    and the header continues (§4.2)."""
    fields, pos, skipped = [], 0, False
    while pos < len(octets):
        end = octets.find(b"\n", pos)
        line = octets[pos:end] if end >= 0 else octets[pos:]
        if line.endswith(b"\r"):
            line = line[:-1]
        pos = end + 1 if end >= 0 else len(octets)
        if line == b"":
            return fields, octets[pos:], skipped
        if line[:1] in (b" ", b"\t") and fields:
            fields[-1][1] += line
        elif b":" in line:
            name, value = line.split(b":", 1)
            fields.append([name.strip(b" \t").decode("latin-1").lower(), value])
        else:
            skipped = True
    return fields, b"", skipped


# charset and payload exclude "?", White_Space and U+001C to U+001F (§4.2). This is the set
# Python's \s matches, spelled out so that ports do not depend on their own \s.
EW_CHAR = f"[^?{WS_CLASS}\x1c-\x1f]"
ENCODED_WORD = re.compile(f"=\\?({EW_CHAR}+)\\?([BbQq])\\?({EW_CHAR}*)\\?=")
# A B payload: complete groups of four, padding only at the end of the last group (§4.2).
BASE64_PAYLOAD = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
HEX_PAIR = re.compile(r"[0-9A-Fa-f]{2}")


def decode_encoded_word(match):
    """RFC 2047 encoded word. Returns (text, fallback_used), or None to leave it literal."""
    charset, encoding, payload = match.groups()
    charset = charset.split("*", 1)[0]
    try:
        if encoding in "Bb":
            if not BASE64_PAYLOAD.fullmatch(payload):
                return None
            octets = base64.b64decode(payload, validate=True)
        else:
            buffer = bytearray()
            i = 0
            while i < len(payload):
                ch = payload[i]
                if ch == "=":
                    pair = payload[i + 1:i + 3]
                    if not HEX_PAIR.fullmatch(pair):
                        return None
                    buffer.append(int(pair, 16))
                    i += 3
                    continue
                buffer += b" " if ch == "_" else ch.encode("ascii")
                i += 1
            octets = bytes(buffer)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return None
    return decode_text(octets, charset)


def decode_unstructured(value: str):
    """Decode encoded words in an unstructured field such as Subject. Returns (text, fallback).
    Whitespace between two adjacent encoded words is dropped; an invalid word stays literal."""
    out, pos, fallback, last_was_word = [], 0, False, False
    for match in ENCODED_WORD.finditer(value):
        between = value[pos:match.start()]
        decoded = decode_encoded_word(match)
        if decoded is None:
            out.append(between + match.group(0))
            last_was_word = False
        else:
            if not (last_was_word and strip_ws(between) == ""):
                out.append(between)
            out.append(decoded[0])
            fallback = fallback or decoded[1]
            last_was_word = True
        pos = match.end()
    out.append(value[pos:])
    return "".join(out), fallback


def address_entries(value: str) -> list:
    """Split an address field into entries (§4.2). Each entry is a list of (character,
    context) pairs, context being "top", "quoted", "comment" or "angle". Commas and the
    semicolon that ends a group end an entry; a group's colon discards the group name. None
    of them counts inside a quoted string, a comment or angle brackets, and inside angle
    brackets only ">" is recognised."""
    entries, current = [], []
    context, depth, escaped = "top", 0, False
    for ch in value:
        if context == "quoted":
            current.append((ch, context))
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                context = "top"
        elif context == "comment":
            current.append((ch, context))
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    context = "top"
        elif context == "angle":
            if ch == ">":
                context = "top"
                current.append((ch, "top"))
            else:
                current.append((ch, context))
        elif ch in ",;":
            entries.append(current)
            current = []
        elif ch == ":":
            current = []
        else:
            if ch == '"':
                context = "quoted"
            elif ch == "(":
                context, depth = "comment", 1
            elif ch == "<":
                context = "angle"
            current.append((ch, context))
    entries.append(current)
    return entries


def entry_address(entry: list):
    """(addr-spec, display name or None, charset fallback used) of one entry (§4.2)."""
    for i, (ch, context) in enumerate(entry):
        if ch == "<" and context == "angle":
            inner = []
            for later, later_context in entry[i + 1:]:
                if later_context != "angle":
                    break
                inner.append(later)
            closed = i + 1 + len(inner) < len(entry)
            if not closed:
                break
            phrase = "".join(c for c, k in entry[:i] if k != "comment")
            name, fallback = decode_unstructured(strip_ws(phrase.replace('"', "")))
            return strip_ws("".join(inner)), strip_ws(name) or None, fallback
    return strip_ws("".join(c for c, k in entry if k != "comment")), None, False


def is_mailbox(addr: str) -> bool:
    if has_ws_or_control(addr) or "@" not in addr:
        return False
    return any(0 < i < len(addr) - 1 for i, ch in enumerate(addr) if ch == "@")


def metadata_from(value: Optional[str]):
    """(metadata.from, charset fallback used): the first entry of the first From field that
    is a mailbox (§4.2). Structure is read before any decoding, so text inside quoted
    strings and encoded words never supplies a delimiter."""
    if value is None:
        return None, False
    for entry in address_entries(value):
        addr, name, fallback = entry_address(entry)
        if is_mailbox(addr):
            return {"name": name, "email": addr}, fallback
    return None, False


def content_type(value: Optional[str]):
    if not value:
        return None, {}
    parts = remove_comments(value).split(";")
    params = {}
    for part in parts[1:]:
        if "=" in part:
            key, val = part.split("=", 1)
            params[strip_ws(key).lower()] = strip_ws(val).strip('"')
    return strip_ws(parts[0]).lower(), params


# --- AECS-1 §4.3.3 hidden HTML ----------------------------------------------------------
#
# Which element each piece of text belongs to is decided as the WHATWG HTML parsing algorithm
# decides it, with scripting disabled. This checker implements the parts of that algorithm
# that decide hiding: the tokenizer (tags, attributes, comments, character references, raw
# text), the stack of open elements with the scope rules for end tags, the start tags that
# close open elements, the head (with noscript in it), html and body elements, the form element
# pointer, foster parenting around tables, the list of active formatting elements (reopened
# with their attributes) and the adoption agency algorithm. It does not model quirks mode
# (<table> never closes an open <p>), templates' separate contents, <select>, foreign content
# (apart from self-closing tags) or frameset. A conforming HTML parser gives the same result
# on every fixture; an implementation can use one instead of porting this subset.

HIDING_DECLARATIONS = {("display", "none"), ("visibility", "hidden")}
# Content that is never text: no warning when it is left out.
EXCLUDED_ELEMENTS = {"head", "title", "style", "script", "template"}
# Elements whose content a browser never renders: their text is hidden content.
UNRENDERED_CONTENT = {"datalist", "noembed", "noframes", "rp", "iframe", "object", "canvas", "video", "audio"}
VOID_ELEMENTS = {"area", "base", "basefont", "bgsound", "br", "col", "embed", "frame", "hr", "img",
                 "input", "keygen", "link", "meta", "param", "source", "track", "wbr"}
RAWTEXT_ELEMENTS = {"style", "xmp", "iframe", "noembed", "noframes"}   # no references decoded
RCDATA_ELEMENTS = {"textarea", "title"}                                  # references decoded
HEAD_ELEMENTS = {"base", "basefont", "bgsound", "link", "meta", "title", "noframes", "style",
                 "script", "template"}
SPECIAL = {
    "address", "applet", "area", "article", "aside", "base", "basefont", "bgsound", "blockquote",
    "body", "br", "button", "caption", "center", "col", "colgroup", "dd", "details", "dir", "div",
    "dl", "dt", "embed", "fieldset", "figcaption", "figure", "footer", "form", "frame", "frameset",
    "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hgroup", "hr", "html", "iframe", "img",
    "input", "keygen", "li", "link", "listing", "main", "marquee", "menu", "meta", "nav", "noembed",
    "noframes", "noscript", "object", "ol", "p", "param", "plaintext", "pre", "script", "search",
    "section", "select", "source", "style", "summary", "table", "tbody", "td", "template",
    "textarea", "tfoot", "th", "thead", "title", "tr", "track", "ul", "wbr", "xmp",
}
SCOPE = {"applet", "caption", "html", "table", "td", "th", "marquee", "object", "template"}
BUTTON_SCOPE = SCOPE | {"button"}
LIST_ITEM_SCOPE = SCOPE | {"ol", "ul"}
TABLE_SCOPE = {"html", "table", "template"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
CLOSES_P = {"address", "article", "aside", "blockquote", "center", "details", "dialog", "dir",
            "div", "dl", "fieldset", "figcaption", "figure", "footer", "header", "hgroup", "main",
            "menu", "nav", "ol", "p", "search", "section", "summary", "ul", "pre", "listing", "form",
            "plaintext", "hr", "xmp", "li", "dd", "dt"} | HEADINGS
BLOCK_END_TAGS = {"address", "article", "aside", "blockquote", "button", "center", "details",
                  "dialog", "dir", "div", "dl", "fieldset", "figcaption", "figure", "footer",
                  "header", "hgroup", "listing", "main", "menu", "nav", "ol", "pre", "search",
                  "section", "summary", "ul", "form", "applet", "marquee", "object", "dd", "dt"}
FORMATTING = {"a", "b", "big", "code", "em", "font", "i", "nobr", "s", "small", "strike", "strong",
              "tt", "u"}
# Start tags that do not reconstruct the active formatting elements first.
NO_RECONSTRUCT = (CLOSES_P - {"xmp"}) | HEAD_ELEMENTS | {
    "html", "body", "head", "frameset", "frame", "table", "caption", "col", "colgroup", "tbody",
    "td", "tfoot", "th", "thead", "tr", "iframe", "noembed", "textarea", "param", "source",
    "track", "rb", "rp", "rt", "rtc", "hr"}
# Elements that add a marker to the list of active formatting elements.
MARKER_ELEMENTS = {"td", "th", "caption", "applet", "marquee", "object", "template"}
TABLE_CONTEXT = {"table", "tbody", "thead", "tfoot", "tr"}
TABLE_SECTIONS = {"tbody", "thead", "tfoot"}
TABLE_CHILDREN = {"caption", "colgroup", "col", "tbody", "thead", "tfoot", "tr", "td", "th"}
# Start tags that "in table" keeps in the table instead of foster parenting them.
TABLE_KEEPS = TABLE_CHILDREN | {"table", "style", "script", "template", "input", "form"}
HTML_WS = "\t\n\f "
ALPHA = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
ALNUM = ALPHA | set("0123456789")
HEX_DIGITS = set("0123456789ABCDEFabcdef")

# The WHATWG named character reference table, legacy names without ";" included.
NAMED_REFERENCES = html.entities.html5
LONGEST_NAME = max(len(name) for name in NAMED_REFERENCES)


def numeric_reference(code: int) -> str:
    """WHATWG numeric character reference end state."""
    if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return "�"
    if 0x80 <= code <= 0x9F:
        try:
            return bytes([code]).decode("cp1252")
        except UnicodeDecodeError:
            return chr(code)
    return chr(code)


def decode_references(text: str, in_attribute: bool) -> str:
    """Decode character references as the WHATWG tokenizer does. Numeric references need no
    ";". A named reference is the longest name in the table; in an attribute value, a name
    without ";" followed by "=" or an ASCII alphanumeric is left as written."""
    out, i, n = [], 0, len(text)
    while True:
        amp = text.find("&", i)
        if amp < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:amp])
        i = amp + 1
        if text[i:i + 1] == "#":
            j = i + 1
            hexadecimal = text[j:j + 1] in ("x", "X")
            j += hexadecimal
            digits = HEX_DIGITS if hexadecimal else set("0123456789")
            k = j
            while k < n and text[k] in digits:
                k += 1
            if k == j:
                out.append("&")
                continue
            code = int(text[j:k], 16 if hexadecimal else 10)
            if text[k:k + 1] == ";":
                k += 1
            out.append(numeric_reference(code))
            i = k
            continue
        k = i
        while k < n and k - i < LONGEST_NAME and text[k] in ALNUM:
            k += 1
        if text[k:k + 1] == ";":
            k += 1
        name = next((text[i:end] for end in range(k, i, -1) if text[i:end] in NAMED_REFERENCES), None)
        if name is None:
            out.append("&")
            continue
        after = text[i + len(name):i + len(name) + 1]
        if in_attribute and not name.endswith(";") and (after == "=" or (after and after in ALNUM)):
            out.append("&")
            continue
        out.append(NAMED_REFERENCES[name])
        i += len(name)


def remove_css_comments(value: str) -> str:
    """Remove each /* ... */; a comment with no */ runs to the end of the value."""
    out, pos = [], 0
    while True:
        start = value.find("/*", pos)
        if start < 0:
            out.append(value[pos:])
            return "".join(out)
        out.append(value[pos:start])
        end = value.find("*/", start + 2)
        if end < 0:
            return "".join(out)
        pos = end + 2


def decode_css_escapes(value: str) -> str:
    """CSS escapes: "\\" and one to six hex digits is that code point (U+FFFD for 0, a surrogate
    or above U+10FFFF), and one whitespace character after the digits is consumed (CR LF
    counts as one); "\\" and any other character is that character. A "\\" before a line break
    (LF, CR or FF) or at the end is kept as written."""
    out, i, n = [], 0, len(value)
    while i < n:
        ch = value[i]
        if ch != "\\" or i + 1 >= n or value[i + 1] in "\n\r\f":
            out.append(ch)
            i += 1
            continue
        j = i + 1
        while j < n and j - i - 1 < 6 and value[j] in HEX_DIGITS:
            j += 1
        if j == i + 1:
            out.append(value[j])
            i = j + 1
            continue
        code = int(value[i + 1:j], 16)
        out.append("�" if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF else chr(code))
        if value[j:j + 2] == "\r\n":
            j += 2
        elif value[j:j + 1] in (" ", "\t", "\n", "\r", "\f"):
            j += 1
        i = j
    return "".join(out)


IMPORTANT = re.compile(f"![{ASCII_WS}]*important\\Z", re.IGNORECASE | re.ASCII)


def style_hides(style: str) -> bool:
    """True when an inline style (references already decoded) has a declaration display:none
    or visibility:hidden under the §4.3.3 matching rule: comments removed, split on ";" and at
    the first ":", CSS escapes decoded in the name and the value, both trimmed of ASCII
    whitespace, a trailing "!important" ("!", optional ASCII whitespace, "important" in any
    ASCII case) removed and the value trimmed again, then compared ASCII case-insensitively."""
    for declaration in remove_css_comments(style).split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name = decode_css_escapes(name).strip(ASCII_WS).translate(ASCII_LOWER)
        value = decode_css_escapes(value).strip(ASCII_WS)
        value = IMPORTANT.sub("", value).strip(ASCII_WS).translate(ASCII_LOWER)
        if (name, value) in HIDING_DECLARATIONS:
            return True
    return False


class Node:
    def __init__(self, tag: str, attrs: dict, parent, before=None):
        self.tag, self.attrs, self.parent = tag, attrs, None
        self.children = []   # element nodes and text records ([parent node, text]), in tree order
        if parent is not None:
            self.move_to(parent, before)

    def move_to(self, parent, before=None):
        """Append to parent, or insert before the child before."""
        if self.parent is not None:
            self.parent.children.remove(self)
        self.parent = parent
        add_child(parent, self, before)


def add_child(parent: "Node", child, before=None):
    if before is None:
        parent.children.append(child)
    else:
        parent.children.insert(parent.children.index(before), child)


def read_tag(s: str, i: int):
    """Read the tag at s[i] ("<" then a letter, or "</" then a letter). Returns (end, name,
    attributes, self-closing), or None when the input ends inside the tag (the tag is dropped).
    Names are ASCII-lowercased; the first of two attributes with one name wins."""
    n = len(s)
    j = i + (2 if s[i + 1] == "/" else 1)
    k = j
    while k < n and s[k] not in HTML_WS + "/>":
        k += 1
    if k >= n:
        return None
    name = s[j:k].translate(ASCII_LOWER)
    attrs, self_closing = {}, False
    while True:
        while k < n and s[k] in HTML_WS + "/":
            if s[k] == "/" and s[k + 1:k + 2] == ">":
                self_closing = True
            k += 1
        if k >= n:
            return None
        if s[k] == ">":
            return k + 1, name, attrs, self_closing
        start = k
        k += 1   # an attribute name may start with "="
        while k < n and s[k] not in HTML_WS + "/>=":
            k += 1
        attr = s[start:k].translate(ASCII_LOWER)
        while k < n and s[k] in HTML_WS:
            k += 1
        value = ""
        if k < n and s[k] == "=":
            k += 1
            while k < n and s[k] in HTML_WS:
                k += 1
            if k >= n:
                return None
            if s[k] in "\"'":
                close = s.find(s[k], k + 1)
                if close < 0:
                    return None
                value, k = s[k + 1:close], close + 1
            elif s[k] != ">":
                start = k
                while k < n and s[k] not in HTML_WS + ">":
                    k += 1
                value = s[start:k]
            value = decode_references(value, True)
        if attr not in attrs:
            attrs[attr] = value
        if k >= n:
            return None


def end_tag_at(s: str, i: int, name: str) -> bool:
    """True when s[i:] is "</" + name (ASCII case-insensitive) followed by whitespace, "/" or ">"."""
    return (s.startswith("</", i) and s[i + 2:i + 2 + len(name)].translate(ASCII_LOWER) == name
            and s[i + 2 + len(name):i + 3 + len(name)] in tuple(HTML_WS + "/>"))


def script_end(s: str, i: int) -> int:
    """Where script data starting at s[i] ends: the WHATWG script data states, including the
    "<!--" escape and the "<script>" double escape."""
    state, dashes, n = "data", 0, len(s)
    while i < n:
        ch = s[i]
        if state == "data":
            if end_tag_at(s, i, "script"):
                return i
            if s.startswith("<!--", i):
                state, dashes, i = "escaped", 2, i + 4
                continue
        elif ch == "-":
            dashes += 1
            i += 1
            continue
        elif ch == ">" and dashes >= 2:
            state = "data"
        elif ch == "<":
            if state == "escaped" and end_tag_at(s, i, "script"):
                return i
            opener = "<" if state == "escaped" else "</"
            if s.startswith(opener, i):
                j = i + len(opener)
                k = j
                while k < n and s[k] in ALPHA:
                    k += 1
                if k < n and k > j and s[j:k].translate(ASCII_LOWER) == "script" and s[k] in HTML_WS + "/>":
                    state = "double" if state == "escaped" else "escaped"
                    dashes, i = 0, k
                    continue
        dashes = 0
        i += 1
    return n


class TreeBuilder:
    """The stack of open elements and where each piece of text is inserted."""

    def __init__(self):
        self.root = Node("#document", {}, None)
        self.html = Node("html", {}, self.root)
        self.stack = [self.html]
        self.head = None
        self.body = None
        self.form = None  # the form element pointer
        self.formatting = []  # the list of active formatting elements: Node, or ("marker", Node)

    def current(self) -> Node:
        return self.stack[-1]

    def in_scope(self, tags, boundary) -> bool:
        for node in reversed(self.stack):
            if node.tag in tags:
                return True
            if node.tag in boundary:
                return False
        return False

    def pop_until(self, tags, clear: bool = False):
        """Pop until an element in tags has been popped. With clear, each cell or caption popped
        clears the active formatting elements up to the last marker."""
        while len(self.stack) > 1:
            node = self.stack.pop()
            if clear and node.tag in ("td", "th", "caption"):
                self.clear_to_marker()
            if node.tag in tags:
                return

    def pop_to(self, tags, clear: bool = False):
        """Pop until the current node is one of tags."""
        while len(self.stack) > 1 and self.current().tag not in tags:
            node = self.stack.pop()
            if clear and node.tag in ("td", "th", "caption"):
                self.clear_to_marker()

    def clear_to_marker(self):
        while self.formatting:
            if isinstance(self.formatting.pop(), tuple):
                return

    def active_formatting(self) -> list:
        return self.formatting

    def after_last_marker(self) -> list:
        entries = self.active_formatting()
        for index in range(len(entries) - 1, -1, -1):
            if isinstance(entries[index], tuple):
                return entries[index + 1:]
        return entries

    def push_formatting(self, node: Node):
        """Push onto the list, keeping at most three equal entries after the last marker."""
        same = [entry for entry in self.after_last_marker()
                if entry.tag == node.tag and entry.attrs == node.attrs]
        if len(same) >= 3:
            self.formatting.remove(same[0])
        self.formatting.append(node)

    def reconstruct(self):
        """Reconstruct the active formatting elements: reopen, with the same attributes, each
        formatting element after the last marker that is no longer open."""
        entries = self.active_formatting()
        if not entries or isinstance(entries[-1], tuple) or entries[-1] in self.stack:
            return
        index = len(entries) - 1
        while index > 0 and not isinstance(entries[index - 1], tuple) and entries[index - 1] not in self.stack:
            index -= 1
        foster = self.current().tag in TABLE_CONTEXT and self.in_table_mode()
        for position in range(index, len(entries)):
            old = entries[position]
            clone = self.insert(old.tag, dict(old.attrs), True, foster)
            foster = False
            entries[position] = clone

    def adoption_agency(self, tag: str) -> bool:
        """The WHATWG adoption agency algorithm. False means: act as for any other end tag."""
        current = self.current()
        if current.tag == tag and current not in self.formatting:
            self.stack.pop()
            return True
        for _ in range(8):
            element = next((entry for entry in reversed(self.after_last_marker()) if entry.tag == tag), None)
            if element is None:
                return False
            if element not in self.stack:
                self.formatting.remove(element)
                return True
            if not self.in_scope_node(element, SCOPE):
                return True
            position = self.stack.index(element)
            furthest = next((node for node in self.stack[position + 1:] if node.tag in SPECIAL), None)
            if furthest is None:
                del self.stack[position:]
                self.formatting.remove(element)
                return True
            common = self.stack[position - 1]
            bookmark = self.formatting.index(element)
            node = last = furthest
            node_index = self.stack.index(furthest)
            inner = 0
            while True:
                inner += 1
                node_index -= 1
                node = self.stack[node_index]
                if node is element:
                    break
                if inner > 3 and node in self.formatting:
                    if self.formatting.index(node) < bookmark:
                        bookmark -= 1
                    self.formatting.remove(node)
                if node not in self.formatting:
                    del self.stack[node_index]
                    continue
                clone = Node(node.tag, dict(node.attrs), None)
                self.formatting[self.formatting.index(node)] = clone
                self.stack[node_index] = clone
                node = clone
                if last is furthest:
                    bookmark = self.formatting.index(clone) + 1
                last.move_to(node)
                last = node
            if common.tag in TABLE_CONTEXT:
                last.move_to(*self.foster_place())
            else:
                last.move_to(common)
            clone = Node(element.tag, dict(element.attrs), None)
            for child in list(furthest.children):
                if isinstance(child, list):
                    furthest.children.remove(child)
                    child[0] = clone
                    clone.children.append(child)
                else:
                    child.move_to(clone)
            clone.move_to(furthest)
            if self.formatting.index(element) < bookmark:
                bookmark -= 1
            self.formatting.remove(element)
            self.formatting.insert(bookmark, clone)
            self.stack.remove(element)
            self.stack.insert(self.stack.index(furthest) + 1, clone)
        return True

    def in_scope_node(self, target: Node, boundary) -> bool:
        for node in reversed(self.stack):
            if node is target:
                return True
            if node.tag in boundary:
                return False
        return False

    def any_other_end(self, tag: str):
        for node in reversed(self.stack):
            if node.tag == tag:
                while self.stack.pop() is not node:
                    pass
                return
            if node.tag in SPECIAL:
                return

    def in_table_mode(self) -> bool:
        """True when the insertion mode is "in table" (or in a table body or row): the nearest
        open table-related element is a table, a table section or a row."""
        for node in reversed(self.stack):
            if node.tag in TABLE_CONTEXT:
                return True
            if node.tag in ("td", "th", "caption", "template", "body", "html"):
                return False
        return False

    def foster_place(self):
        """(parent, child to insert before): immediately before the last open table."""
        for node in reversed(self.stack):
            if node.tag == "table":
                return node.parent, node
        return self.current(), None

    def head_noscript(self) -> bool:
        """A noscript element open in the head (scripting is disabled)."""
        return self.body is None and self.current().tag == "noscript"

    def start_body(self):
        if self.body is None:
            if self.head is not None and self.head in self.stack:
                self.pop_until({"head"})
            self.body = Node("body", {}, self.html)
            self.stack.append(self.body)

    def insert(self, tag: str, attrs: dict, push: bool, foster: bool = False) -> Node:
        parent, before = self.foster_place() if foster else (self.current(), None)
        node = Node(tag, attrs, parent, before)
        if push:
            self.stack.append(node)
        return node

    def text(self, data: str, node: Optional[Node] = None):
        if not data:
            return
        before = None
        if node is None:
            whitespace = data.strip(HTML_WS) == ""
            if self.head_noscript() or (self.current().tag == "colgroup" and self.in_table_mode()):
                if whitespace and self.body is None:
                    return
                if not whitespace:
                    self.stack.pop()
            if self.body is None and self.current().tag in ("html", "head"):
                if whitespace:
                    return
                self.start_body()
            node = self.current()
            if node.tag in TABLE_CONTEXT and self.in_table_mode():
                if not whitespace:
                    self.reconstruct()
                    node = self.current()
                    if node.tag in TABLE_CONTEXT:
                        node, before = self.foster_place()
            elif node.tag not in ("html", "head", "colgroup"):
                self.reconstruct()
                node = self.current()
        add_child(node, [node, data], before)

    def start(self, tag: str, attrs: dict, self_closing: bool) -> Optional[Node]:
        """Process a start tag. Returns the element whose content follows (for raw text), or
        None when the tag was ignored or is void."""
        if tag == "image":
            tag = "img"
        if tag == "html" or (tag == "body" and self.body is not None):
            target = self.html if tag == "html" else self.body
            for key, value in attrs.items():
                target.attrs.setdefault(key, value)
            return None
        if tag == "body":
            self.start_body()
            self.body.attrs.update(attrs)
            return None
        if self.current().tag == "colgroup" and self.in_table_mode() and tag not in ("col", "template", "html"):
            # Anything else closes the column group.
            self.stack.pop()
        if self.head_noscript():
            if tag in ("head", "noscript"):
                return None
            # Any other start tag closes it (the elements allowed in it stay in the head).
            self.stack.pop()
        if tag == "head":
            if self.head is None and self.body is None:
                self.head = self.insert("head", attrs, True)
            return None
        if self.body is None and self.current().tag in ("html", "head"):
            if tag in HEAD_ELEMENTS or tag == "noscript":
                # Before the body these go into the head, implied when there was no <head>.
                if self.head is None:
                    self.head = Node("head", {}, self.html)
                node = Node(tag, attrs, self.head)
                if tag in VOID_ELEMENTS:
                    return None
                self.stack.append(node)
                return node
            self.start_body()
        current = self.current().tag
        foreign = any(node.tag in ("svg", "math") for node in self.stack)
        if tag in TABLE_CHILDREN:
            if not self.in_scope({"table"}, TABLE_SCOPE):
                return None
            # Implied parents: a cell needs a row, a row needs a table section, a column needs a
            # column group.
            if tag in ("td", "th"):
                self.pop_to({"tr", "table", "template", "html"} | TABLE_SECTIONS, clear=True)
            elif tag == "tr":
                self.pop_to({"table", "template", "html"} | TABLE_SECTIONS, clear=True)
            elif tag == "col":
                self.pop_to({"table", "template", "html", "colgroup"}, clear=True)
            else:
                self.pop_to({"table", "template", "html"}, clear=True)
            if self.current().tag == "table" and tag in ("td", "th", "tr"):
                self.insert("tbody", {}, True)
            if self.current().tag in TABLE_SECTIONS and tag in ("td", "th"):
                self.insert("tr", {}, True)
            if self.current().tag == "table" and tag == "col":
                self.insert("colgroup", {}, True)
            node = self.insert(tag, attrs, tag != "col")
            if tag in MARKER_ELEMENTS:
                self.formatting.append(("marker", node))
            return node
        table_mode = self.in_table_mode()
        if tag == "table" and table_mode:
            self.pop_until({"table"})
            current = self.current().tag
            table_mode = self.in_table_mode()
        if tag == "form":
            templated = any(node.tag == "template" for node in self.stack)
            if self.form is not None and not templated:
                return None
            if table_mode:
                if templated:
                    return None
                self.form = self.insert(tag, attrs, False)
                return None
        if tag in CLOSES_P and self.in_scope({"p"}, BUTTON_SCOPE):
            self.pop_until({"p"})
        if tag in HEADINGS and self.current().tag in HEADINGS:
            self.stack.pop()
        if tag in ("li", "dd", "dt"):
            siblings = {"li"} if tag == "li" else {"dd", "dt"}
            for node in reversed(self.stack):
                if node.tag in siblings:
                    self.pop_until({node.tag})
                    break
                if node.tag in SPECIAL and node.tag not in ("address", "div", "p"):
                    break
        if tag == "button" and self.in_scope({"button"}, SCOPE):
            self.pop_until({"button"})
        if tag in ("option", "optgroup") and self.current().tag == "option":
            self.stack.pop()
        if tag in ("rp", "rt", "rb", "rtc") and self.in_scope({"ruby"}, SCOPE):
            while self.current().tag in ("rb", "rp", "rt") or (tag in ("rb", "rtc") and self.current().tag == "rtc"):
                self.stack.pop()
        if tag == "a":
            earlier = next((entry for entry in reversed(self.after_last_marker()) if entry.tag == "a"), None)
            if earlier is not None:
                self.adoption_agency("a")
                if earlier in self.formatting:
                    self.formatting.remove(earlier)
                if earlier in self.stack:
                    self.stack.remove(earlier)
        if tag not in NO_RECONSTRUCT:
            self.reconstruct()
        if tag == "nobr" and self.in_scope({"nobr"}, SCOPE):
            self.adoption_agency("nobr")
            self.reconstruct()
        foster = self.current().tag in TABLE_CONTEXT and table_mode and tag not in TABLE_KEEPS
        void = tag in VOID_ELEMENTS or (self_closing and (foreign or tag in ("svg", "math")))
        node = self.insert(tag, attrs, not void, foster)
        if tag in FORMATTING:
            self.push_formatting(node)
        if tag in MARKER_ELEMENTS:
            self.formatting.append(("marker", node))
        if tag == "form" and not any(open_node.tag == "template" for open_node in self.stack):
            self.form = node
        return None if void else node

    def end(self, tag: str):
        if tag == "template":
            if any(node.tag == "template" for node in self.stack):
                self.pop_until({"template"})
                self.clear_to_marker()
            return
        if self.head_noscript():
            if tag in ("noscript", "br"):
                self.stack.pop()
            if tag != "br":
                return
        if self.body is None:
            if tag == "head" and self.head is not None and self.head in self.stack:
                self.pop_until({"head"})
            elif tag in ("body", "html", "br"):
                self.start_body()
            return
        if tag in ("body", "html", "br"):
            return
        if tag in FORMATTING:
            if not self.adoption_agency(tag):
                self.any_other_end(tag)
            return
        if tag == "form" and not any(node.tag == "template" for node in self.stack):
            # The form element is removed from the stack; elements opened inside it stay open.
            node, self.form = self.form, None
            if node is not None and node in self.stack and self.in_scope({"form"}, SCOPE):
                self.stack.remove(node)
            return
        if tag == "p":
            if self.in_scope({"p"}, BUTTON_SCOPE):
                self.pop_until({"p"})
        elif tag == "li":
            if self.in_scope({"li"}, LIST_ITEM_SCOPE):
                self.pop_until({"li"})
        elif tag in HEADINGS:
            if self.in_scope(HEADINGS, SCOPE):
                self.pop_until(HEADINGS)
        elif tag in BLOCK_END_TAGS:
            if self.in_scope({tag}, SCOPE):
                self.pop_until({tag})
                if tag in MARKER_ELEMENTS:
                    self.clear_to_marker()
        elif tag in TABLE_CHILDREN or tag == "table":
            if self.in_scope({tag}, TABLE_SCOPE):
                self.pop_until({tag}, clear=True)
        else:
            self.any_other_end(tag)


def parse_html(markup: str) -> TreeBuilder:
    s = markup.replace("\r\n", "\n").replace("\r", "\n")
    tree, i, n = TreeBuilder(), 0, len(s)
    while i < n:
        lt = s.find("<", i)
        if lt < 0:
            tree.text(decode_references(s[i:], False))
            break
        tree.text(decode_references(s[i:lt], False))
        i = lt
        nxt = s[i + 1:i + 2]
        if s.startswith("<!--", i):
            if s.startswith("<!-->", i):
                i += 5
            elif s.startswith("<!--->", i):
                i += 6
            else:
                ends = [(s.find(mark, i + 4), len(mark)) for mark in ("-->", "--!>")]
                ends = [(pos, size) for pos, size in ends if pos >= 0]
                i = min(pos + size for pos, size in ends) if ends else n
        elif nxt in ("!", "?") or (nxt == "/" and s[i + 2:i + 3] not in ALPHA and s[i + 2:i + 3] not in ("", ">")):
            close = s.find(">", i + 2)
            i = n if close < 0 else close + 1
        elif nxt == "/" and s[i + 2:i + 3] == ">":
            i += 3
        elif nxt == "/" and s[i + 2:i + 3] == "":
            tree.text("</")
            i = n
        elif nxt in ALPHA or (nxt == "/" and s[i + 2:i + 3] in ALPHA):
            tag = read_tag(s, i)
            if tag is None:
                break
            i, name, attrs, self_closing = tag
            if nxt == "/":
                tree.end(name)
                continue
            node = tree.start(name, attrs, self_closing)
            if node is None:
                continue
            if name == "plaintext":
                tree.text(s[i:], node)
                break
            if name in RAWTEXT_ELEMENTS or name in RCDATA_ELEMENTS or name == "script":
                if name == "script":
                    stop = script_end(s, i)
                else:
                    stop = next((k for k in range(i, n) if s[k] == "<" and end_tag_at(s, k, name)), n)
                content = s[i:stop]
                tree.text(decode_references(content, False) if name in RCDATA_ELEMENTS else content, node)
                end = read_tag(s, stop) if stop < n else None
                if end is None:
                    break
                i = end[0]
                if tree.current() is node:
                    tree.stack.pop()
        else:
            tree.text("<")
            i += 1
    return tree


def text_is_hidden(node: Node):
    """(excluded, hidden) for text inserted into node: excluded when an ancestor is an excluded
    element; hidden when an ancestor has the hidden attribute or a hiding inline style, is an
    element whose content is never rendered, is a dialog without open, or is a details without
    open and the text is not inside its first summary child."""
    excluded = hidden = False
    child = None
    while node is not None and node.tag != "#document":
        attrs = node.attrs
        if node.tag in EXCLUDED_ELEMENTS:
            excluded = True
        if "hidden" in attrs or style_hides(attrs.get("style", "")) or node.tag in UNRENDERED_CONTENT:
            hidden = True
        if node.tag == "dialog" and "open" not in attrs:
            hidden = True
        first_summary = next((element for element in node.children
                              if isinstance(element, Node) and element.tag == "summary"), None)
        if node.tag == "details" and "open" not in attrs and (child is None or child is not first_summary):
            hidden = True
        child, node = node, node.parent
    return excluded, hidden


def html_text(markup: str):
    """(visible text, hidden text) of an HTML body. Excluded content is in neither."""
    visible, hidden = [], []
    pending = [parse_html(markup).root]
    while pending:
        item = pending.pop()
        if isinstance(item, Node):
            pending.extend(reversed(item.children))
            continue
        is_excluded, is_hidden = text_is_hidden(item[0])
        if not is_excluded:
            (hidden if is_hidden else visible).append(item[1])
    return "".join(visible), "".join(hidden)


def disposition_and_filename(headers: dict):
    """(Content-Disposition type, part has a filename). A filename is a non-empty filename or
    filename* parameter of Content-Disposition (RFC 2231 sections included), or name or name*
    of Content-Type."""
    disposition, disposition_params = content_type(headers.get("content-disposition"))
    _, type_params = content_type(headers.get("content-type"))
    named = any(value for key, value in disposition_params.items()
                if key == "filename" or key.startswith("filename*"))
    named = named or any(value for key, value in type_params.items()
                         if key == "name" or key.startswith("name*"))
    return disposition, named


def is_text_leaf(headers: dict) -> Optional[bool]:
    """§4.3.2: text/plain or text/html (or no Content-Type), not an attachment, no filename.
    None when the Content-Type is present but has no "/", which this checker leaves undecided."""
    mime_type, _ = content_type(headers.get("content-type"))
    if mime_type is not None and "/" not in mime_type:
        return None
    disposition, named = disposition_and_filename(headers)
    return (mime_type in (None, "text/plain", "text/html")) and disposition != "attachment" and not named


def header_values(fields, warnings: set) -> dict:
    """First value of each field name, decoded per §4.2 (UTF-8, else windows-1252, after BOM
    sniffing), adding charset-fallback and duplicate-header where they apply."""
    headers = {}
    for name, raw in fields:
        value, fallback = decode_text(raw, None)
        if fallback:
            warnings.add("charset-fallback")
        if name in headers:
            if name in SINGLE_INSTANCE:
                warnings.add("duplicate-header")
            continue
        headers[name] = value
    return headers


def multipart_parts(body: bytes, boundary: str):
    """(parts, closed) of a multipart body (RFC 2046). A delimiter line starts with "--" and the
    boundary; it is the close delimiter when "--" follows. The CRLF or LF before a delimiter
    belongs to the delimiter. Text before the first delimiter and after the close is ignored;
    with no close delimiter the last part runs to the end of the body."""
    mark = b"--" + boundary.encode("utf-8")
    parts, start, pos = [], None, 0
    while pos <= len(body):
        end = body.find(b"\n", pos)
        end = len(body) if end < 0 else end
        if body.startswith(mark, pos):
            if start is not None:
                stop = pos
                if stop > start and body[stop - 1:stop] == b"\n":
                    stop -= 1
                    if stop > start and body[stop - 1:stop] == b"\r":
                        stop -= 1
                parts.append(body[start:stop])
            if body[pos + len(mark):pos + len(mark) + 2] == b"--":
                return parts, True
            start = min(end + 1, len(body))
        pos = end + 1
    if start is not None:
        parts.append(body[start:])
    return parts, False


def read_leaf(headers: dict, body: bytes, warnings: set, texts: list):
    """Decode one text leaf sent as 7bit, 8bit or binary and append (visible, hidden) to texts."""
    mime_type, params = content_type(headers.get("content-type"))
    encoding = strip_ws(headers.get("content-transfer-encoding", "7bit")).lower()
    if encoding not in ("7bit", "8bit", "binary"):
        texts.append(None)
        return
    text, fallback = decode_text(body, params.get("charset"))
    if fallback:
        warnings.add("charset-fallback")
    if mime_type == "text/html":
        visible, hidden = html_text(text)
        if hidden.strip(WHITE_SPACE):
            warnings.add("hidden-content")
        texts.append((visible, hidden, True))
    else:
        texts.append((re.sub(r"\r\n?", "\n", text), "", False))


def read_message(octets: bytes):
    """The header-derived inputs to §5 and the warnings this checker can determine. The body is
    read only when it is a single text leaf, or a multipart/mixed whose parts are leaves; text
    checks are possible only when every text leaf read was 7bit, 8bit or binary."""
    fields, body, skipped = split_message(octets)
    warnings = set()
    if skipped:
        warnings.add("malformed-mime")
    headers = header_values(fields, warnings)
    subject = headers.get("subject")
    if subject is not None:
        subject, fallback = decode_unstructured(strip_ws(subject))
        if fallback:
            warnings.add("charset-fallback")
    mime_type, params = content_type(headers.get("content-type"))
    texts = []
    if mime_type and mime_type.startswith("multipart/"):
        if not params.get("boundary"):
            # §4.3.2: a multipart with no boundary is malformed and is not descended into, so it
            # is an attachment and the message has no text body.
            warnings.update({"malformed-mime", "opaque-body"})
        else:
            parts, closed = multipart_parts(body, params["boundary"])
            if not closed:
                warnings.add("malformed-mime")
            if mime_type == "multipart/mixed":
                for part in parts:
                    part_fields, part_body, part_skipped = split_message(part)
                    if part_skipped:
                        warnings.add("malformed-mime")
                    part_headers = header_values(part_fields, warnings)
                    part_type, _ = content_type(part_headers.get("content-type"))
                    if part_type and part_type.startswith("multipart/"):
                        texts.append(None)
                    elif is_text_leaf(part_headers):
                        read_leaf(part_headers, part_body, warnings, texts)
            else:
                texts.append(None)
    else:
        leaf = is_text_leaf(headers)
        if leaf:
            read_leaf(headers, body, warnings, texts)
        elif leaf is False:
            warnings.add("opaque-body")
        else:
            texts.append(None)
    from_value, from_fallback = metadata_from(headers.get("from"))
    if from_fallback:
        warnings.add("charset-fallback")
    msg = {
        "references": extract_ids(headers.get("references")),
        "inReplyTo": headers.get("in-reply-to"),
        "messageId": headers.get("message-id"),
        "from": (from_value or {}).get("email"),
        "subject": subject,
        "date": headers.get("date"),
    }
    own_id = valid_message_id(headers.get("message-id"))
    if own_id is None:
        warnings.add("message-id-synthesized")
    msg["metadataFrom"] = from_value
    msg["text"] = None if None in texts or not texts else (
        "".join(v for v, _, _ in texts), "".join(h for _, h, _ in texts), any(k for _, _, k in texts))
    return msg, own_id, warnings


def raw_full_encoding(octets: bytes) -> str:
    """§4.3: a JSON string only for valid UTF-8 with no 0x00 octet."""
    if b"\x00" in octets:
        return "base64"
    try:
        octets.decode("utf-8")
        return "utf8"
    except UnicodeDecodeError:
        return "base64"


# Warnings the specification requires whenever this checker finds them. A fixture must list
# each one that applies; any other warning it lists must be one this checker also finds.
REQUIRED_WARNINGS = {"message-id-synthesized", "duplicate-header", "charset-fallback", "malformed-mime",
                     "hidden-content", "opaque-body"}


def check_message_fixture(fixture):
    problems = []
    inp, want = fixture["input"], fixture["expected"]
    octets = base64.b64decode(inp["rawBase64"])
    msg, own_id, warnings = read_message(octets)
    encoding = raw_full_encoding(octets)
    got = {"rawFullEncoding": encoding}
    got["messageId"] = own_id or "generated-" + hashlib.sha256(octets).hexdigest()[:32] + "@aecs.local"
    if "rawFull" in want:
        got["rawFull"] = octets.decode("utf-8") if encoding == "utf8" else base64.b64encode(octets).decode("ascii")
    got["threadId"], got["threadIdSource"] = thread_id_and_source(msg)
    got["metadataFrom"] = msg["metadataFrom"]
    got["metadataSubject"] = msg["subject"]
    for key, value in want.items():
        if key in ("warningsInclude", "textMustContain", "textMustNotContain"):
            continue
        if got.get(key) != value:
            problems.append(f"{key}: got={got.get(key)!r} want={value!r}")
    if "textMustContain" in want or "textMustNotContain" in want:
        if msg["text"] is None:
            problems.append("text checks need a body of text leaves this checker can read")
        else:
            visible, hidden, has_html = msg["text"]
            for snippet in want.get("textMustContain", []):
                if snippet not in visible:
                    problems.append(f"textMustContain is not in content.text: {snippet!r}")
            source = octets.decode("utf-8", errors="replace")
            for snippet in want.get("textMustNotContain", []):
                # With an HTML leaf a snippet must be hidden text or occur in the message octets,
                # so that the check is not vacuous.
                if snippet in visible or (has_html and snippet not in hidden and snippet not in source):
                    problems.append(f"textMustNotContain is not text §4.3.2 or §4.3.3 leaves out: {snippet!r}")
    expected_warnings = set(want.get("warningsInclude", []))
    for warning in sorted(expected_warnings - warnings):
        problems.append(f"warningsInclude lists {warning!r}, which this checker does not find")
    for warning in sorted((warnings & REQUIRED_WARNINGS) - expected_warnings):
        problems.append(f"warningsInclude omits {warning!r}, which the specification requires here")
    return problems


# --- AECS-1 §4.3.1 line rules (content-preservation fixtures) ---------------------

def is_attribution(lines, i):
    line = lines[i].strip()
    if re.match(r"^On\b.+wrote:$", line, re.I):
        return True
    if not re.match(r"^On\b.+", line, re.I) or i + 1 >= len(lines):
        return False
    nxt = lines[i + 1].strip()
    after = lines[i + 2].strip() if i + 2 < len(lines) else ""
    return bool(re.search(r"wrote:$", nxt, re.I)) and len(nxt) <= 80 and (after == "" or after.startswith(">"))


def is_header_block(lines, i):
    if i < 0 or i >= len(lines) or not re.match(r"^From:\s+\S+", lines[i].strip(), re.I):
        return False
    window = [l.strip() for l in lines[i + 1:i + 6] if l.strip()]
    return any(re.match(r"^(Sent|Date|To|Subject):\s+", l, re.I) for l in window)


def is_forward_marker(lines, i):
    """True when the previous non-empty line marks a forward, so the header block is forwarded content."""
    prev = next((lines[j].strip() for j in range(i - 1, -1, -1) if lines[j].strip()), "")
    return bool(re.match(r"^[-_]{2,}\s*Forwarded message\s*[-_]{2,}$", prev, re.I) or re.match(r"^Begin forwarded message:$", prev, re.I))


def history_start(lines):
    for i, raw in enumerate(lines):
        line = raw.strip()
        if re.match(r"^-{2,}\s*Original Message\s*-{2,}$", line, re.I):
            return i
        if re.match(r"^_{5,}$", line):
            nxt = next((j for j in range(i + 1, len(lines)) if lines[j].strip()), -1)
            if is_header_block(lines, nxt):
                return i
        elif is_header_block(lines, i) and not is_forward_marker(lines, i):
            return i
    return len(lines)


def classify(lines):
    """Return (kind per line, index where unprefixed history starts)."""
    end = history_start(lines)
    kinds = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if i >= end:
            kinds.append("history")
        elif not line:
            kinds.append("blank")
        elif line.startswith(">"):
            kinds.append("quoted")
        elif is_attribution(lines, i) or (i > 0 and re.search(r"wrote:$", line, re.I) and is_attribution(lines, i - 1)):
            kinds.append("attribution")
        else:
            kinds.append("authored")
    return kinds


# --- AECS-1 §4.3.4 invisible-character rule -----------------------------------------

def is_variation_selector(ch: str) -> bool:
    return 0xFE00 <= ord(ch) <= 0xFE0F or 0xE0100 <= ord(ch) <= 0xE01EF


def is_tag(ch: str) -> bool:
    return 0xE0000 <= ord(ch) <= 0xE007F


def is_flag_tag(ch: str) -> bool:
    return 0xE0030 <= ord(ch) <= 0xE0039 or 0xE0061 <= ord(ch) <= 0xE007A


def emoji_tag_sequence_length(text: str, i: int) -> int:
    """Length of the emoji tag sequence starting at i, or 0 when there is none."""
    if text[i] != "\U0001F3F4":
        return 0
    j = i + 1
    while j < len(text) and j - i - 1 < 6 and is_flag_tag(text[j]):
        j += 1
    count = j - i - 1
    if 3 <= count <= 6 and j < len(text) and text[j] == "\U000E007F":
        return j - i + 1
    return 0


def invisible_rule(text: str) -> str:
    """The MUST removals of the invisible-character rule, in their order."""
    text = "".join(ch for ch in text
                   if not ((ord(ch) < 0x20 and ch not in "\t\n") or 0x7F <= ord(ch) <= 0x9F))
    out, i = [], 0
    while i < len(text):
        length = emoji_tag_sequence_length(text, i)
        if length:
            out.append(text[i:i + length])
            i += length
            continue
        if not is_tag(text[i]):
            out.append(text[i])
        i += 1
    kept = []
    for ch in "".join(out):
        if is_variation_selector(ch) and kept and is_variation_selector(kept[-1]):
            continue
        kept.append(ch)
    return "".join(kept)


# Characters the rule says SHOULD be removed: a producer may or may not keep them.
OPTIONAL_REMOVALS = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
                        "\u200b\u2060\ufeff")


def check_content_fixture(fixture):
    """Return a list of problems; empty means the fixture agrees with §4.3.1 and §4.3.4.
    Lines are classified after the invisible-character rule's MUST removals, the only
    character-level change §4.3.4 requires; a snippet those removals delete must be dropped."""
    source = fixture["input"]["text"]
    lines = invisible_rule(source).split("\n")
    kinds = classify(lines)
    authored = [i for i, k in enumerate(kinds) if k == "authored"]
    last_authored = authored[-1] if authored else -1
    problems = []

    def owning_lines(snippet):
        return [i for i, l in enumerate(lines) if snippet in l]

    for snippet in fixture["expected"].get("mustContain", []):
        idx = owning_lines(snippet)
        if any(ch in OPTIONAL_REMOVALS for ch in snippet):
            problems.append(f"mustContain holds a character a producer may remove: {snippet!r}")
        elif not idx:
            problems.append(f"mustContain not in input after the invisible-character rule: {snippet!r}")
        elif authored and not any(kinds[i] == "authored" for i in idx):
            problems.append(f"mustContain is not an authored line, so §4.3.1 allows removing it: {snippet!r}")
    for snippet in fixture["expected"].get("mustNotContain", []):
        if snippet not in source:
            problems.append(f"mustNotContain not in input: {snippet!r}")
            continue
        for i in owning_lines(snippet):
            removable = kinds[i] in ("history", "attribution") or (kinds[i] == "quoted" and i > last_authored)
            if not removable:
                problems.append(f"mustNotContain is a line §4.3.1 requires keeping: {snippet!r}")
    return problems


# --- Fixture runners -----------------------------------------------------------------

def report(label, problems):
    print(f"[{'FAIL' if problems else 'ok'}] {label}")
    for problem in problems:
        print(f"         {problem}")
    return bool(problems)


def driver_message(inp: dict) -> dict:
    """The threadId op of DRIVER.md: references holds raw References values, each extracted
    per §5.2 in order; inReplyTo and messageId are raw values tested whole."""
    msg = dict(inp)
    msg["references"] = [found for value in inp.get("references") or [] for found in extract_ids(value)]
    return msg


def check_threading_fixture(fixture):
    got_thread_id = thread_id(driver_message(fixture["input"]))
    got_date = metadata_date(fixture["input"]["date"])
    got_timestamp = metadata_timestamp(fixture["input"]["date"])
    want = fixture["expected"]
    problems = []
    if got_thread_id != want["threadId"]:
        problems.append(f"threadId: got={got_thread_id!r} want={want['threadId']!r}")
    if "metadataDate" in want and got_date != want["metadataDate"]:
        problems.append(f"metadataDate: got={got_date!r} want={want['metadataDate']!r}")
    if got_timestamp != want["metadataTimestamp"]:
        problems.append(f"timestamp: got={got_timestamp!r} want={want['metadataTimestamp']!r}")
    return problems


def check_dates_fixture(fixture):
    problems = []
    for case in fixture["cases"]:
        got_date = metadata_date(case["input"])
        got_ts = metadata_timestamp(case["input"])
        if got_date != case["metadataDate"] or got_ts != case["metadataTimestamp"]:
            problems.append(f"{case['name']}: {case['input']!r}: got ({got_date!r}, {got_ts!r}) want "
                            f"({case['metadataDate']!r}, {case['metadataTimestamp']!r})")
    return problems


def check_references_fixture(fixture):
    problems = []
    for case in fixture["cases"]:
        inp, want = case["input"], case["expected"]
        refs = extract_ids(inp.get("references"))
        irt = extract_ids(inp.get("inReplyTo"))
        msg = {
            "references": refs,
            "inReplyTo": inp.get("inReplyTo"),
            "messageId": inp.get("messageId"),
            "from": inp.get("from"),
            "subject": inp.get("subject"),
            "date": inp.get("date"),
        }
        got = {
            "references": refs,
            "inReplyTo": irt[0] if irt else None,
        }
        got["threadId"], got["threadIdSource"] = thread_id_and_source(msg)
        for key, value in want.items():
            if got.get(key) != value:
                problems.append(f"{case['name']}: {key} got={got.get(key)!r} want={value!r}")
    return problems


def check_schema_fixtures(paths):
    try:
        import jsonschema
    except ImportError:
        print("[skip] schema/ instances (pip install jsonschema to check them)")
        return 0
    with open(os.path.join(HERE, "..", "schema", "normalized-email.schema.json"), encoding="utf-8") as handle:
        schema = json.load(handle)
    validator = jsonschema.Draft202012Validator(schema)
    failures = 0
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            fixture = json.load(handle)
        errors = list(validator.iter_errors(fixture["instance"]))
        ok = (not errors) == fixture["valid"]
        problems = [] if ok else [f"expected valid={fixture['valid']}, errors={[e.message for e in errors][:3]}"]
        failures += report(f"schema/{os.path.basename(path)}", problems)
    print(f"{len(paths) - failures}/{len(paths)} schema/ fixtures verified\n")
    return failures


def run(directory, check):
    paths = sorted(glob.glob(os.path.join(HERE, directory, "*.json")))
    failures = 0
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            failures += report(f"{directory}/{os.path.basename(path)}", check(json.load(handle)))
    print(f"{len(paths) - failures}/{len(paths)} {directory}/ fixtures verified\n")
    return len(paths), failures


def main() -> int:
    total, failures = 0, 0
    for directory, check in (
        ("fixtures", check_threading_fixture),
        ("references", check_references_fixture),
        ("dates", check_dates_fixture),
        ("messages", check_message_fixture),
        ("content", check_content_fixture),
    ):
        count, failed = run(directory, check)
        total += count
        failures += failed
    schema_paths = sorted(glob.glob(os.path.join(HERE, "schema", "*.json")))
    failures += check_schema_fixtures(schema_paths)
    total += len(schema_paths)
    if total == 0:
        print("no fixtures found: run from anywhere, but keep this file inside specs/conformance/")
        return 1
    print(f"{total - failures}/{total} fixture files verified")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
