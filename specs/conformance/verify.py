#!/usr/bin/env python3
"""
Checker for the AECS-1 conformance fixtures in specs/conformance/.

This is not an implementation of AECS-1. It is an independent, minimal reading of
AECS-1 §4.1.1 (synthetic Message-IDs), §4.2 (header parsing), §4.3 (rawFull), §5
(threading), §6 (timestamps) and, for a top-level text/html body, the hidden-content rule
in §4.3.3, used only to confirm that the fixtures' "expected" values
agree with the specification. It also checks the content fixtures
(specs/conformance/content/*.json) against the line rules in AECS-1 §4.3.1 and the
invisible-character rule in §4.3.4: every line a
fixture requires to be kept must be one the spec forbids removing, and every line it
requires to be removed must be one the spec allows removing. For whole messages it computes
only the warnings it can determine from the header section and the top-level body part;
a fixture may expect only warnings this checker also finds. Run it whenever a fixture is
added or changed:

    python3 specs/conformance/verify.py

Standard library only.
"""

import base64
import binascii
import datetime
import glob
import hashlib
import html.parser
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
RFC5322 = re.compile(
    r"^(?:[A-Za-z]+ ?, ?)?([0-9]{1,2}) ([A-Za-z]{3}) ([0-9]{2,4}) "
    r"([0-9]{2}) ?: ?([0-9]{2})(?: ?: ?([0-9]{2}))? ?([+-][0-9]{4}|[A-Za-z]+)$"
)
ISO = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})$"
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
    match = ISO.match(text)
    if match:
        y, mon, d, h, mi, s, zone = match.groups()
        offset = 0 if zone == "Z" else numeric_zone(zone[0], zone[1:3], zone[4:6])
        if offset is None:
            return None
        return to_epoch(int(y), int(mon), int(d), int(h), int(mi), int(s), offset)
    match = RFC5322.match(text)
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
UTF8_LABELS = {"utf-8", "utf8", "unicode-1-1-utf-8", "unicode11utf8", "unicode20utf8", "x-unicode20utf8"}
WINDOWS_1252_LABELS = {"ansi_x3.4-1968", "ascii", "cp1252", "cp819", "csisolatin1", "ibm819",
                       "iso-8859-1", "iso-ir-100", "iso8859-1", "iso88591", "iso_8859-1",
                       "iso_8859-1:1987", "l1", "latin1", "us-ascii", "windows-1252", "x-cp1252"}


def decode_windows_1252(octets: bytes) -> str:
    """WHATWG windows-1252: the five octets cp1252 leaves undefined map to C1 code points."""
    out = []
    for b in octets:
        try:
            out.append(bytes([b]).decode("cp1252"))
        except UnicodeDecodeError:
            out.append(chr(b))
    return "".join(out)


def decode_text(octets: bytes, label: Optional[str]):
    """§4.3.2 charset rules for the labels this checker knows. Returns (text, fallback_used).
    Any label it does not know is treated as unknown, which is enough for the fixtures."""
    name = (label or "").strip(WHITE_SPACE).lower()
    if name in WINDOWS_1252_LABELS:
        return decode_windows_1252(octets), False
    ignored_label = bool(name) and name not in UTF8_LABELS
    try:
        return octets.decode("utf-8"), ignored_label
    except UnicodeDecodeError:
        if name in UTF8_LABELS:
            return octets.decode("utf-8", errors="replace"), True
        return decode_windows_1252(octets), True


def split_message(octets: bytes):
    """Header fields [name, unfolded value octets], the body, and whether a header line was
    skipped. A line ends at CRLF or bare LF; a bare CR is part of the value. A line that
    starts with a space or tab continues the last field; before the first field it is read
    like any other line. A line that is neither a continuation nor contains ":" is skipped
    and the header continues (§4.2)."""
    fields, pos, skipped = [], 0, False
    while pos < len(octets):
        end = octets.find(b"\n", pos)
        line = octets[pos:end] if end >= 0 else octets[pos:]
        if end >= 0 and line.endswith(b"\r"):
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


# --- AECS-1 §4.3.3 hidden HTML (top-level text/html bodies) -----------------------------

ASCII_WS = "\t\n\f\r "
HIDING_DECLARATIONS = {("display", "none"), ("visibility", "hidden")}
EXCLUDED_ELEMENTS = {"head", "title", "style", "script", "template"}
VOID_ELEMENTS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                 "source", "track", "wbr"}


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


def style_hides(style: str) -> bool:
    """True when an inline style (character references already decoded) has a declaration
    display:none or visibility:hidden under the §4.3.3 matching rule."""
    for declaration in remove_css_comments(style).split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name, value = name.strip(ASCII_WS).lower(), value.strip(ASCII_WS).lower()
        if value.endswith("!important"):
            value = value[:-len("!important")].strip(ASCII_WS)
        if (name, value) in HIDING_DECLARATIONS:
            return True
    return False


class HiddenTextParser(html.parser.HTMLParser):
    """Sorts the text of a well-formed HTML body into visible and hidden (§4.3.3). Text of
    excluded elements and comments is neither. Enough for the fixtures, not a full tree builder."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.visible, self.hidden = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag in VOID_ELEMENTS:
            return
        attributes = dict(attrs)
        hides = "hidden" in attributes or style_hides(attributes.get("style") or "")
        self.stack.append((tag, hides))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if any(tag in EXCLUDED_ELEMENTS for tag, _ in self.stack):
            return
        (self.hidden if any(hides for _, hides in self.stack) else self.visible).append(data)


def html_text(markup: str):
    """(visible text, hidden text) of an HTML body."""
    parser = HiddenTextParser()
    parser.feed(markup)
    parser.close()
    return "".join(parser.visible), "".join(parser.hidden)


def read_message(octets: bytes):
    """The header-derived inputs to §5 and the warnings this checker can determine."""
    fields, body, skipped = split_message(octets)
    headers, warnings = {}, set()
    if skipped:
        warnings.add("malformed-mime")
    for name, raw in fields:
        try:
            value = raw.decode("utf-8")
        except UnicodeDecodeError:
            value = decode_windows_1252(raw)
            warnings.add("charset-fallback")
        if name in headers:
            if name in SINGLE_INSTANCE:
                warnings.add("duplicate-header")
            continue
        headers[name] = value
    subject = headers.get("subject")
    if subject is not None:
        subject, fallback = decode_unstructured(strip_ws(subject))
        if fallback:
            warnings.add("charset-fallback")
    mime_type, params = content_type(headers.get("content-type"))
    encoding = strip_ws(headers.get("content-transfer-encoding", "7bit")).lower()
    html = None
    if mime_type and mime_type.startswith("multipart/") and "boundary" in params:
        close = b"--" + params["boundary"].encode("utf-8") + b"--"
        if not re.search(rb"(^|\n)" + re.escape(close), body):
            warnings.add("malformed-mime")
    elif (mime_type is None or mime_type.startswith("text/")) and encoding in ("7bit", "8bit", "binary"):
        text, fallback = decode_text(body, params.get("charset"))
        if fallback:
            warnings.add("charset-fallback")
        if mime_type == "text/html":
            html = html_text(text)
            if html[1].strip(WHITE_SPACE):
                warnings.add("hidden-content")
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
    msg["html"] = html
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
                     "hidden-content"}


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
    for key, value in want.items():
        if key in ("warningsInclude", "textMustContain", "textMustNotContain"):
            continue
        if got.get(key) != value:
            problems.append(f"{key}: got={got.get(key)!r} want={value!r}")
    if "textMustContain" in want or "textMustNotContain" in want:
        if msg["html"] is None:
            problems.append("text checks need a top-level text/html body this checker can read")
        else:
            visible, hidden = msg["html"]
            for snippet in want.get("textMustContain", []):
                if snippet not in visible:
                    problems.append(f"textMustContain is not visible text under §4.3.3: {snippet!r}")
            for snippet in want.get("textMustNotContain", []):
                if snippet in visible or snippet not in hidden:
                    problems.append(f"textMustNotContain is not hidden text under §4.3.3: {snippet!r}")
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
OPTIONAL_REMOVALS = set("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200b\u2060\ufeff")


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


def check_threading_fixture(fixture):
    got_thread_id = thread_id(fixture["input"])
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
