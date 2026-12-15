"""``normalize(raw) -> NormalizedEmail`` (AECS-1 §3, §4).

The function never raises for malformed input: whatever it cannot determine is left out or
``null``, and every fallback is recorded in ``processing.warnings``.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import re
from email import errors as email_errors
from email import policy
from email.header import decode_header, make_header
from email.message import Message
from email.parser import BytesParser
from email.utils import getaddresses
from typing import Any, Dict, List, Optional, Tuple

from . import __version__, charsets
from .content import DEFAULT_FOR_AI_LIMIT, clean_text, derive_for_ai, is_forward
from .dates import format_instant, now_instant, parse_date
from .headers import fix_surrogates, unfold
from .htmltext import html_to_text
from .threads import extract_ids, synthetic_message_id, thread_id, valid_message_id

SPEC_VERSION = "1.2"
PRODUCER = {"name": "aecs-python-example", "version": __version__}
SINGLE_INSTANCE = ("from", "sender", "reply-to", "to", "cc", "bcc", "subject", "date",
                   "message-id", "in-reply-to", "references")
MAX_DEPTH = 64  # MIME nesting deeper than this is treated as malformed
INTERNAL_ERROR = "x_aecspy_internal-error"

JSON = Dict[str, Any]


class _Warnings(list):
    def add(self, warning: str) -> None:
        if warning not in self:
            self.append(warning)


# --- entry point -----------------------------------------------------------------------

def normalize(raw: Any, *, received_at: Optional[str] = None,
              for_ai_limit: int = DEFAULT_FOR_AI_LIMIT,
              max_body_bytes: Optional[int] = None,
              processed_at: Optional[str] = None) -> JSON:
    """Normalise one RFC 5322 message given as octets.

    ``received_at`` is the transport's receipt time (§6.2) as a §6 instant or epoch
    seconds; it is never derived from ``Date``. ``max_body_bytes`` stops reading the message
    at that many octets (``body-truncated``); ``rawFull`` and the synthetic ID still cover
    every octet.
    """
    octets = _as_bytes(raw)
    warnings = _Warnings()
    try:
        email = _normalize(octets, warnings, received_at, for_ai_limit, max_body_bytes,
                           processed_at)
    except Exception:  # noqa: BLE001 - the contract is a best-effort object, never an exception
        warnings.add("malformed-mime")
        warnings.add(INTERNAL_ERROR)
        email = _minimal(octets, warnings, processed_at)
    return _scrub(email)


def _as_bytes(raw: Any) -> bytes:
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw)
    if isinstance(raw, str):
        return raw.encode("utf-8", errors="surrogateescape")
    return b""


def _raw_full(octets: bytes) -> Tuple[str, str]:
    try:
        return octets.decode("utf-8"), "utf8"
    except UnicodeDecodeError:
        return base64.b64encode(octets).decode("ascii"), "base64"


def _processing(warnings: List[str], processed_at: Optional[str], **extra: Any) -> JSON:
    return {
        "processedAt": processed_at or now_instant(),
        "specVersion": SPEC_VERSION,
        "producer": dict(PRODUCER),
        **extra,
        "warnings": list(warnings),
    }


def _minimal(octets: bytes, warnings: _Warnings, processed_at: Optional[str]) -> JSON:
    """The smallest conformant object, built without the email package."""
    headers = _scan_headers(octets)
    first = {}
    for name, value in headers:
        first.setdefault(name.lower(), value)
    own = valid_message_id(first.get("message-id"))
    message_id = own or synthetic_message_id(octets)
    if not own:
        warnings.add("message-id-synthesized")
    date, timestamp = parse_date(first.get("date"))
    if first.get("date") is not None and date is None:
        warnings.add("date-unparseable")
    subject = from_address = None
    try:
        if first.get("subject") is not None:
            subject = str(make_header(decode_header(first["subject"])))
        found = [_address(_decode_words(name), addr)
                 for name, addr in getaddresses([first.get("from") or ""])]
        from_address = next((item for item in found if item), None)
    except Exception:  # noqa: BLE001
        pass
    references = extract_ids(first.get("references"))
    tid, source = thread_id(own, first.get("in-reply-to"), references,
                            from_address["email"] if from_address else None, subject, date)
    raw_full, encoding = _raw_full(octets)
    return {
        "messageId": message_id,
        "threadId": tid,
        "metadata": {"from": from_address, "subject": subject, "date": date, "timestamp": timestamp},
        "content": {"rawFull": raw_full, "rawFullEncoding": encoding},
        "thread": {"position": None, "inReplyTo": (extract_ids(first.get("in-reply-to")) or [None])[0],
                   "references": references, "threadIdSource": source},
        "processing": _processing(warnings, processed_at),
    }


def _scan_headers(octets: bytes) -> List[Tuple[str, str]]:
    head = re.split(rb"\r?\n\r?\n", octets, maxsplit=1)[0]
    text, _ = fix_surrogates(unfold(head.decode("ascii", errors="surrogateescape")))
    headers = []
    for line in re.split(r"\r?\n", text):
        name, colon, value = line.partition(":")
        if colon and name and not name[0].isspace():
            headers.append((name.strip(), value.strip()))
    return headers


# --- headers ---------------------------------------------------------------------------

def _first_raw(message: Message, name: str) -> Optional[str]:
    for key, value in message.raw_items():
        if key.lower() == name:
            text, _ = fix_surrogates(str(value))
            return text
    return None


def _decoded(message: Message, name: str, warnings: _Warnings) -> Optional[str]:
    raw = _first_raw(message, name)
    if raw is None:
        return None
    try:
        value = str(message[name])
    except Exception:  # noqa: BLE001
        try:
            value = str(make_header(decode_header(unfold(raw))))
        except Exception:  # noqa: BLE001
            value = unfold(raw)
    text, fallback = fix_surrogates(value)
    if fallback:
        warnings.add("charset-fallback")
    return re.sub(r"\r?\n", "", text)


def _decode_words(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001
        return value


def _address(display: Optional[str], addr_spec: Optional[str]) -> Optional[JSON]:
    email, _ = fix_surrogates((addr_spec or "").strip())
    if not email:
        return None
    name, _ = fix_surrogates((display or "").strip())
    return {"name": name or None, "email": email}


def _addresses(message: Message, name: str) -> List[JSON]:
    raw = _first_raw(message, name)
    if raw is None:
        return []
    found: List[JSON] = []
    try:
        header = message[name]
        for item in header.addresses:  # groups are flattened by the header registry
            address = _address(item.display_name, item.addr_spec)
            if address:
                found.append(address)
        if found or not raw.strip():
            return found
    except Exception:  # noqa: BLE001
        found = []
    for display, addr in getaddresses([unfold(raw)]):
        address = _address(_decode_words(display), addr)
        if address:
            found.append(address)
    return found


def _auto_submitted(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return value.split(";", 1)[0].strip().lower() or None


def _list_id(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    match = re.search(r"<([^<>]*)>", value)
    return match.group(1).strip() or None if match else None


# --- MIME walk (§4.3.2) -------------------------------------------------------------------

class _Body:
    def __init__(self) -> None:
        self.leaves: List[Tuple[str, str]] = []  # ("plain" | "html", decoded text)
        self.html: Optional[str] = None  # first selected text/html leaf
        self.alternative_html: Optional[str] = None
        self.alternative_plain: Optional[str] = None
        self.attachments: List[Message] = []


def _content_type(part: Message) -> str:
    try:
        return part.get_content_type().lower()
    except Exception:  # noqa: BLE001
        return "application/octet-stream"


def _filename(part: Message) -> str:
    try:
        name = part.get_filename()
    except Exception:  # noqa: BLE001
        name = None
    if not name:
        return ""
    text, _ = fix_surrogates(str(name))
    return text


def _disposition(part: Message) -> Optional[str]:
    try:
        return part.get_content_disposition()
    except Exception:  # noqa: BLE001
        return None


def _is_text_leaf(part: Message, ctype: str) -> bool:
    return (ctype in ("text/plain", "text/html") and _disposition(part) != "attachment"
            and not _filename(part))


def _children(part: Message) -> List[Message]:
    try:
        payload = part.get_payload()
    except Exception:  # noqa: BLE001
        return []
    return [child for child in payload if isinstance(child, Message)] if isinstance(payload, list) else []


def _decode_leaf(part: Message, warnings: _Warnings) -> str:
    try:
        octets = part.get_payload(decode=True) or b""
    except Exception:  # noqa: BLE001
        warnings.add("malformed-mime")
        octets = b""
    if not isinstance(octets, bytes):
        octets = b""
    try:
        label = part.get_content_charset()
    except Exception:  # noqa: BLE001
        label = None
    text, fallback = charsets.decode(octets, label)
    if fallback:
        warnings.add("charset-fallback")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if _content_type(part) == "text/plain":
        try:
            flowed = (part.get_param("format") or "").lower() == "flowed"
            delsp = (part.get_param("delsp") or "").lower() == "yes"
        except Exception:  # noqa: BLE001
            flowed = delsp = False
        if flowed:
            text = unflow(text, delsp)
    return text


def unflow(text: str, delsp: bool = False) -> str:
    """Undo RFC 3676 ``format=flowed``: join soft line breaks, keep quote depth."""
    out: List[str] = []
    pending: Optional[Tuple[int, str]] = None
    for line in text.split("\n"):
        depth = len(line) - len(line.lstrip(">"))
        body = line[depth:]
        if body.startswith(" "):
            body = body[1:]  # space-stuffing
        soft = body.endswith(" ") and body != "-- "
        if soft and delsp:
            body = body[:-1]
        if pending is not None and pending[0] == depth:
            body = pending[1] + body
        elif pending is not None:
            out.append(_quote(pending[0], pending[1]))
        pending = None
        if soft:
            pending = (depth, body)
        else:
            out.append(_quote(depth, body))
    if pending is not None:
        out.append(_quote(pending[0], pending[1]))
    return "\n".join(out)


def _quote(depth: int, body: str) -> str:
    return ">" * depth + (" " if depth and body else "") + body if depth else body


def _contains_text(part: Message, subtype: str, depth: int, warnings: _Warnings) -> bool:
    if depth > MAX_DEPTH:
        return False
    ctype = _content_type(part)
    if ctype.startswith("message/"):
        return False
    if ctype.startswith("multipart/"):
        return any(_contains_text(child, subtype, depth + 1, warnings) for child in _children(part))
    if ctype != f"text/{subtype}" or not _is_text_leaf(part, ctype):
        return False
    return subtype == "html" or bool(_decode_leaf(part, _Warnings()).strip())


def _walk(part: Message, body: _Body, warnings: _Warnings, depth: int = 0,
          selected: bool = True) -> None:
    ctype = _content_type(part)
    if depth > MAX_DEPTH:
        warnings.add("malformed-mime")
        body.attachments.append(part)
        return
    if ctype.startswith("message/"):
        body.attachments.append(part)  # not descended into
        return
    if ctype.startswith("multipart/"):
        children = _children(part)
        if not part.is_multipart() or not children:
            warnings.add("malformed-mime")
            body.attachments.append(part)
            return
        subtype = ctype.split("/", 1)[1]
        if not selected:
            for child in children:
                _walk(child, body, warnings, depth + 1, selected=False)
        elif subtype == "alternative":
            chosen = next((child for child in children
                           if _contains_text(child, "plain", depth + 1, warnings)), None)
            if chosen is None:
                chosen = next((child for child in children
                               if _contains_text(child, "html", depth + 1, warnings)), None)
            for child in children:
                _walk(child, body, warnings, depth + 1, selected=child is chosen)
        elif subtype == "signed":
            _walk(children[0], body, warnings, depth + 1)  # the signature part is not an attachment
        elif subtype == "encrypted":
            body.attachments.append(part)
        else:
            for child in children:
                _walk(child, body, warnings, depth + 1)
        return
    if _is_text_leaf(part, ctype):
        text = _decode_leaf(part, warnings)
        if selected:
            kind = ctype.split("/", 1)[1]
            body.leaves.append((kind, text))
            if kind == "html" and body.html is None:
                body.html = text
        elif ctype == "text/html" and body.alternative_html is None:
            body.alternative_html = text
        elif ctype == "text/plain" and body.alternative_plain is None:
            body.alternative_plain = text
        return
    body.attachments.append(part)


def _collect_defects(message: Message, warnings: _Warnings) -> None:
    try:
        parts = list(message.walk())
    except Exception:  # noqa: BLE001
        warnings.add("malformed-mime")
        return
    for part in parts:
        for defect in getattr(part, "defects", []):
            if not isinstance(defect, email_errors.HeaderDefect):
                warnings.add("malformed-mime")
                return


def _part_size(part: Message) -> int:
    ctype = _content_type(part)
    try:
        if not ctype.startswith(("multipart/", "message/")):
            payload = part.get_payload(decode=True)
            return len(payload) if isinstance(payload, bytes) else 0
        # Containers keep their serialised body: approximately the octets received.
        serialised = part.as_bytes(policy=policy.default.clone(linesep="\r\n"))
        return len(re.split(rb"\r\n\r\n", serialised, maxsplit=1)[-1])
    except Exception:  # noqa: BLE001
        return 0


def _attachment(part: Message, message_id: str, index: int) -> JSON:
    try:
        raw_cid = part.get("content-id")
    except Exception:  # noqa: BLE001
        raw_cid = None
    cid = None
    if raw_cid is not None:
        text, _ = fix_surrogates(unfold(str(raw_cid)).strip())
        if text.startswith("<") and text.endswith(">"):
            text = text[1:-1].strip()
        cid = text or None
    return {
        "id": f"{message_id}:{index}",
        "filename": _filename(part),
        "contentType": _content_type(part) or "application/octet-stream",
        "size": _part_size(part),
        "cid": cid,
    }


def _visible_words(text: str) -> List[str]:
    return re.findall(r"\w+", text.lower())[:5000]


def _mismatch(plain: str, html_text: str) -> bool:
    a, b = _visible_words(plain), _visible_words(html_text)
    if not a or not b:
        return bool(a) != bool(b)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).quick_ratio() < 0.6


# --- assembly --------------------------------------------------------------------------

def _normalize(octets: bytes, warnings: _Warnings, received_at: Any, for_ai_limit: int,
               max_body_bytes: Optional[int], processed_at: Optional[str]) -> JSON:
    raw_full, raw_full_encoding = _raw_full(octets)
    source = octets
    if max_body_bytes is not None and 0 <= max_body_bytes < len(octets):
        source = octets[:max_body_bytes]
        warnings.add("body-truncated")
    message = BytesParser(policy=policy.default).parsebytes(source)

    names = [key.lower() for key, _ in message.raw_items()]
    if any(names.count(name) > 1 for name in SINGLE_INSTANCE):
        warnings.add("duplicate-header")

    own_id = valid_message_id(_first_raw(message, "message-id"))
    message_id = own_id or synthetic_message_id(octets)
    if not own_id:
        warnings.add("message-id-synthesized")

    raw_date = _first_raw(message, "date")
    date, timestamp = parse_date(raw_date)
    if raw_date is not None and date is None:
        warnings.add("date-unparseable")

    from_list = _addresses(message, "from")
    sender = _addresses(message, "sender")
    subject = _decoded(message, "subject", warnings)
    raw_in_reply_to = _first_raw(message, "in-reply-to")
    references = extract_ids(_first_raw(message, "references"))
    in_reply_to_ids = extract_ids(raw_in_reply_to)
    tid, source_rule = thread_id(own_id, raw_in_reply_to, references,
                                 from_list[0]["email"] if from_list else None, subject, date)

    _collect_defects(message, warnings)
    body = _Body()
    _walk(message, body, warnings)

    text: Optional[str] = None
    text_source: Optional[str] = None
    hidden = False
    if body.leaves:
        rendered = []
        for kind, value in body.leaves:
            if kind == "html":
                value, found = html_to_text(value)
                hidden = hidden or found
            rendered.append(value)
        text = "\n\n".join(rendered)
        text_source = "text/html" if any(kind == "html" for kind, _ in body.leaves) else "text/plain"
    else:
        warnings.add("opaque-body")

    html = body.html if body.html is not None else (
        body.alternative_html if text_source == "text/plain" else None)
    if text_source == "text/plain" and body.alternative_html is not None:
        alternative_text, found = html_to_text(body.alternative_html)
        hidden = hidden or found
        if _mismatch(text or "", alternative_text):
            warnings.add("alternative-mismatch")
    elif text_source == "text/html" and body.alternative_plain is not None:
        if _mismatch(body.alternative_plain, text or ""):
            warnings.add("alternative-mismatch")
    if hidden:
        warnings.add("hidden-content")

    cleaned = clean_text(text)
    for_ai, truncated = derive_for_ai(cleaned.clean, cleaned.lines or None, for_ai_limit)
    if cleaned.fallback:
        for_ai, truncated = derive_for_ai(cleaned.clean, None, for_ai_limit)

    attachments = [_attachment(part, message_id, index)
                   for index, part in enumerate(body.attachments)]

    signals: JSON = {
        "isReply": bool(in_reply_to_ids) or bool(references),
        "hasListUnsubscribe": _first_raw(message, "list-unsubscribe") is not None,
    }
    forward = is_forward(cleaned)
    if forward is not None:
        signals["isForward"] = forward

    return {
        "messageId": message_id,
        "threadId": tid,
        "metadata": {
            "from": from_list[0] if from_list else None,
            "sender": sender[0] if sender else None,
            "replyTo": _addresses(message, "reply-to"),
            "to": _addresses(message, "to"),
            "cc": _addresses(message, "cc"),
            "bcc": _addresses(message, "bcc"),
            "subject": subject,
            "date": date,
            "timestamp": timestamp,
            "receivedAt": _instant(received_at),
            "autoSubmitted": _auto_submitted(_decoded(message, "auto-submitted", warnings)),
            "listId": _list_id(_decoded(message, "list-id", warnings)),
        },
        "content": {
            "rawFull": raw_full,
            "rawFullEncoding": raw_full_encoding,
            "html": html,
            "text": text,
            "clean": cleaned.clean,
            "forAI": for_ai,
            "segments": cleaned.segments,
        },
        "thread": {
            "position": None,  # §4.4: only computable from the whole thread
            "inReplyTo": in_reply_to_ids[0] if in_reply_to_ids else None,
            "references": references,
            "threadIdSource": source_rule,
        },
        "attachments": attachments,
        "signals": signals,
        "security": {
            # A fact this producer computed itself over exactly the octets of rawFull.
            "sourceDigest": {"alg": "sha-256", "value": hashlib.sha256(octets).hexdigest()},
        },
        "processing": _processing(
            warnings, processed_at,
            textSource=text_source,
            cleanFallback=cleaned.fallback,
            forAITruncated=truncated,
        ),
    }


def _instant(value: Any) -> Optional[str]:
    """A transport-supplied receipt time as a §6 instant, or ``None``."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return format_instant(value)
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        return value
    if isinstance(value, str):
        return parse_date(value)[0]
    return None


def _scrub(value: Any) -> Any:
    """Replace any lone surrogate left in a string, so the object is valid JSON text."""
    if isinstance(value, str):
        return re.sub(r"[\ud800-\udfff]", "�", value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value
