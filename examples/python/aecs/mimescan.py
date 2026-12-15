"""Bounds on MIME structure, checked before the email package sees the message (§4.3.2).

``scan`` reads the message once, the way the email package's parser splits it: lines end at
CRLF, CR or LF, and a delimiter line of any open multipart ends the current part. A part's
own header section is read by the §4.2 rules instead (lines end at LF, a line that is neither a
field nor a continuation is skipped) and rebuilt, one unfolded and decoded field a line, so
that the email package reads the fields §4.2 reads. An embedded message's header section is
part of an attachment and is read as the email package reads it. It counts parts
and embedded messages, measures nesting and bounds every part header section, and finds where
the message must be cut so the email package never sees more than ``MAX_PARTS`` parts,
``MAX_DEPTH`` levels of nesting or a part header section past its limits. Work is linear in
the message size times ``MAX_DEPTH``.

A cut drops whole parts from the first one past a limit, then closes every open multipart
with its close delimiter, so the shortened structure is well formed and the email package
reports no defect that the cut caused. The message's own header section is never cut: it is
bounded by ``headers.header_fields``, which fails instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from email.message import Message
from email.policy import Compat32
from typing import Callable, List, Optional, Tuple

from .charsets import decode as decode_charset
from .headers import MAX_HEADER_BYTES, MAX_HEADER_FIELDS, fix_surrogates, unfold
from .mediatype import MALFORMED_FIELD, canonical_content_type

MAX_DEPTH = 32  # nested multipart and message/* containers
MAX_PARTS = 512  # entities below the message: body parts, embedded messages, report blocks
MAX_PART_HEADER_BYTES = 16 * 1024  # real part header sections are well under 2 KiB
MAX_PART_HEADER_FIELDS = 64

SINGLE_INSTANCE = frozenset((
    "from", "sender", "reply-to", "to", "cc", "bcc", "subject", "date", "message-id",
    "in-reply-to", "references", "mime-version", "content-type", "content-transfer-encoding",
    "content-disposition"))

_BREAK = re.compile(rb"\r\n|\r|\n")
_FIELD_NAME = re.compile(rb"[\x21-\x39\x3b-\x7e]+")
_HEADER_LINE = re.compile(rb"From |[\x21-\x39\x3b-\x7e]*:|[\t ]")  # the email package's test


class _Policy(Compat32):
    """The email package's ``compat32`` parsing, which does not re-parse a header value on
    every access, with values returned unfolded and decoded (RFC 6532 UTF-8, else
    windows-1252) instead of as ``Header`` objects."""

    def header_fetch_parse(self, name, value):
        return fix_surrogates(unfold(value))[0]


POLICY = _Policy()


@dataclass
class Scan:
    end: int  # octets of the message to hand on
    tail: bytes = b""  # close delimiters appended after a cut or to close an open multipart
    truncated: bool = False  # a limit dropped content (body-truncated)
    duplicate: bool = False  # a single-instance field repeated in a MIME part header
    parts: int = 0
    closed: frozenset = frozenset()  # boundaries of the multiparts a cut closes
    # (start, end, rebuilt header section) for each part header section, in order
    replacements: List[Tuple[int, int, bytes]] = field(default_factory=list)
    skipped: bool = False  # a part header line was neither a field nor a continuation
    fallback: bool = False  # a part header value needed a charset fallback
    unclosed: bool = False  # a multipart had no close delimiter (malformed-mime)

    def source(self, octets: bytes) -> bytes:
        """The octets to hand to the email package: part header sections rebuilt, the message
        cut at ``end`` and ``tail`` appended."""
        pieces, pos = [], 0
        for start, end, rebuilt in self.replacements:
            if end > self.end:
                break
            pieces += [octets[pos:start], rebuilt]
            pos = end
        pieces += [octets[pos:self.end], self.tail]
        return b"".join(pieces)


def rebuild_header(fields: List[Tuple[str, bytes]]) -> Tuple[bytes, bool, Optional[bytes]]:
    """A header section rebuilt for the email package from §4.2 fields: one field a line,
    each value decoded as a header value (§4.2) and written back as UTF-8, a bare CR in it
    written as a space. A field whose name the email package cannot read has no MIME meaning
    and is left out. The first Content-Type is written as ``canonical_content_type`` gives it
    (a malformed one as an opaque type, marked by a ``MALFORMED_FIELD`` field) and any later
    one is left out, so that the email package reads the §4.3.2 grammar's media type and
    parameters. Returns the section (ending with its empty line), whether a value
    needed a charset fallback, and the first Content-Type value as written."""
    lines, fallback, content_type = [], False, None
    for name, value in fields:
        text, used = decode_charset(value, None)
        fallback = fallback or used
        raw_name = name.encode("latin-1")
        if not _FIELD_NAME.fullmatch(raw_name) or name == MALFORMED_FIELD:
            continue
        if name == "content-type":
            if content_type is not None:
                continue  # the first occurrence counts (§4.2); the rest are left out
            text, malformed = canonical_content_type(text)
            if malformed:
                lines.append(MALFORMED_FIELD.encode("ascii") + b": 1\r\n")
        written = text.replace("\r", " ").encode("utf-8", errors="surrogateescape")
        if name == "content-type":
            content_type = written
        lines.append(raw_name + b":" + written + b"\r\n")
    lines.append(b"\r\n")
    return b"".join(lines), fallback, content_type

@dataclass
class _Frame:
    boundary: bytes
    digest: bool  # its parts default to message/rfc822
    embedded: bool  # inside an embedded message: not this message's own part headers
    level: int  # containers enclosing its parts, this one included


@dataclass
class _Section:
    names: List[str] = field(default_factory=list)
    content_type: Optional[bytes] = None
    end: int = 0  # where the body starts
    limited: bool = False
    rebuilt: Optional[bytes] = None  # the section rebuilt for the email package (parts only)
    skipped: bool = False
    fallback: bool = False


def _line(octets: bytes, pos: int, stop: int) -> Tuple[int, int]:
    """End of the line at ``pos`` without and with its line break."""
    match = _BREAK.search(octets, pos, stop)
    return (match.start(), match.end()) if match else (stop, stop)


def _section(octets: bytes, pos: int, stop: int, max_bytes: int, max_fields: int,
             delimiter: Callable[[bytes], bool]) -> _Section:
    """One header section, read as the email package reads it."""
    section = _Section()
    start = pos
    in_type = False
    type_parts: List[bytes] = []
    while pos < stop:
        content_end, next_pos = _line(octets, pos, stop)
        if next_pos - start > max_bytes:
            section.limited = True
            return section
        line = octets[pos:content_end]
        if not line:
            pos = next_pos  # the blank separator line
            break
        if delimiter(line) or not _HEADER_LINE.match(line):
            break  # the line belongs to the body
        if line[:1] in (b" ", b"\t"):
            if in_type:
                type_parts.append(line)
        else:
            colon = line.find(b":")
            in_type = False
            if colon >= 0:
                if len(section.names) >= max_fields:
                    section.limited = True
                    return section
                name = line[:colon].strip(b" \t").decode("latin-1").lower()
                section.names.append(name)
                if name == "content-type" and section.content_type is None and not type_parts:
                    in_type = True
                    type_parts.append(line[colon + 1:])
        pos = next_pos
    section.end = pos
    if type_parts:
        section.content_type = b"".join(type_parts)
    return section


def _part_section(octets: bytes, pos: int, stop: int, max_bytes: int, max_fields: int,
                  delimiter: Callable[[bytes], bool]) -> _Section:
    """A MIME part's header section, read by the §4.2 rules: a line ends at LF and one CR
    before it (or at the end of the part) belongs to the line ending; a line that starts
    with a space or tab continues the previous field; any other line with a ":" starts a
    field; a line that is neither is skipped. The section ends at an empty line, or at a
    delimiter line, which ends the part."""
    section = _Section()
    start = pos
    fields: List[Tuple[str, List[bytes]]] = []
    while pos < stop:
        end = octets.find(b"\n", pos, min(stop, start + max_bytes + 1))
        next_pos = end + 1 if end >= 0 else min(stop, start + max_bytes + 1)
        if next_pos - start > max_bytes:
            section.limited = True
            return section
        line = octets[pos:end if end >= 0 else next_pos]
        if line.endswith(b"\r"):
            line = line[:-1]
        if delimiter(line):
            break  # the part ends here: it has no body
        pos = next_pos
        if not line:
            break  # the empty line that ends the section
        if line[:1] in (b" ", b"\t") and fields:
            fields[-1][1].append(line)
        elif b":" in line:
            if len(fields) >= max_fields:
                section.limited = True
                return section
            name, value = line.split(b":", 1)
            fields.append((name.strip(b" \t").decode("latin-1").lower(), [value]))
        else:
            section.skipped = True
    section.end = pos
    joined = [(name, b"".join(parts)) for name, parts in fields]
    section.names = [name for name, _ in joined]
    section.rebuilt, section.fallback, section.content_type = rebuild_header(joined)
    return section


def _entity(raw_type: Optional[bytes], digest: bool) -> Message:
    """A header-only Message read by the email package's own rules, for its content type
    and boundary. ``raw_type`` is already bounded by a header section limit."""
    message = Message(policy=POLICY)
    if digest:
        message.set_default_type("message/rfc822")
    if raw_type is not None:
        message["Content-Type"] = raw_type.decode("ascii", errors="surrogateescape")
    return message


def _boundary(message: Message) -> Optional[bytes]:
    try:
        boundary = message.get_boundary()
    except Exception:  # noqa: BLE001
        return None
    return boundary.encode("utf-8", errors="surrogateescape") if boundary else None


def scan(octets: bytes, limit: Optional[int] = None) -> Scan:
    """Check the MIME structure of a whole message, as the email package will see it.

    ``limit``, when given, cuts the message after that many octets as well (it must not fall
    inside the message's own header section).
    """
    size = len(octets)
    stop = size if limit is None else max(0, min(size, limit))
    stack: List[_Frame] = []
    parts = 0
    duplicate = skipped = fallback = unclosed = False
    replacements: List[Tuple[int, int, bytes]] = []

    def match(line: bytes) -> Optional[Tuple[int, bool]]:
        """``(frame index, is close delimiter)`` when ``line`` is a delimiter line."""
        if not stack or not line.startswith(b"--"):
            return None
        text = line[2:].rstrip(b" \t")
        for index in range(len(stack) - 1, -1, -1):
            boundary = stack[index].boundary
            if text == boundary:
                return index, False
            if text == boundary + b"--":
                return index, True
        return None

    def is_delimiter(line: bytes) -> bool:
        return match(line) is not None

    def result(at: int, tail: bytes, truncated: bool, closed: frozenset = frozenset()) -> Scan:
        return Scan(at, tail, truncated, duplicate, parts, closed, replacements, skipped,
                    fallback, unclosed)

    def cut(at: int, open_boundaries: List[bytes]) -> Scan:
        tail = b"".join(b"--" + boundary + b"--\r\n" for boundary in reversed(open_boundaries))
        if tail and at > 0 and octets[at - 1:at] not in (b"\n", b"\r"):
            tail = b"\r\n" + tail
        return result(at, tail, True, frozenset(open_boundaries))

    def boundaries() -> List[bytes]:
        return [frame.boundary for frame in stack]

    # The entity whose header section starts at ``pos``: the message itself, a part, or an
    # embedded message. ``at`` and ``before`` say where to cut if it is past a limit.
    pos = 0
    at, before = 0, []
    level = 0  # containers (multiparts and embedded messages) enclosing the entity
    digest = embedded = is_part = False
    top = True
    mode = "entity"
    report = False  # inside a message/delivery-status body: blocks of header fields

    while pos < stop or mode == "entity":
        if mode == "entity":
            limits = (MAX_PART_HEADER_BYTES, MAX_PART_HEADER_FIELDS) if is_part else (
                MAX_HEADER_BYTES, MAX_HEADER_FIELDS)
            own_part = is_part and not embedded  # a part of this message, not of an attachment
            reader = _part_section if own_part else _section
            section = reader(octets, pos, stop, *limits, is_delimiter)
            if section.limited or (section.end >= stop and stop < size and not top):
                if top:
                    break  # never reached from normalize: its header section is bounded
                return cut(at, before)
            if own_part:
                seen = set()
                for name in section.names:
                    if name in SINGLE_INSTANCE:
                        duplicate = duplicate or name in seen
                        seen.add(name)
                replacements.append((pos, section.end, section.rebuilt))
                skipped = skipped or section.skipped
                fallback = fallback or section.fallback
            pos = section.end
            if top:
                at = pos  # a cut never reaches into the message's own header section
            entity = _entity(section.content_type, digest and is_part)
            ctype = entity.get_content_type()
            mode, report, top = "body", False, False
            if ctype == "message/delivery-status":
                report = True
            elif ctype.startswith("message/"):
                if level + 1 > MAX_DEPTH or parts + 1 > MAX_PARTS:
                    return cut(at, before)
                parts += 1
                level += 1
                at, before = pos, boundaries()  # a cut below drops the embedded message
                mode, embedded, is_part = "entity", True, False
                continue
            elif ctype.startswith("multipart/"):
                boundary = _boundary(entity)
                if boundary is not None:
                    if level + 1 > MAX_DEPTH:
                        return cut(at, before)
                    stack.append(_Frame(boundary, ctype == "multipart/digest", embedded,
                                        level + 1))
            if pos >= stop:
                break

        if not stack and not report:
            break  # no delimiter can follow: the rest is one body
        if report:
            line_start = pos
        else:
            # Only a line that starts with "--" can be a delimiter line.
            line_start = octets.find(b"--", pos, stop)
            while line_start > pos and octets[line_start - 1] not in b"\r\n":
                line_start = octets.find(b"--", line_start + 1, stop)
            if line_start < 0:
                break
        content_end, next_pos = _line(octets, line_start, stop)
        if next_pos >= stop and stop < size:
            break  # the line runs into the cut: it is not a whole line
        line = octets[line_start:content_end]
        pos = next_pos
        found = match(line)
        if found is None:
            if report and not line:
                # Each blank-line-separated block of a delivery report is an entity.
                if parts + 1 > MAX_PARTS:
                    return cut(line_start, boundaries())
                parts += 1
            continue
        index, close = found
        open_before = boundaries()
        frame = stack[index]
        if index < len(stack) - 1:
            unclosed = True  # a multipart nested in this one never saw its close delimiter
        del stack[index + (0 if close else 1):]
        report = False
        if close:
            continue  # the epilogue belongs to the enclosing body
        if parts + 1 > MAX_PARTS:
            return cut(line_start, open_before)
        parts += 1
        at, before = line_start, open_before
        digest, embedded, is_part, level = frame.digest, frame.embedded, True, frame.level
        mode = "entity"

    if stop < size:
        return cut(stop, boundaries())
    if stack:
        # §4.3.2: a multipart with no close delimiter ends at the end of its enclosing body.
        # The close delimiters are appended after a line break of their own, so the last part
        # keeps its final line break, and the structure is reported as malformed.
        unclosed = True
        tail = b"\r\n" + b"".join(b"--" + boundary + b"--\r\n" for boundary in reversed(boundaries()))
        return result(size, tail, False)
    return result(size, b"", False)
