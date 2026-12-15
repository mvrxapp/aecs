"""The Content-Type grammar and base64 bodies (AECS-1 §4.3.2), as specs/conformance/verify.py
reads them.

The email package reads Content-Type more leniently (it accepts a parameter with no ``;``,
decodes RFC 2231 ``charset*``, and guesses ``text/plain`` for a value with no ``/``) and
decodes base64 differently, so neither is used for what §4.3.2 defines. The MIME header
sections handed to the email package carry ``canonical_content_type`` instead of the sender's
value, so that the email package splits exactly the multiparts this grammar reads.
"""

from __future__ import annotations

import binascii
import re
from typing import Dict, Optional, Tuple

MALFORMED = "malformed"
# Written in place of a malformed Content-Type, with MALFORMED_FIELD, so that the email
# package reads the part as one opaque leaf and the walk knows why.
MALFORMED_TYPE = "application/octet-stream"
MALFORMED_FIELD = "x-aecs-malformed-content-type"
_TSPECIALS = frozenset('()<>@,;:\\"/[]?=')
_OWS = " \t"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_BASE64_ALPHABET = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_NOT_BASE64 = bytes(octet for octet in range(256) if octet not in _BASE64_ALPHABET)
# Complete groups of four, padding only at the end of the last group.
_BASE64_PAYLOAD = re.compile(rb"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")


def _is_token_char(ch: str) -> bool:
    return "!" <= ch <= "~" and ch not in _TSPECIALS


def remove_comments_outside_quotes(value: str) -> str:
    """Remove RFC 5322 comments outside quoted strings; an unclosed comment runs to the end.
    Inside a quoted string or a comment, a backslash escapes the next character."""
    out, depth, quoted, i, n = [], 0, False, 0, len(value)
    while i < n:
        ch = value[i]
        if depth:
            if ch == "\\":
                i += 2
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
        elif quoted:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(value[i + 1])
                i += 1
            elif ch == '"':
                quoted = False
        elif ch == "(":
            depth = 1
        else:
            out.append(ch)
            quoted = ch == '"'
        i += 1
    return "".join(out)


def media_type(value: Optional[str]) -> Tuple[Optional[str], Dict[str, str]]:
    """§4.3.2 Content-Type grammar. ``(None, {})`` when the field is absent, ``(MALFORMED, {})``
    when the value does not match, otherwise ``(type/subtype, parameters)``, with type,
    subtype and parameter names ASCII-lowercased and the first of two parameters with one name
    kept. With comments removed, the value is: type "/" subtype *(";" [name "=" value]), with
    optional spaces and tabs around every element; type, subtype and name are tokens, and a
    value is a token or a closed quoted string. ``charset*`` is just another name."""
    if value is None:
        return None, {}
    text = remove_comments_outside_quotes(value)
    n = len(text)

    def skip(i: int) -> int:
        while i < n and text[i] in _OWS:
            i += 1
        return i

    def token(i: int) -> Tuple[Optional[str], int]:
        j = i
        while j < n and _is_token_char(text[j]):
            j += 1
        return (text[i:j], j) if j > i else (None, i)

    kind, i = token(skip(0))
    i = skip(i)
    if kind is None or text[i:i + 1] != "/":
        return MALFORMED, {}
    subtype, i = token(skip(i + 1))
    if subtype is None:
        return MALFORMED, {}
    params: Dict[str, str] = {}
    i = skip(i)
    while i < n:
        if text[i] != ";":
            return MALFORMED, {}
        i = skip(i + 1)
        if i >= n or text[i] == ";":
            continue
        name, i = token(i)
        i = skip(i)
        if name is None or text[i:i + 1] != "=":
            return MALFORMED, {}
        i = skip(i + 1)
        if text[i:i + 1] == '"':
            chars, i = [], i + 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 1
                chars.append(text[i])
                i += 1
            if i >= n:
                return MALFORMED, {}
            val: Optional[str] = "".join(chars)
            i += 1
        else:
            val, i = token(i)
            if val is None:
                return MALFORMED, {}
        params.setdefault(name.translate(_ASCII_LOWER), val)
        i = skip(i)
    return f"{kind}/{subtype}".translate(_ASCII_LOWER), params


def canonical_content_type(value: str) -> Tuple[str, bool]:
    """``(value to hand to the email package, malformed)``: the media type and every parameter
    the grammar reads, each value quoted (an empty ``boundary`` left out), or MALFORMED_TYPE
    for a malformed value."""
    kind, params = media_type(value)
    if kind is None or kind == MALFORMED:
        return MALFORMED_TYPE, True
    pieces = [kind]
    for name, val in params.items():
        if name == "boundary" and not val:
            continue  # an empty boundary is no boundary (§4.3.2); the email package agrees then
        quoted = val.replace("\\", "\\\\").replace('"', '\\"')
        pieces.append(f'{name}="{quoted}"')
    return "; ".join(pieces), False


def base64_body(body: bytes) -> Tuple[bytes, bool]:
    """``(octets, malformed)`` of a base64 body (§4.3.2, RFC 2045 §6.8). Octets other than
    the base64 alphabet and ``=`` are skipped, and decoding stops at the first ``=``. Each
    group of four alphabet characters gives three octets; a final group of two or three gives
    one or two (unused bits ignored) and a final single character gives none. The body is
    well formed only when, with CR, LF, space and tab removed, it is complete groups of four
    with padding only at the end of the last group."""
    compact = body.translate(None, b"\r\n \t")
    malformed = _BASE64_PAYLOAD.fullmatch(compact) is None
    stop = body.find(b"=")
    letters = (body if stop < 0 else body[:stop]).translate(None, _NOT_BASE64)
    whole = len(letters) // 4 * 4
    octets = binascii.a2b_base64(letters[:whole]) if whole else b""
    rest = letters[whole:]
    if len(rest) >= 2:
        octets += binascii.a2b_base64(rest + b"=" * (4 - len(rest)))
    return octets, malformed
