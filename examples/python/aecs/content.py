"""Cleanup, forAI and segments (AECS-1 §4.3.1, §4.3.4, §4.3.5).

Lines are classified once and carried as ``(text, kind)`` pairs, so ``segments`` and the
truncation order in ``forAI`` come from what the cleaner decided, not from re-reading text a
sender could have typed (an omission marker, for example).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

AUTHORED = "authored"
QUOTED = "quoted-context"
FORWARDED = "forwarded"
OMISSION = "omission-marker"
BLANK = "blank"

TRUNCATION_MARKER = "[truncated]"
DEFAULT_FOR_AI_LIMIT = 8000
QUOTE_CONTEXT_LINES = 5  # quoted lines kept above each authored line (§4.3.1 rule 3)
MAX_SIGNATURE_LINES = 10  # §4.3.1 rule 5
MAX_DISCLAIMER_LINES = 15

Line = Tuple[str, str]  # (text, kind)

# --- invisible characters (§4.3.4) --------------------------------------------------

# C0 controls except tab and LF, DEL and C1 controls (MUST, step 1).
_CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# Tag characters are kept only in an emoji tag sequence: U+1F3F4, 3 to 6 tag digits or
# lowercase tag letters, then CANCEL TAG (U+E007F). Every other Tag character goes (step 2).
_TAGS = re.compile(
    "(?P<sequence>\U0001F3F4[\U000E0030-\U000E0039\U000E0061-\U000E007A]{3,6}\U000E007F)"
    "|[\U000E0000-\U000E007F]"
)
# A variation selector that directly follows another one (MUST, step 3): at most one per base.
_SELECTOR = "\ufe00-\ufe0f\U000E0100-\U000E01EF"
_SELECTOR_RUN = re.compile(f"([{_SELECTOR}])[{_SELECTOR}]+")
# Bidirectional controls (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069), U+200B,
# U+2060 and U+FEFF (SHOULD), removed before step 3.
_INVISIBLE = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\u200b\u2060\ufeff]")


def remove_invisible(value: str) -> str:
    """Apply the invisible-character rule (§4.3.4). U+200C and U+200D are kept.

    The steps run in the order §4.3.4 gives, each on the result of the one before: controls
    first, so a control inside an emoji tag sequence does not break it; then Tag characters;
    then the optional removals; then variation selector runs, including runs the earlier
    removals expose. Each step is one regular-expression pass, linear in ``value``.
    """
    value = _CONTROLS.sub("", value)
    value = _TAGS.sub(lambda match: match.group("sequence") or "", value)
    value = _INVISIBLE.sub("", value)
    return _SELECTOR_RUN.sub(r"\1", value)


# --- line patterns (§4.3.1) ----------------------------------------------------------

_ATTRIBUTION = re.compile(r"On\b.+wrote:", re.I | re.S)
_ATTRIBUTION_START = re.compile(r"On\b.+", re.I | re.S)
_WROTE = re.compile(r".*wrote:", re.I | re.S)
_ORIGINAL = re.compile(r"-{2,}\s*Original Message\s*-{2,}", re.I)
_HEADER_FROM = re.compile(r"From:\s+\S+", re.I)
_HEADER_NEXT = re.compile(r"(?:Sent|Date|To|Subject):\s+", re.I)
_FORWARD_MARKER = re.compile(r"[-_]{2,}\s*Forwarded message\s*[-_]{2,}|Begin forwarded message:", re.I)
_DIVIDER = re.compile(r"[-_=*~#.+]{3,}")
_MOBILE = re.compile(
    r"(?:Sent from my (?:iPhone|iPad|Android|Pixel|Samsung|Galaxy|BlackBerry|mobile(?: device)?|phone)"
    r"|Sent from (?:Outlook|Mail|Yahoo Mail|Gmail) for \w+|Get Outlook for (?:iOS|Android))\b.*",
    re.I,
)
_DISCLAIMER = re.compile(
    r"(?:confidentiality notice|confidential:|this (?:e-?mail|message).*(?:confidential|intended only)"
    r"|the information contained in this (?:e-?mail|message)).*",
    re.I,
)
_SALUTATION = re.compile(
    r"(?:best|best regards|best wishes|regards|kind regards|warm regards|thanks|thank you|many thanks"
    r"|cheers|sincerely|yours sincerely|yours truly)[,.!]?",
    re.I,
)
_OMISSION_TEXT = "> [{count} quoted line{plural} omitted]"


def _is_attribution(lines: List[str], index: int) -> bool:
    line = lines[index].strip()
    if _ATTRIBUTION.fullmatch(line):
        return True
    if not _ATTRIBUTION_START.fullmatch(line) or index + 1 >= len(lines):
        return False
    following = lines[index + 1].strip()
    after = lines[index + 2].strip() if index + 2 < len(lines) else ""
    return bool(_WROTE.fullmatch(following)) and len(following) <= 80 and (after == "" or after.startswith(">"))


def _is_header_block(lines: List[str], index: int) -> bool:
    if index < 0 or index >= len(lines) or not _HEADER_FROM.match(lines[index].strip()):
        return False
    window = [line.strip() for line in lines[index + 1:index + 6] if line.strip()]
    return any(_HEADER_NEXT.match(line) for line in window)


def _previous_non_blank(lines: List[str], index: int) -> int:
    for position in range(index - 1, -1, -1):
        if lines[position].strip():
            return position
    return -1


def _next_non_blank(lines: List[str], index: int) -> int:
    for position in range(index + 1, len(lines)):
        if lines[position].strip():
            return position
    return -1


def _history_start(lines: List[str]) -> int:
    """Index of the first line of unprefixed history, or ``len(lines)``."""
    for index, raw in enumerate(lines):
        line = raw.strip()
        if _ORIGINAL.fullmatch(line):
            return _with_divider(lines, index)
        if _is_header_block(lines, index):
            previous = _previous_non_blank(lines, index)
            if previous >= 0 and _FORWARD_MARKER.fullmatch(lines[previous].strip()):
                continue  # forwarded content counts as authored
            return _with_divider(lines, index)
    return len(lines)


def _with_divider(lines: List[str], index: int) -> int:
    """A divider line directly above a history marker belongs to the history."""
    previous = _previous_non_blank(lines, index)
    if previous >= 0 and _DIVIDER.fullmatch(lines[previous].strip()):
        return previous
    return index


# --- clean ---------------------------------------------------------------------------

@dataclass
class CleanResult:
    clean: Optional[str]
    fallback: bool = False
    lines: List[Line] = field(default_factory=list)  # empty when fallback is used

    @property
    def segments(self) -> Optional[list]:
        if self.clean is None or self.fallback:
            return None
        return build_segments(self.lines)


def _tidy(lines: List[Line], rstrip: bool = True) -> List[Line]:
    """Collapse blank runs, drop leading and trailing blanks and, by default, strip
    trailing whitespace (kept while looking for the RFC 3676 ``-- `` delimiter)."""
    out: List[Line] = []
    for text, kind in lines:
        if rstrip:
            text = text.rstrip()
        if not text.strip():
            text = ""
            if not out or out[-1][1] == BLANK:
                continue
            out.append(("", BLANK))
        else:
            out.append((text, kind))
    while out and out[-1][1] == BLANK:
        out.pop()
    return out


def _strip_quoted(lines: List[str]) -> List[Line]:
    lines = lines[:_history_start(lines)]
    forwarded_from = len(lines)
    for index, line in enumerate(lines):
        if _FORWARD_MARKER.fullmatch(line.strip()):
            forwarded_from = index
            break

    kinds: List[str] = []
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            kinds.append(BLANK)
        elif line.startswith(">"):
            kinds.append("quoted")
        elif _is_attribution(lines, index) or (
                index > 0 and _WROTE.fullmatch(line) and kinds[index - 1] == "attribution"):
            kinds.append("attribution")
        else:
            kinds.append(AUTHORED)

    authored = [index for index, kind in enumerate(kinds) if kind == AUTHORED]
    if not authored:
        return []
    last_authored = authored[-1]

    def kind_of(index: int, kind: str) -> str:
        # The forwarded-message marker line and every line after it (§4.3.5).
        return FORWARDED if index >= forwarded_from else kind

    out: List[Line] = []
    run: List[int] = []

    def flush() -> None:
        quoted = [index for index in run if kinds[index] == "quoted"]
        dropped = set(quoted[:-QUOTE_CONTEXT_LINES]) if len(quoted) > QUOTE_CONTEXT_LINES else set()
        marked = False
        for index in run:
            if index in dropped:
                if not marked:
                    count = len(dropped)
                    out.append((_OMISSION_TEXT.format(count=count, plural="" if count == 1 else "s"),
                                kind_of(index, OMISSION)))
                    marked = True
            elif kinds[index] in ("quoted", "attribution"):
                out.append((lines[index], kind_of(index, QUOTED)))
        run.clear()

    for index in range(last_authored + 1):
        kind = kinds[index]
        if kind in ("quoted", "attribution"):
            run.append(index)
        elif kind == AUTHORED:
            flush()
            out.append((lines[index], kind_of(index, AUTHORED)))
        elif not run:
            out.append(("", BLANK))
    return out


def _signature_cut(lines: List[Line]) -> Optional[int]:
    """Index where a trailing signature block starts, or ``None``. Linear in the line count."""
    count = len(lines)
    first_authored = next((i for i, (_, kind) in enumerate(lines) if kind in (AUTHORED, FORWARDED)), count)
    # A signature block is trailing: it holds no quoted context or omission marker.
    last_quoted = max((i for i, (_, kind) in enumerate(lines) if kind in (QUOTED, OMISSION)), default=-1)
    after = [0] * (count + 1)  # non-blank lines after each index
    for index in range(count - 2, -1, -1):
        after[index] = after[index + 1] + (lines[index + 1][1] != BLANK)

    def allowed(index: int, limit: int) -> bool:
        return index > first_authored and index > last_quoted and after[index] <= limit

    for index, (text, kind) in enumerate(lines):
        if kind == BLANK or not allowed(index, MAX_DISCLAIMER_LINES):
            continue
        stripped = text.strip()
        if stripped == "--":
            # The RFC 3676 delimiter is "-- "; a bare "--" is accepted only before a short block.
            if allowed(index, MAX_SIGNATURE_LINES if text.startswith("-- ") else 4):
                return index
        elif _MOBILE.fullmatch(stripped):
            if allowed(index, 0):
                return index
        elif _DISCLAIMER.fullmatch(stripped):
            return index
    non_blank = [index for index, (_, kind) in enumerate(lines) if kind != BLANK]
    for index in non_blank[-4:]:
        if not _SALUTATION.fullmatch(lines[index][0].strip()):
            continue
        tail_text = " ".join(t.strip() for t, k in lines[index + 1:] if k != BLANK)
        if allowed(index, 2) and len(tail_text) <= 80 and "?" not in tail_text:
            return index
    return None


def _strip_signature(lines: List[Line]) -> List[Line]:
    for _ in range(4):
        cut = _signature_cut(lines)
        if cut is None:
            break
        lines = lines[:cut]
        # Quoted context is kept only above an authored line (§4.3.1 rule 3).
        while lines and lines[-1][1] in (QUOTED, OMISSION, BLANK):
            lines.pop()
    return lines


def clean_text(text: Optional[str]) -> CleanResult:
    """Derive ``clean`` from ``text`` under §4.3.1. Never raises for string input."""
    if text is None:
        return CleanResult(None)
    source = remove_invisible(text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = _tidy(_strip_signature(_tidy(_strip_quoted(source.split("\n")), rstrip=False)))
    clean = "\n".join(line for line, _ in lines)
    if not clean.strip():
        if text.strip():
            # Rule 6: clean equals text. The invisible-character rule still applies to clean.
            return CleanResult(remove_invisible(text.replace("\r\n", "\n").replace("\r", "\n")),
                               fallback=True)
        return CleanResult("", lines=[])
    return CleanResult(clean, lines=lines)


# --- segments (§4.3.5) ---------------------------------------------------------------

def build_segments(lines: List[Line]) -> list:
    segments: list = []
    current_kind: Optional[str] = None
    current: List[str] = []
    for text, kind in lines:
        if kind == BLANK:
            current.append(text)
            continue
        if kind != current_kind and current_kind is not None:
            segments.append((current_kind, current))
            current = []
        current_kind = kind  # leading blank lines, if any, join the first segment
        current.append(text)
    if current:
        segments.append((current_kind or AUTHORED, current))
    return [{"id": f"s{index}", "kind": kind, "text": "\n".join(body)}
            for index, (kind, body) in enumerate(segments)]


def is_forward(result: CleanResult) -> Optional[bool]:
    if result.clean is None:
        return None
    if any(kind == FORWARDED for _, kind in result.lines):
        return True
    return any(_FORWARD_MARKER.fullmatch(line.strip()) for line in result.clean.split("\n"))


# --- forAI (§4.3.4) ------------------------------------------------------------------

# "[" is excluded too, so a scan never runs past the next "[cid:" and the pass stays linear.
_CID = re.compile(r"\[cid:([^\]\[\s]*)\]", re.I)
_FORWARD_HEADER = re.compile(r"(?:From|Date|Sent|Subject|To|Cc):\s.*", re.I)


def _image_placeholder(match: re.Match) -> str:
    name = match.group(1).split("@", 1)[0].strip()
    return f"[image: {name}]" if name else ""


def _collapse_forward_headers(lines: List[Line]) -> List[Line]:
    out: List[Line] = []
    index = 0
    while index < len(lines):
        text, kind = lines[index]
        if kind != BLANK and _FORWARD_MARKER.fullmatch(text.strip()):
            headers = []
            cursor = index + 1
            while cursor < len(lines) and lines[cursor][1] != BLANK \
                    and _FORWARD_HEADER.fullmatch(lines[cursor][0].strip()):
                headers.append(lines[cursor][0].strip())
                cursor += 1
            summary = "[Forwarded message]" + (" " + "; ".join(headers) if headers else "")
            out.append((summary, kind))
            index = cursor
            continue
        out.append((text, kind))
        index += 1
    return out


def _render(lines: List[Line]) -> str:
    return "\n".join(text for text, _ in lines)


def _length(lines: List[Line]) -> int:
    return len(_render(lines))


def _drop_kinds(lines: List[Line], kinds: Tuple[str, ...]) -> List[Line]:
    """Replace each run of the given kinds (with blank lines inside it) by one marker line."""
    out: List[Line] = []
    in_run = False
    for text, kind in lines:
        if kind in kinds:
            if not in_run:
                out.append((TRUNCATION_MARKER, OMISSION))
                in_run = True
            continue
        if kind == BLANK and in_run:
            continue
        in_run = False
        out.append((text, kind))
    return out


def _cut_forwarded(lines: List[Line], limit: int) -> List[Line]:
    start = next((index for index, (_, kind) in enumerate(lines) if kind == FORWARDED), None)
    if start is None:
        return lines
    before = lines[:start]
    forwarded = lines[start:]
    budget = limit - _length(before) - len(TRUNCATION_MARKER) - 2
    kept: List[Line] = [forwarded[0]]
    used = len(forwarded[0][0])
    for text, kind in forwarded[1:]:
        if used + 1 + len(text) > budget:
            break
        kept.append((text, kind))
        used += 1 + len(text)
    if len(kept) == len(forwarded):
        return lines
    while kept and kept[-1][1] == BLANK:
        kept.pop()
    return before + kept + [(TRUNCATION_MARKER, OMISSION)]


def _cut_middle(value: str, limit: int) -> str:
    points = list(value)  # a Python str indexes by code point
    marker = f"\n{TRUNCATION_MARKER}\n"
    budget = max(0, limit - len(marker))
    head_length = -(-budget * 3 // 4)
    tail_length = budget - head_length
    head = "".join(points[:head_length]).rstrip()
    tail = "".join(points[len(points) - tail_length:]).lstrip() if tail_length > 0 else ""
    if not tail:
        return f"{head}\n{TRUNCATION_MARKER}" if head else TRUNCATION_MARKER
    return f"{head}{marker}{tail}" if head else f"{TRUNCATION_MARKER}\n{tail}"


def derive_for_ai(clean: Optional[str], lines: Optional[List[Line]] = None,
                  limit: int = DEFAULT_FOR_AI_LIMIT) -> Tuple[Optional[str], bool]:
    """Return ``(forAI, forAITruncated)``. ``limit`` counts Unicode code points.

    ``lines`` are the classified lines of ``clean`` from :func:`clean_text`; without them
    every line of ``clean`` is treated as authored.
    """
    if clean is None:
        return None, False
    if lines is None or "\n".join(text for text, _ in lines) != clean:
        lines = [(line, BLANK if not line.strip() else AUTHORED) for line in clean.split("\n")]
    rendered = [(_CID.sub(_image_placeholder, remove_invisible(text)), kind) for text, kind in lines]
    rendered = _tidy(_collapse_forward_headers(rendered))
    output = _render(rendered)
    limit = max(int(limit), 0)
    if len(output) <= limit:
        return output, False
    if limit <= len(TRUNCATION_MARKER):
        return TRUNCATION_MARKER, True
    # §4.3.4 order: quoted context first, then forwarded content beyond its start, then the middle.
    reduced = _tidy(_drop_kinds(rendered, (QUOTED, OMISSION)))
    if _length(reduced) <= limit:
        return _render(reduced), True
    reduced = _cut_forwarded(reduced, limit)
    if _length(reduced) <= limit:
        return _render(reduced), True
    return _cut_middle(_render(reduced), limit), True
