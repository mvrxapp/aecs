"""Address fields (AECS-1 §4.2): entries, mailboxes and display names.

One pass over the field value, so the work is linear in its length. Structure is read before
any encoded word is decoded: decoded text never supplies a delimiter, and an addr-spec is
never decoded.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from .headers import WHITE_SPACE, decode_words, remove_comments, unfold

Address = Dict[str, Optional[str]]

_WS_OR_CONTROL = re.compile("[" + "".join(re.escape(ch) for ch in WHITE_SPACE) + "\x00-\x1f\x7f-\x9f]")


def split_entries(value: str) -> List[str]:
    """Split an address field into entries.

    Entries are split on commas outside quoted strings, comments and angle brackets. Group
    syntax (§4.2) is flattened: outside those, a ``:`` ends the group's display name, which
    is dropped, and a ``;`` ends the group.
    """
    entries: List[str] = []
    start = 0
    quoted = angle = in_group = escaped = False
    depth = 0  # comment nesting
    for index, ch in enumerate(value):
        if escaped:
            escaped = False
        elif ch == "\\" and (quoted or depth):
            escaped = True
        elif quoted:
            quoted = ch != '"'
        elif depth:
            depth += 1 if ch == "(" else -1 if ch == ")" else 0
        elif angle:
            angle = ch != ">"
        elif ch == '"':
            quoted = True
        elif ch == "(":
            depth = 1
        elif ch == "<":
            angle = True
        elif ch == ",":
            entries.append(value[start:index])
            start = index + 1
        elif ch == ":" and not in_group:
            in_group = True
            start = index + 1
        elif ch == ";" and in_group:
            entries.append(value[start:index])
            in_group = False
            start = index + 1
    entries.append(value[start:])
    return entries


def _angle(entry: str) -> Optional[Tuple[int, int]]:
    """Start and end of the first ``<...>`` outside quoted strings and comments."""
    quoted = escaped = False
    depth = 0
    for index, ch in enumerate(entry):
        if escaped:
            escaped = False
        elif ch == "\\" and (quoted or depth):
            escaped = True
        elif quoted:
            quoted = ch != '"'
        elif depth:
            depth += 1 if ch == "(" else -1 if ch == ")" else 0
        elif ch == '"':
            quoted = True
        elif ch == "(":
            depth = 1
        elif ch == "<":
            close = entry.find(">", index + 1)
            return index, close if close >= 0 else len(entry)
    return None


def is_mailbox(addr_spec: str) -> bool:
    """No whitespace or control character, and an ``@`` with a character on each side."""
    if not addr_spec or _WS_OR_CONTROL.search(addr_spec):
        return False
    at = addr_spec.find("@", 1)
    while at >= 0:
        if at < len(addr_spec) - 1:
            return True
        at = addr_spec.find("@", at + 1)
    return False


def _unquote(text: str) -> str:
    """Remove the quotes and backslash escapes of quoted strings."""
    out: List[str] = []
    quoted = escaped = False
    for ch in text:
        if escaped:
            out.append(ch)
            escaped = False
        elif ch == "\\" and quoted:
            escaped = True
        elif ch == '"':
            quoted = not quoted
        else:
            out.append(ch)
    return "".join(out)


def _display_name(text: str) -> Optional[str]:
    name = _unquote(remove_comments(text)).strip(WHITE_SPACE)
    if not name:
        return None
    name, _ = decode_words(name)
    return name.strip(WHITE_SPACE) or None


def mailbox(entry: str) -> Optional[Address]:
    """The entry as an Address, or ``None`` when it is not a mailbox.

    The addr-spec is the text inside the entry's ``<...>``, otherwise the entry with comments
    removed, trimmed.
    """
    found = _angle(entry)
    if found is not None:
        start, end = found
        addr_spec = entry[start + 1:end]
        name = _display_name(entry[:start])
    else:
        addr_spec = remove_comments(entry).strip(WHITE_SPACE)
        name = None
    if not is_mailbox(addr_spec):
        return None
    return {"name": name, "email": addr_spec}


def address_list(value: Optional[str]) -> List[Address]:
    """Every mailbox in an address field, in order, groups flattened. Other entries are
    skipped (§4.2)."""
    if value is None:
        return []
    found = []
    for entry in split_entries(unfold(value)):
        address = mailbox(entry)
        if address is not None:
            found.append(address)
    return found
