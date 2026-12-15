"""Header text helpers shared by threading, dates and normalisation."""

from __future__ import annotations

import base64
import binascii
import re
from typing import List, Optional, Tuple

from .charsets import decode as decode_charset
from .charsets import decode_windows_1252

_FOLD = re.compile(r"\r?\n(?=[ \t])")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
_ESCAPED_RUN = re.compile(r"[\udc80-\udcff]+")


def unfold(value: str) -> str:
    """Remove a line break that is followed by whitespace (RFC 5322 §2.2.3)."""
    return _FOLD.sub("", value)


# §5: whitespace is the Unicode White_Space property. Python's str.isspace() and re's \s
# differ from it (they include U+001C to U+001F), so the set is spelled out.
WHITE_SPACE = ("\t\n\v\f\r \u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
               "\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000")

Field = Tuple[str, str, bool]  # (lowercased name, decoded unfolded value, charset fallback)

_ENCODED_WORD = re.compile(r"=\?([^?\s]+)\?([BbQq])\?([^?\s]*)\?=")


def header_fields(octets: bytes) -> Tuple[List[Field], int]:
    """Split the header section of ``octets`` into fields, and find where the body starts.

    §4.2: a line ends at CRLF or at a bare LF; a bare CR is part of the value. A line that
    starts with space or tab continues the previous field (unfolding). A line with no colon
    is skipped. Each field's octets are decoded on their own: UTF-8 (RFC 6532), else
    windows-1252 with a charset fallback. The second value is the offset of the body.
    """
    fields: List[list] = []
    pos = 0
    while pos < len(octets):
        end = octets.find(b"\n", pos)
        line = octets[pos:end] if end >= 0 else octets[pos:]
        if end >= 0 and line.endswith(b"\r"):
            line = line[:-1]
        pos = end + 1 if end >= 0 else len(octets)
        if not line:
            break
        if line[:1] in (b" ", b"\t") and fields:
            fields[-1][1] += line
        elif b":" in line:
            name, value = line.split(b":", 1)
            fields.append([name.strip(b" \t").decode("latin-1").lower(), value])
    decoded: List[Field] = []
    for name, value in fields:
        try:
            decoded.append((name, value.decode("utf-8"), False))
        except UnicodeDecodeError:
            decoded.append((name, decode_windows_1252(value), True))
    return decoded, pos


def first_fields(fields: List[Field]) -> dict:
    """The first occurrence of each field, by lowercased name."""
    first: dict = {}
    for name, value, _ in fields:
        first.setdefault(name, value)
    return first


def _decode_encoded_word(match: re.Match) -> Optional[Tuple[str, bool]]:
    """One RFC 2047 encoded word: ``(text, fallback)``, or ``None`` to leave it literal."""
    charset, encoding, payload = match.groups()
    charset = charset.split("*", 1)[0]  # RFC 2231 language suffix
    try:
        if encoding in "Bb":
            octets = base64.b64decode(payload, validate=True)
        else:
            buffer = bytearray()
            i = 0
            while i < len(payload):
                ch = payload[i]
                if ch == "=":
                    pair = payload[i + 1:i + 3]
                    if len(pair) != 2:
                        return None
                    buffer.append(int(pair, 16))
                    i += 3
                    continue
                buffer += b" " if ch == "_" else ch.encode("ascii")
                i += 1
            octets = bytes(buffer)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return None
    return decode_charset(octets, charset)


def decode_words(value: str) -> Tuple[str, bool]:
    """Decode the encoded words in unstructured text. Returns ``(text, charset_fallback)``.

    Whitespace between two adjacent encoded words is dropped; an invalid word stays literal.
    Decoded text is never parsed again, so it cannot supply a delimiter or a header.
    """
    out: List[str] = []
    pos = 0
    fallback = False
    last_was_word = False
    for match in _ENCODED_WORD.finditer(value):
        between = value[pos:match.start()]
        decoded = _decode_encoded_word(match)
        if decoded is None:
            out.append(between + match.group(0))
            last_was_word = False
        else:
            if not (last_was_word and not between.strip(WHITE_SPACE)):
                out.append(between)
            out.append(decoded[0])
            fallback = fallback or decoded[1]
            last_was_word = True
        pos = match.end()
    out.append(value[pos:])
    return "".join(out), fallback


def remove_comments(value: str) -> str:
    """Remove RFC 5322 comments: parenthesised, nestable, backslash-escaped."""
    out = []
    depth = 0
    escaped = False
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


def fix_surrogates(value: str) -> tuple[str, bool]:
    """Turn surrogate-escaped octets (from the email parser) back into text.

    Runs of escaped octets are decoded as UTF-8 (RFC 6532), falling back to windows-1252.
    Any other lone surrogate becomes U+FFFD. Returns the text and whether a fallback or
    replacement was needed.
    """
    if not _LONE_SURROGATE.search(value):
        return value, False
    fallback = False

    def decode_run(match: re.Match) -> str:
        nonlocal fallback
        octets = bytes(ord(ch) - 0xDC00 for ch in match.group(0))
        try:
            return octets.decode("utf-8")
        except UnicodeDecodeError:
            fallback = True
            return decode_windows_1252(octets)

    # Every octet of a multi-byte UTF-8 sequence is escaped, so each run decodes on its own.
    text = _ESCAPED_RUN.sub(decode_run, value)
    if _LONE_SURROGATE.search(text):
        fallback = True
        text = _LONE_SURROGATE.sub("�", text)
    return text, fallback
