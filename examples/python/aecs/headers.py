"""Header text helpers shared by threading, dates and normalisation."""

from __future__ import annotations

import base64
import binascii
import re
from typing import List, Optional, Tuple

from .charsets import decode as decode_charset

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

_WS_CLASS = "".join(re.escape(ch) for ch in WHITE_SPACE)
# §4.2: charset (non-empty) and payload hold no "?", no White_Space and no U+001C to U+001F.
# Spelled out rather than \s, so the set does not depend on the regular expression engine.
_EW_CHAR = f"[^?{_WS_CLASS}\x1c-\x1f]"
_ENCODED_WORD = re.compile(f"=\\?({_EW_CHAR}+)\\?([BbQq])\\?({_EW_CHAR}*)\\?=")
# A B payload: complete groups of four, padding only at the end of the last group.
_BASE64_PAYLOAD = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")
# A Q escape: "=" and two ASCII hexadecimal digits, never int()'s sign or Unicode digits.
_HEX_PAIR = re.compile(r"[0-9A-Fa-f]{2}")


# Bounds on a header section (§4.3.2). The message's own header section is read whole or
# not at all: identifiers are never derived from a truncated one.
MAX_HEADER_BYTES = 256 * 1024
MAX_HEADER_FIELDS = 2000


class HeaderLimitError(ValueError):
    """The message's header section is past a limit, so it cannot be normalised (§4.3.2)."""


RawField = Tuple[str, bytes]  # (lowercased name, raw value octets, unfolded)


def scan_header_section(octets: bytes, start: int = 0, max_bytes: int = MAX_HEADER_BYTES,
                        max_fields: int = MAX_HEADER_FIELDS
                        ) -> Tuple[List[RawField], int, bool, bool]:
    """Read one header section of ``octets`` from ``start``, in linear time.

    §4.2: a line ends at CRLF, at a bare LF or at the end of the octets, and a CR that is the
    last octet belongs to that last line ending; any other bare CR is part of the value. A line that
    starts with space or tab continues the previous field (unfolding). A line with no colon
    is skipped. Returns the fields, the offset of the body, whether a limit was hit (the
    section is then incomplete) and whether a line was skipped (``malformed-mime``).
    Reading stops as soon as a limit is passed.
    """
    fields: List[Tuple[str, List[bytes]]] = []
    skipped = False
    pos = start
    size = len(octets)
    while pos < size:
        end = octets.find(b"\n", pos)
        line_end = end + 1 if end >= 0 else size
        if line_end - start > max_bytes:
            return [], line_end, True, skipped
        line = octets[pos:end] if end >= 0 else octets[pos:]
        # A CR before the LF, or a CR that is the last octet, belongs to the line ending.
        if line.endswith(b"\r"):
            line = line[:-1]
        pos = line_end
        if not line:
            break
        if line[:1] in (b" ", b"\t") and fields:
            fields[-1][1].append(line)
        elif b":" in line:
            if len(fields) >= max_fields:
                return [], pos, True, skipped
            name, value = line.split(b":", 1)
            fields.append((name.strip(b" \t").decode("latin-1").lower(), [value]))
        else:
            skipped = True
    return [(name, b"".join(parts)) for name, parts in fields], pos, False, skipped


def header_fields(octets: bytes) -> Tuple[List[Field], int, bool]:
    """The message's header fields, each decoded on its own, the offset of the body, and
    whether a header line was skipped (§4.2 then requires ``malformed-mime``).

    Each field is decoded as a text leaf with no charset (§4.2): a byte order mark decides,
    else UTF-8 (RFC 6532), else windows-1252 with a charset fallback.
    Raises :class:`HeaderLimitError` when the header section passes ``MAX_HEADER_BYTES`` or
    ``MAX_HEADER_FIELDS``.
    """
    fields, body_start, limited, skipped = scan_header_section(octets)
    if limited:
        raise HeaderLimitError(
            f"header section exceeds {MAX_HEADER_BYTES} octets or {MAX_HEADER_FIELDS} fields")
    decoded: List[Field] = []
    for name, value in fields:
        text, fallback = decode_charset(value, None)
        decoded.append((name, text, fallback))
    return decoded, body_start, skipped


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
            if not _BASE64_PAYLOAD.fullmatch(payload):
                return None
            octets = base64.b64decode(payload, validate=True)
        else:
            buffer = bytearray()
            i = 0
            while i < len(payload):
                ch = payload[i]
                if ch == "=":
                    pair = payload[i + 1:i + 3]
                    if not _HEX_PAIR.fullmatch(pair):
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
        text, used = decode_charset(octets, None)
        fallback = fallback or used
        return text

    # Every octet of a multi-byte UTF-8 sequence is escaped, so each run decodes on its own.
    text = _ESCAPED_RUN.sub(decode_run, value)
    if _LONE_SURROGATE.search(text):
        fallback = True
        text = _LONE_SURROGATE.sub("�", text)
    return text, fallback
