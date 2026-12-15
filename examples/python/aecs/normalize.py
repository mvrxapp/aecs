"""``normalize(raw) -> NormalizedEmail`` (AECS-1 §3, §4).

Whatever the function cannot determine is left out or ``null``, and every fallback is
recorded in ``processing.warnings``. It raises only :class:`HeaderLimitError`, when the
message's own header section is past its limits: §4.3.2 requires failing rather than deriving
identifiers from a truncated header section.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import re
from email import errors as email_errors
from email.message import Message
from email.parser import BytesParser
from typing import Any, Dict, List, Optional, Tuple

from . import __version__, charsets, mimescan
from .addresses import addresses
from .content import DEFAULT_FOR_AI_LIMIT, clean_text, derive_for_ai, is_forward
from .dates import format_instant, now_instant, parse_date
from .headers import (WHITE_SPACE, HeaderLimitError, decode_words, first_fields, fix_surrogates,
                      header_fields, scan_header_section, unfold)
from .htmltext import render_html
from .mediatype import (MALFORMED, MALFORMED_FIELD, MALFORMED_TYPE, base64_body,
                        canonical_content_type, media_type)
from .threads import extract_ids, synthetic_message_id, thread_id, valid_message_id

SPEC_VERSION = "1.2"
PRODUCER = {"name": "aecs-python-example", "version": __version__}
SINGLE_INSTANCE = mimescan.SINGLE_INSTANCE
MAX_DEPTH = mimescan.MAX_DEPTH  # mimescan cuts deeper nesting before the walk sees it
INTERNAL_ERROR = "x_aecspy_internal-error"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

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
    seconds; it is never derived from ``Date``. ``max_body_bytes`` stops reading the body
    after that many octets past the header section (``body-truncated``); the header section
    is always read whole, and ``rawFull`` and the synthetic ID still cover every octet.

    Raises :class:`HeaderLimitError` when the header section passes
    ``headers.MAX_HEADER_BYTES`` or ``headers.MAX_HEADER_FIELDS`` (§4.3.2).
    """
    octets = _as_bytes(raw)
    warnings = _Warnings()
    try:
        email = _normalize(octets, warnings, received_at, for_ai_limit, max_body_bytes,
                           processed_at)
    except HeaderLimitError:
        raise
    except Exception:  # noqa: BLE001 - past the header limits, a best-effort object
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
    """§4.3: a JSON string only for valid UTF-8 with no 0x00 octet, else base64."""
    if b"\x00" not in octets:
        try:
            return octets.decode("utf-8"), "utf8"
        except UnicodeDecodeError:
            pass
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
    fields, _, _ = header_fields(octets)
    first = first_fields(fields)
    if any(fallback for _, _, fallback in fields):
        warnings.add("charset-fallback")
    own = valid_message_id(first.get("message-id"))
    message_id = own or synthetic_message_id(octets)
    if not own:
        warnings.add("message-id-synthesized")
    date, timestamp = parse_date(first.get("date"))
    if first.get("date") is not None and date is None:
        warnings.add("date-unparseable")
    subject = from_address = None
    try:
        subject = _subject(first.get("subject"), warnings)
        found = _addresses(first.get("from"), warnings, 1)
        from_address = found[0] if found else None
    except Exception:  # noqa: BLE001
        pass
    references = extract_ids(first.get("references"))
    # The raw header value, not ``own``: thread_id strips the brackets itself, exactly once.
    tid, source = thread_id(first.get("message-id"), first.get("in-reply-to"), references,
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


# --- headers (§4.2) ---------------------------------------------------------------------
#
# Header fields come from headers.header_fields, read from the octets: each field decoded on
# its own and unfolded. Structure is parsed before encoded words are decoded.

def _subject(value: Optional[str], warnings: _Warnings) -> Optional[str]:
    if value is None:
        return None
    text, fallback = decode_words(value.strip(WHITE_SPACE))
    if fallback:
        warnings.add("charset-fallback")
    return text


def _addresses(value: Optional[str], warnings: _Warnings, limit: Optional[int] = None) -> List[JSON]:
    """The mailboxes of an address field; a display name that needed a charset fallback adds
    ``charset-fallback`` (§4.2). From reaches the object only as its first mailbox."""
    found, fallback = addresses(value, limit)
    if fallback:
        warnings.add("charset-fallback")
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
    def __init__(self, cut: frozenset = frozenset()) -> None:
        self.cut = cut  # boundaries of multiparts that a limit closed early (mimescan)
        self.leaves: List[Tuple[str, str]] = []  # ("plain" | "html", decoded text)
        self.html: Optional[str] = None  # first selected text/html leaf
        self.alternative_html: Optional[str] = None
        self.alternative_plain: Optional[str] = None
        self.attachments: List[Message] = []


def _cached(part: Message, key: str, compute):
    """Parameter parsing is linear in the field, so each value is computed once per part."""
    cache = part.__dict__.setdefault("_aecs_cache", {})
    if key not in cache:
        cache[key] = compute()
    return cache[key]


def _type_and_params(part: Message) -> Tuple[Optional[str], Dict[str, str]]:
    """The part's Content-Type read by the §4.3.2 grammar (mediatype.media_type): ``(None,
    {})`` when absent, ``(MALFORMED, {})`` when malformed. The header sections handed to the
    email package carry the grammar's reading already (``mimescan.rebuild_header``)."""
    def compute() -> Tuple[Optional[str], Dict[str, str]]:
        try:
            if part.get(MALFORMED_FIELD) is not None:
                return MALFORMED, {}
            value = part.get("content-type")
            return media_type(None if value is None else str(value))
        except Exception:  # noqa: BLE001
            return MALFORMED, {}
    return _cached(part, "params", compute)


def _content_type(part: Message) -> str:
    """The media type; a malformed Content-Type is an opaque ``application/octet-stream``."""
    kind, _ = _type_and_params(part)
    if kind is None:
        return part.get_default_type()
    return MALFORMED_TYPE if kind == MALFORMED else kind


def _params(part: Message) -> Dict[str, str]:
    return _type_and_params(part)[1]


def _filename(part: Message) -> str:
    def compute() -> str:
        try:
            name = part.get_filename()
        except Exception:  # noqa: BLE001
            name = None
        if not name:
            return ""
        text, _ = fix_surrogates(str(name))
        text, _ = decode_words(text)  # RFC 2047 inside the parameter, as senders write it
        return text
    return _cached(part, "filename", compute)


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
    octets, malformed = _payload(part)
    if malformed:
        warnings.add("malformed-mime")
    text, fallback = charsets.decode(octets, _params(part).get("charset"))
    if fallback:
        warnings.add("charset-fallback")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if _content_type(part) == "text/plain":
        flowed = _param(part, "format") == "flowed"
        delsp = _param(part, "delsp") == "yes"
        if flowed:
            text = unflow(text, delsp)
    return text


def _param(part: Message, name: str) -> str:
    return _params(part).get(name, "").strip(" \t").translate(_ASCII_LOWER)


def _payload(part: Message) -> Tuple[bytes, bool]:
    """``(octets, malformed)``: the decoded body of a leaf. base64 is decoded as §4.3.2 says
    (mediatype.base64_body); other transfer encodings by the email package."""
    try:
        encoding = str(part.get("content-transfer-encoding", "7bit"))
        if encoding.strip(WHITE_SPACE).translate(_ASCII_LOWER) == "base64":
            # The stored payload, not get_payload(decode=False): for a body with non-ASCII
            # octets that call returns text decoded with the part's charset, not the octets.
            raw = getattr(part, "_payload", None)
            if isinstance(raw, str):
                return base64_body(raw.encode("ascii", errors="surrogateescape"))
            return b"", True
        octets = part.get_payload(decode=True) or b""
        return (octets, False) if isinstance(octets, bytes) else (b"", False)
    except Exception:  # noqa: BLE001
        return b"", True


def unflow(text: str, delsp: bool = False) -> str:
    """Undo RFC 3676 ``format=flowed``: join soft line breaks, keep quote depth.

    A paragraph's pieces are collected in a list and joined once, so the work is linear.
    """
    out: List[str] = []
    pending_depth: Optional[int] = None
    pending: List[str] = []
    for line in text.split("\n"):
        depth = len(line) - len(line.lstrip(">"))
        body = line[depth:]
        if body.startswith(" "):
            body = body[1:]  # space-stuffing
        soft = body.endswith(" ") and body != "-- "
        if soft and delsp:
            body = body[:-1]
        if pending_depth is not None and pending_depth != depth:
            out.append(_quote(pending_depth, "".join(pending)))
            pending = []
        pending.append(body)
        pending_depth = depth
        if not soft:
            out.append(_quote(depth, "".join(pending)))
            pending = []
            pending_depth = None
    if pending_depth is not None:
        out.append(_quote(pending_depth, "".join(pending)))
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


def _bad_media_type(part: Message) -> bool:
    """Whether the part's Content-Type does not match the §4.3.2 grammar. The part is then
    neither a text leaf nor a multipart, and the structure is malformed, never guessed."""
    return _type_and_params(part)[0] == MALFORMED


def _walk(part: Message, body: _Body, warnings: _Warnings, depth: int = 0,
          selected: bool = True) -> None:
    ctype = _content_type(part)
    if _bad_media_type(part):
        warnings.add("malformed-mime")
    if depth > MAX_DEPTH:
        warnings.add("body-truncated")  # a depth limit dropped this part (§4.3.2)
        return
    if ctype.startswith("message/"):
        body.attachments.append(part)  # not descended into
        return
    if ctype.startswith("multipart/"):
        boundary = _params(part).get("boundary")
        if not boundary:
            # §4.3.2: no boundary, or an empty one, is malformed; the part is not descended
            # into (the email package would split an empty boundary at "--" lines).
            warnings.add("malformed-mime")
            body.attachments.append(part)
            return
        children = _children(part)
        if not children and _cut_short(part, body.cut):
            return  # a limit dropped every part of it: body-truncated is already recorded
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


def _cut_short(part: Message, cut: frozenset) -> bool:
    """A multipart that a limit closed before its first part (§4.3.2): truncated content,
    not malformed structure."""
    if not cut:
        return False
    try:
        boundary = part.get_boundary()
    except Exception:  # noqa: BLE001
        return False
    return boundary is not None and boundary.encode("utf-8", errors="surrogateescape") in cut


def _collect_defects(message: Message, warnings: _Warnings, cut: frozenset) -> None:
    try:
        parts = list(message.walk())
    except Exception:  # noqa: BLE001
        warnings.add("malformed-mime")
        return
    for part in parts:
        for defect in getattr(part, "defects", []):
            if isinstance(defect, email_errors.HeaderDefect):
                continue
            if isinstance(defect, (email_errors.StartBoundaryNotFoundDefect,
                                   email_errors.MultipartInvariantViolationDefect)) \
                    and _cut_short(part, cut):
                continue  # a limit closed it before its first part
            warnings.add("malformed-mime")
            return


def _part_size(part: Message) -> int:
    ctype = _content_type(part)
    try:
        if not ctype.startswith(("multipart/", "message/")):
            return len(_payload(part)[0])
        payload = part.get_payload()
        if isinstance(payload, str):
            # A container the email package did not split (a multipart with no boundary, which
            # is not descended into): its body as received.
            return len(payload.encode("ascii", errors="surrogateescape"))
        # Containers keep their serialised body: approximately the octets received.
        serialised = part.as_bytes(policy=mimescan.POLICY.clone(linesep="\r\n"))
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


_FIELD_NAME = re.compile(rb"[\x21-\x39\x3b-\x7e]+")


def _parser_header(octets: bytes) -> bytes:
    """The message's header section rebuilt for the email package, one unfolded field a line.

    §4.2 skips a line that is neither a field nor a continuation, ends a line only at LF,
    and trims the field name; the email package would end the header section at such a
    line, at a bare CR or at a name with a space before its colon, and read the header
    lines that follow as body. A field whose trimmed name the email package cannot read
    has no MIME meaning and is left out. The first Content-Type is written in the form
    ``mediatype.canonical_content_type`` gives (see ``mimescan.rebuild_header``).
    """
    fields, _, _, _ = scan_header_section(octets)
    lines = []
    seen_type = False
    for name, value in fields:
        raw_name = name.encode("latin-1")
        if not _FIELD_NAME.fullmatch(raw_name) or name == MALFORMED_FIELD:
            continue
        if name == "content-type":
            if seen_type:
                continue  # the first occurrence counts (§4.2)
            seen_type = True
            text, malformed = canonical_content_type(charsets.decode(value, None)[0])
            if malformed:
                lines.append(MALFORMED_FIELD.encode("ascii") + b": 1\n")
            value = text.encode("utf-8", errors="surrogateescape")
        lines.append(raw_name + b":" + value.replace(b"\r", b" ") + b"\n")
    lines.append(b"\n")
    return b"".join(lines)


# --- assembly --------------------------------------------------------------------------

def _normalize(octets: bytes, warnings: _Warnings, received_at: Any, for_ai_limit: int,
               max_body_bytes: Optional[int], processed_at: Optional[str]) -> JSON:
    raw_full, raw_full_encoding = _raw_full(octets)
    # The header section is bounded first, in linear time; past a limit this raises.
    fields, body_start, skipped_line = header_fields(octets)
    if skipped_line:
        warnings.add("malformed-mime")
    first = first_fields(fields)
    if any(fallback for _, _, fallback in fields):
        warnings.add("charset-fallback")
    seen = set()
    for name, _, _ in fields:
        if name in SINGLE_INSTANCE and name in seen:
            warnings.add("duplicate-header")
        seen.add(name)
    # The MIME walk reads the header section as §4.2 does, not as the email package would.
    header = _parser_header(octets)
    source = header + octets[body_start:]
    # MIME part count, nesting and part header sections are bounded before the email
    # package parses anything; content past a limit is dropped (body-truncated).
    limit = None if max_body_bytes is None else len(header) + max(0, int(max_body_bytes))
    shape = mimescan.scan(source, limit)
    if shape.truncated:
        warnings.add("body-truncated")
    if shape.duplicate:
        warnings.add("duplicate-header")
    if shape.skipped or shape.unclosed:
        warnings.add("malformed-mime")
    if shape.fallback:
        warnings.add("charset-fallback")
    message = BytesParser(policy=mimescan.POLICY).parsebytes(shape.source(source))

    own_id = valid_message_id(first.get("message-id"))
    message_id = own_id or synthetic_message_id(octets)
    if not own_id:
        warnings.add("message-id-synthesized")

    raw_date = first.get("date")
    date, timestamp = parse_date(raw_date)
    if raw_date is not None and date is None:
        warnings.add("date-unparseable")

    from_list = _addresses(first.get("from"), warnings, 1)
    sender = _addresses(first.get("sender"), warnings, 1)
    subject = _subject(first.get("subject"), warnings)
    raw_in_reply_to = first.get("in-reply-to")
    references = extract_ids(first.get("references"))
    in_reply_to_ids = extract_ids(raw_in_reply_to)
    # The raw header value, not ``own_id``: thread_id strips the brackets itself, exactly once.
    tid, source_rule = thread_id(first.get("message-id"), raw_in_reply_to, references,
                                 from_list[0]["email"] if from_list else None, subject, date)

    _collect_defects(message, warnings, shape.closed)
    body = _Body(shape.closed)
    _walk(message, body, warnings)

    text: Optional[str] = None
    text_source: Optional[str] = None
    hidden = False
    def html_text(markup: str, selected: bool = True) -> Tuple[str, bool]:
        result = render_html(markup)
        if result.truncated and selected:
            warnings.add("body-truncated")  # the open-element limit stopped the rendering
        if result.failed:
            warnings.add(INTERNAL_ERROR)
        return result.text, result.hidden

    if body.leaves:
        rendered = []
        for kind, value in body.leaves:
            if kind == "html":
                value, found = html_text(value)
                hidden = hidden or found
            rendered.append(value)
        text = "\n\n".join(rendered)
        text_source = "text/html" if any(kind == "html" for kind, _ in body.leaves) else "text/plain"
    else:
        warnings.add("opaque-body")

    html = body.html if body.html is not None else (
        body.alternative_html if text_source == "text/plain" else None)
    if text_source == "text/plain" and body.alternative_html is not None:
        alternative_text, found = html_text(body.alternative_html, False)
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
        "hasListUnsubscribe": "list-unsubscribe" in first,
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
            "replyTo": _addresses(first.get("reply-to"), warnings),
            "to": _addresses(first.get("to"), warnings),
            "cc": _addresses(first.get("cc"), warnings),
            "bcc": _addresses(first.get("bcc"), warnings),
            "subject": subject,
            "date": date,
            "timestamp": timestamp,
            "receivedAt": _instant(received_at),
            "autoSubmitted": _auto_submitted(first.get("auto-submitted")),
            "listId": _list_id(first.get("list-id")),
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
