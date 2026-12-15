"""Message-ID validity, extraction and the threadId algorithm (AECS-1 §5)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Iterable, List, Optional, Tuple

from .headers import WHITE_SPACE, remove_comments, unfold

_WS_CLASS = "".join(re.escape(ch) for ch in WHITE_SPACE)
_BRACKETED = re.compile(f"<([^<>{_WS_CLASS}]+)>")
_SPLIT = re.compile(f"[{_WS_CLASS},]+")
_WS_OR_CONTROL = re.compile(f"[{_WS_CLASS}\x00-\x1f\x7f-\x9f]")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")


def strip_id(raw: str) -> str:
    """Trim surrounding whitespace, then strip one optional pair of enclosing angle brackets."""
    value = raw.strip(WHITE_SPACE)
    if len(value) >= 2 and value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    return value


def valid_message_id(raw: Optional[str]) -> Optional[str]:
    """§5.1: the normalised ID when valid, else ``None``.

    Deliberately the minimal test only: no whitespace or control character, and exactly one
    ``@`` with a character on each side. §5.1 forbids the threadId result depending on any
    stricter grammar.
    """
    if not isinstance(raw, str) or not raw:
        return None
    value = strip_id(unfold(raw))
    if not value or _WS_OR_CONTROL.search(value) or value.count("@") != 1:
        return None
    left, right = value.split("@", 1)
    if not left or not right:
        return None
    return value


def extract_ids(value: Optional[str]) -> List[str]:
    """§5.2: every Message-ID in a ``References`` or ``In-Reply-To`` value, in order."""
    if not isinstance(value, str) or not value:
        return []
    text = remove_comments(unfold(value))
    found = _BRACKETED.findall(text)
    if found:
        return found
    return [piece for piece in _SPLIT.split(text)
            if piece and "<" not in piece and ">" not in piece]


def fallback_thread_id(from_email: Optional[str], subject: Optional[str],
                       date: Optional[str]) -> str:
    """§5.3 rule 4 with the §5.5 encoding. ``date`` is ``metadata.date`` (already UTC ISO).

    ``str.lower()`` is the full default case mapping, final sigma included.
    """
    parts = (
        (from_email or "").lower(),
        (subject or "").strip(WHITE_SPACE).lower(),
        date or "",
    )
    basis = ":".join(unicodedata.normalize("NFC", _LONE_SURROGATE.sub("\ufffd", part))
                     for part in parts)
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def thread_id(message_id: Optional[str], in_reply_to: Optional[str],
              references: Iterable[str], from_email: Optional[str],
              subject: Optional[str], date: Optional[str]) -> Tuple[str, str]:
    """§5.3. Returns ``(threadId, threadIdSource)``.

    ``references`` holds IDs already extracted per §5.2. ``in_reply_to`` and ``message_id``
    are whole header values, tested for validity as they stand. ``date`` is ``metadata.date``.
    """
    for reference in references or ():
        value = valid_message_id(reference)
        if value:
            return value, "references"
    value = valid_message_id(in_reply_to)
    if value:
        return value, "in-reply-to"
    value = valid_message_id(message_id)
    if value:
        return value, "message-id"
    return fallback_thread_id(from_email, subject, date), "fallback"


def synthetic_message_id(octets: bytes) -> str:
    """§4.1.1: ``generated-{first 32 hex of SHA-256(octets)}@aecs.local``."""
    return f"generated-{hashlib.sha256(octets).hexdigest()[:32]}@aecs.local"
