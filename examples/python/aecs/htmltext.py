"""Text rendering of an HTML body (AECS-1 §4.3.3)."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

# Content that never appears in text, whatever its attributes.
SKIP = {"head", "title", "style", "script", "template"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr"}
BLOCK = {"address", "article", "aside", "blockquote", "caption", "center", "dd", "details",
         "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1",
         "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre",
         "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
PARAGRAPH = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre"}
HEAD_CONTENT = {"title", "style", "script", "meta", "link", "base", "noscript", "template"}
# Elements an opening tag closes implicitly, and the tags that bound the search for them.
IMPLICIT_CLOSE = {
    "li": ({"li"}, {"ul", "ol"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
    "option": ({"option"}, {"select"}),
}

_SPACE = re.compile(r"[ \t\n\r\f\v]+")
_ABRUPT_COMMENT = re.compile(r"<!---?>")
# Blockquote depth past which lines get no further "> " prefix, so the output of deeply
# nested quotes stays proportional to the input.
MAX_QUOTE_DEPTH = 32
# Inside these, the self-closing flag is honoured (foreign content); elsewhere HTML ignores it.
FOREIGN = {"svg", "math"}

_ASCII_WS = " \t\n\f\r"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_IMPORTANT = re.compile(r"![ \t\n\f\r]*important$", re.I)
_ZERO = re.compile(r"0(?:\.0+)?(?:[a-z]+|%)?")
_ZERO_OPACITY = re.compile(r"0(?:\.0+)?%?")


def _strip_css_comments(style: str) -> str:
    """Remove CSS comments: ``/*`` to the next ``*/``, or to the end when unterminated."""
    out: List[str] = []
    pos = 0
    while True:
        start = style.find("/*", pos)
        if start < 0:
            out.append(style[pos:])
            return "".join(out)
        out.append(style[pos:start])
        end = style.find("*/", start + 2)
        if end < 0:
            return "".join(out)
        pos = end + 2


def _hides(style: str) -> bool:
    """True when an inline style hides its element (§4.3.3): comments removed, declarations
    split on ``;`` and at their first ``:``, ASCII whitespace and ``!important`` trimmed,
    names and values compared ASCII case-insensitively."""
    for declaration in _strip_css_comments(style).split(";"):
        name, colon, value = declaration.partition(":")
        if not colon:
            continue
        name = name.strip(_ASCII_WS).translate(_ASCII_LOWER)
        value = value.strip(_ASCII_WS).translate(_ASCII_LOWER)
        value = _IMPORTANT.sub("", value).strip(_ASCII_WS)
        if name == "display" and value == "none":
            return True
        if name == "visibility" and value == "hidden":
            return True
        if name == "font-size" and _ZERO.fullmatch(value):
            return True
        if name == "opacity" and _ZERO_OPACITY.fullmatch(value):
            return True
    return False


def _is_hidden(attrs: List[Tuple[str, Optional[str]]]) -> bool:
    for name, value in attrs:
        if name == "hidden":
            return True
        if name == "style" and value and _hides(value):
            return True
    return False


class _Renderer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: List[Tuple[str, bool, bool]] = []  # (tag, hides content, rendered)
        self.open: Dict[str, int] = {}  # open elements by tag, so lookups stay constant time
        self.hidden_depth = 0
        self.hidden_text = False
        self.lines: List[str] = []
        self.current: List[str] = []
        self.depth = 0  # blockquote depth
        self.pre = 0
        self.anchors: List[Tuple[str, List[str]]] = []

    # --- output -------------------------------------------------------------------
    def _line(self, parts: List[str]) -> str:
        joined = "".join(parts)
        return joined.rstrip() if self.pre else joined.strip()

    def _prefix(self) -> str:
        return "> " * min(self.depth, MAX_QUOTE_DEPTH)

    def _flush(self, blank_after: bool = False) -> None:
        line = self._line(self.current)
        self.current = []
        if line:
            self.lines.append(self._prefix() + line)
        if blank_after and not self.depth and self.lines and self.lines[-1] != "":
            self.lines.append("")

    def _ends_with_space(self) -> bool:
        for part in reversed(self.current):
            if part:
                return part.endswith((" ", "\n"))
        return True

    def _write(self, text: str) -> None:
        if self.anchors:
            self.anchors[-1][1].append(text)
        self.current.append(text)

    # --- tree ---------------------------------------------------------------------
    def _close_to(self, index: int) -> None:
        while len(self.stack) > index:
            tag, hides, rendered = self.stack.pop()
            self.open[tag] -= 1
            if hides:
                self.hidden_depth -= 1
            if rendered:
                self._end_effects(tag)

    def _find(self, closes, bounds) -> int:
        """Topmost open element in ``closes`` above any in ``bounds``, or -1."""
        if not any(self.open.get(name) for name in closes):
            return -1
        for index in range(len(self.stack) - 1, -1, -1):
            name = self.stack[index][0]
            if name in closes:
                return index
            if name in bounds:
                return -1
        return -1

    def _implicit_close(self, tag: str) -> None:
        if self.open.get("head") and (tag == "body" or tag not in HEAD_CONTENT):
            self._close_to(self._find({"head"}, set()))
        if tag in IMPLICIT_CLOSE:
            index = self._find(*IMPLICIT_CLOSE[tag])
            if index >= 0:
                self._close_to(index)
                return
        if tag in BLOCK:
            index = self._find({"p"}, BLOCK)
            if index >= 0:
                self._close_to(index)

    def _start_effects(self, tag: str, attrs) -> None:
        if tag == "blockquote":
            self._flush(blank_after=True)
            self.depth += 1
        elif tag in BLOCK:
            self._flush(blank_after=tag in PARAGRAPH)
        if tag == "pre":
            self.pre += 1
        if tag == "a":
            href = next((value for name, value in attrs if name == "href"), None) or ""
            self.anchors.append((href.strip(), []))

    def _end_effects(self, tag: str) -> None:
        if tag == "a" and self.anchors:
            href, parts = self.anchors.pop()
            visible = _SPACE.sub(" ", "".join(parts)).strip()
            if (visible and re.match(r"https?://", href, re.I)
                    and visible.rstrip("/") != href.rstrip("/") and not self.hidden_depth):
                self._write(f" <{href}>")
        if tag == "blockquote":
            self._flush()
            self.depth = max(0, self.depth - 1)
            self._flush(blank_after=True)
        elif tag in BLOCK:
            self._flush(blank_after=tag in PARAGRAPH)
        if tag == "pre" and self.pre:
            self.pre -= 1

    # --- HTMLParser callbacks ------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        self._implicit_close(tag)
        hides = tag in SKIP or _is_hidden(attrs)
        if tag in VOID:
            if self.hidden_depth or hides:
                return
            if tag == "br":
                self.current.append("\n")
                self._flush_br()
            elif tag == "hr":
                self._flush(blank_after=True)
            return
        if hides:
            self.hidden_depth += 1
        rendered = not self.hidden_depth
        self.stack.append((tag, hides, rendered))
        self.open[tag] = self.open.get(tag, 0) + 1
        if rendered:
            self._start_effects(tag, attrs)

    def _flush_br(self) -> None:
        # A <br> ends the line even when it is empty, so consecutive breaks keep a blank line.
        line = self._line(self.current[:-1])
        self.current = []
        if line:
            self.lines.append(self._prefix() + line)
        elif not self.depth:
            self.lines.append("")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        self.handle_starttag(tag, attrs)
        if tag in SKIP:
            # HTML ignores the self-closing flag on these elements, as browsers do: content
            # after <script/> is script until </script> (or the end) and is dropped (§4.3.3).
            if tag in self.CDATA_CONTENT_ELEMENTS:
                self.set_cdata_mode(tag)
            elif tag in getattr(self, "RCDATA_CONTENT_ELEMENTS", ()):
                self.set_cdata_mode(tag, escapable=True)
        elif tag not in VOID and (tag in FOREIGN or any(self.open.get(name) for name in FOREIGN)):
            # HTML ignores the self-closing flag on other elements: <p style="display:none"/>
            # opens a hidden paragraph that holds what follows, as in a browser.
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.open.get(tag):
            self._close_to(self._find({tag}, set()))

    def handle_data(self, data):
        if self.hidden_depth:
            if data.strip() and not any(self.open.get(name) for name in SKIP):
                self.hidden_text = True
            return
        if self.pre:
            pieces = data.replace("\r\n", "\n").split("\n")
            for number, piece in enumerate(pieces):
                if number:
                    self.current.append("\n")
                    self._flush_br()
                self._write(piece)
            return
        text = _SPACE.sub(" ", data)
        if not text.strip() and self._ends_with_space():
            return
        self._write(text)

    def finish(self) -> Tuple[str, bool]:
        self.close()
        self._close_to(0)
        self._flush()
        return _tidy(self.lines), self.hidden_text


def _tidy(lines: List[str]) -> str:
    out: List[str] = []
    for line in lines:
        line = line.rstrip()
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def html_to_text(html: str) -> Tuple[str, bool]:
    """Render HTML as text. Returns ``(text, hidden_content_found)``. Never raises."""
    try:
        renderer = _Renderer()
        # <!--> and <!---> are empty comments, as browsers read them; older html.parser
        # releases read on to the next "-->" and would hide the text in between.
        renderer.feed(_ABRUPT_COMMENT.sub("<!---->", html))
        return renderer.finish()
    except Exception:  # noqa: BLE001 - a best-effort rendering beats none
        # Each pattern consumes to the end when its close is missing, so every pass is linear.
        stripped = re.sub(r"(?is)<(head|style|script|template|title)\b.*?(?:</\1\s*>|\Z)", " ", html)
        stripped = re.sub(r"(?s)<!--.*?(?:-->|\Z)", " ", stripped)
        stripped = re.sub(r"<[^>]*>?", " ", stripped)
        return _tidy([_SPACE.sub(" ", line).strip() for line in stripped.split("\n")]), False
