"""Header text helpers shared by threading, dates and normalisation."""

from __future__ import annotations

import re

from .charsets import decode_windows_1252

_FOLD = re.compile(r"\r?\n(?=[ \t])")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
_ESCAPED_RUN = re.compile(r"[\udc80-\udcff]+")


def unfold(value: str) -> str:
    """Remove a line break that is followed by whitespace (RFC 5322 §2.2.3)."""
    return _FOLD.sub("", value)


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
