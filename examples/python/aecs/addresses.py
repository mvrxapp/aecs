"""Address fields (AECS-1 §4.2): entries, mailboxes and display names.

One pass over the field value, so the work is linear in its length. Structure is read before
any encoded word is decoded: decoded text never supplies a delimiter, and an addr-spec is
never decoded. The reading is the same as specs/conformance/verify.py.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from .headers import WHITE_SPACE, decode_words, unfold

Address = Dict[str, Optional[str]]
Entry = List[Tuple[str, str]]  # (character, context) pairs

_WS_OR_CONTROL = re.compile("[" + "".join(re.escape(ch) for ch in WHITE_SPACE) + "\x00-\x1f\x7f-\x9f]")


def address_entries(value: str) -> List[Entry]:
    """Split an address field into entries.

    Each entry is a list of ``(character, context)`` pairs, context being ``"top"``,
    ``"quoted"``, ``"comment"`` or ``"angle"``. At the top level a comma or a ``;`` ends the
    entry, and a ``:`` discards the text before it in the entry (a group name). None of
    them counts inside a quoted string, a comment or angle brackets, and inside angle
    brackets only ``>`` is recognised.
    """
    entries: List[Entry] = []
    current: Entry = []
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


def entry_address(entry: Entry) -> Tuple[str, Optional[str]]:
    """``(addr-spec, display name or None)`` of one entry.

    The addr-spec is the text inside the entry's first ``<...>``, trimmed of White_Space.
    Without a closed ``<...>`` it is the entry with comments removed, trimmed; an unclosed
    ``<`` is then ordinary text. The display name is the text before the brackets with
    comments and quote marks removed, trimmed, encoded words decoded, and trimmed again.
    """
    for index, (ch, context) in enumerate(entry):
        if ch == "<" and context == "angle":
            inner: List[str] = []
            for later, later_context in entry[index + 1:]:
                if later_context != "angle":
                    break
                inner.append(later)
            if index + 1 + len(inner) >= len(entry):
                break  # unclosed: no closing ">" follows
            phrase = "".join(c for c, k in entry[:index] if k != "comment")
            name = decode_words(phrase.replace('"', "").strip(WHITE_SPACE))[0].strip(WHITE_SPACE)
            return "".join(inner).strip(WHITE_SPACE), name or None
    return "".join(c for c, k in entry if k != "comment").strip(WHITE_SPACE), None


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


def mailbox(entry: Entry) -> Optional[Address]:
    """The entry as an Address, or ``None`` when it is not a mailbox."""
    addr_spec, name = entry_address(entry)
    if not is_mailbox(addr_spec):
        return None
    return {"name": name, "email": addr_spec}


def address_list(value: Optional[str]) -> List[Address]:
    """Every mailbox in an address field, in order, groups flattened. Other entries are
    skipped (§4.2)."""
    if value is None:
        return []
    found = []
    for entry in address_entries(unfold(value)):
        address = mailbox(entry)
        if address is not None:
            found.append(address)
    return found
