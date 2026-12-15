"""Text rendering of an HTML body (AECS-1 §4.3.3).

Which element each piece of text belongs to is decided as the WHATWG HTML parsing algorithm
decides it, with scripting disabled, up to the first cut tag: the first start tag token named
``frameset``, ``select``, ``svg``, ``math``, ``template`` or ``noscript`` ends the readable
content, and that tag and everything after it are hidden content, so a cut always reports
hidden content. A U+0000 in data-state text is dropped; elsewhere (raw text, RCDATA,
plaintext, tag and attribute names and values) it becomes U+FFFD, and U+FFFD never counts
toward hidden content.

So this module never meets frameset, select, foreign content, template contents or noscript,
and implements the rest of the algorithm that decides hiding, as specs/conformance/verify.py
does: the tokenizer (tags, attributes, comments, DOCTYPE, character references, raw text and
script data, U+0000), the document mode (quirks unless the DOCTYPE says otherwise; only a
``<table>`` closing an open ``<p>`` depends on it), the stack of open elements with the scope
rules for end tags, the start tags that close open elements, the head, html and body elements,
the form element pointer, foster parenting around tables, the list of active formatting
elements and the adoption agency algorithm.

Standard library only, and independent of ``html.parser``, whose raw-text and comment handling
changed between Python 3.11 and 3.13. The named character references come from
``html.entities.html5``, the WHATWG table.

Bounds: at most ``MAX_OPEN_ELEMENTS`` elements are open at once. Past that the rest of the
markup is not rendered (``Rendering.truncated``) and is scanned only for ``<html>`` and
``<body>`` attributes, which apply to the whole document. Every scope test is a constant number
of lookups, so the work is linear in the input; only the adoption agency algorithm, which a
browser also runs in time proportional to the stack, costs up to that limit per end tag.
"""

from __future__ import annotations

import html.entities
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# Blockquote depth past which lines get no further "> " prefix, so the output of deeply
# nested quotes stays proportional to the input.
MAX_QUOTE_DEPTH = 32
# Open elements at once. Browsers nest deeper, but no real message comes near this.
MAX_OPEN_ELEMENTS = 512

# --- hiding (§4.3.3) ---------------------------------------------------------------------

HIDING_DECLARATIONS = {("display", "none"), ("visibility", "hidden")}
# Content that is never text: no warning when it is left out.
EXCLUDED_ELEMENTS = {"head", "title", "style", "script"}
# Elements whose content a browser never renders: their text is hidden content.
UNRENDERED_CONTENT = {"datalist", "noembed", "noframes", "rp", "iframe", "object", "canvas", "video",
                      "audio"}
_ASCII_WS = "\t\n\f\r "
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_IMPORTANT = re.compile(r"![\t\n\f\r ]*important\Z", re.IGNORECASE | re.ASCII)
# SHOULD (§4.3.3): font-size 0 with any unit, and opacity 0.
_ZERO = re.compile(r"0(?:\.0+)?(?:[a-z]+|%)?")
_ZERO_OPACITY = re.compile(r"0(?:\.0+)?%?")
_HEX_DIGITS = set("0123456789ABCDEFabcdef")
# The first start tag token with one of these names ends the readable content (§4.3.3).
CUT_TAGS = {"frameset", "select", "svg", "math", "template", "noscript"}
# The WHATWG "initial" insertion mode's quirks conditions for a DOCTYPE token, lowercased; ids
# are compared ASCII case-insensitively. Limited-quirks mode behaves as no-quirks here.
QUIRKS_PUBLIC_IDS = {"-//w3o//dtd w3 html strict 3.0//en//", "-/w3c/dtd html 4.0 transitional/en", "html"}
QUIRKS_SYSTEM_ID = "http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd"
QUIRKS_PUBLIC_PREFIXES = (
    "+//silmaril//dtd html pro v0r11 19970101//", "-//as//dtd html 3.0 aswedit + extensions//",
    "-//advasoft ltd//dtd html 3.0 aswedit + extensions//", "-//ietf//dtd html 2.0 level 1//",
    "-//ietf//dtd html 2.0 level 2//", "-//ietf//dtd html 2.0 strict level 1//",
    "-//ietf//dtd html 2.0 strict level 2//", "-//ietf//dtd html 2.0 strict//",
    "-//ietf//dtd html 2.0//", "-//ietf//dtd html 2.1e//", "-//ietf//dtd html 3.0//",
    "-//ietf//dtd html 3.2 final//", "-//ietf//dtd html 3.2//", "-//ietf//dtd html 3//",
    "-//ietf//dtd html level 0//", "-//ietf//dtd html level 1//", "-//ietf//dtd html level 2//",
    "-//ietf//dtd html level 3//", "-//ietf//dtd html strict level 0//",
    "-//ietf//dtd html strict level 1//", "-//ietf//dtd html strict level 2//",
    "-//ietf//dtd html strict level 3//", "-//ietf//dtd html strict//", "-//ietf//dtd html//",
    "-//metrius//dtd metrius presentational//",
    "-//microsoft//dtd internet explorer 2.0 html strict//",
    "-//microsoft//dtd internet explorer 2.0 html//",
    "-//microsoft//dtd internet explorer 2.0 tables//",
    "-//microsoft//dtd internet explorer 3.0 html strict//",
    "-//microsoft//dtd internet explorer 3.0 html//",
    "-//microsoft//dtd internet explorer 3.0 tables//", "-//netscape comm. corp.//dtd html//",
    "-//netscape comm. corp.//dtd strict html//", "-//o'reilly and associates//dtd html 2.0//",
    "-//o'reilly and associates//dtd html extended 1.0//",
    "-//o'reilly and associates//dtd html extended relaxed 1.0//",
    "-//sq//dtd html 2.0 hotmetal + extensions//",
    "-//softquad software//dtd hotmetal pro 6.0::19990601::extensions to html 4.0//",
    "-//softquad//dtd hotmetal pro 4.0::19971010::extensions to html 4.0//",
    "-//spyglass//dtd html 2.0 extended//", "-//sun microsystems corp.//dtd hotjava html//",
    "-//sun microsystems corp.//dtd hotjava strict html//", "-//w3c//dtd html 3 1995-03-24//",
    "-//w3c//dtd html 3.2 draft//", "-//w3c//dtd html 3.2 final//", "-//w3c//dtd html 3.2//",
    "-//w3c//dtd html 3.2s draft//", "-//w3c//dtd html 4.0 frameset//",
    "-//w3c//dtd html 4.0 transitional//", "-//w3c//dtd html experimental 19960712//",
    "-//w3c//dtd html experimental 970421//", "-//w3c//dtd w3 html//",
    "-//w3o//dtd w3 html 3.0//", "-//webtechs//dtd mozilla html 2.0//",
    "-//webtechs//dtd mozilla html//",
)
QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM = ("-//w3c//dtd html 4.01 frameset//", "-//w3c//dtd html 4.01 transitional//")
# The DOCTYPE forms whose name and identifiers are read (§4.3.3); any other DOCTYPE gives
# quirks mode. ASCII whitespace separates the parts and the keywords are ASCII
# case-insensitive. An identifier is in double or single quotes and holds no U+0000.
_QUOTED = "(\"[^\"\x00]*\"|'[^'\x00]*')"
DOCTYPE_FORM = re.compile(
    "<!doctype[\t\n\f ]+([^\t\n\f >\x00]+)"
    f"(?:[\t\n\f ]+(?:public[\t\n\f ]+{_QUOTED}(?:[\t\n\f ]+{_QUOTED})?|system[\t\n\f ]+{_QUOTED}))?"
    "[\t\n\f ]*>", re.IGNORECASE | re.ASCII)


def doctype_is_quirks(raw: str) -> bool:
    """True when the DOCTYPE (raw markup, ``<!`` to ``>``) puts the document in quirks mode."""
    match = DOCTYPE_FORM.fullmatch(raw)
    if not match:
        return True
    name, public, system_after_public, system_only = match.groups()
    if name.translate(_ASCII_LOWER) != "html":
        return True
    public = None if public is None else public[1:-1].translate(_ASCII_LOWER)
    system = system_after_public or system_only
    system = None if system is None else system[1:-1].translate(_ASCII_LOWER)
    if system == QUIRKS_SYSTEM_ID:
        return True
    if public is not None:
        if public in QUIRKS_PUBLIC_IDS or public.startswith(QUIRKS_PUBLIC_PREFIXES):
            return True
        if system is None and public.startswith(QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM):
            return True
    return False


# Unicode White_Space (§5): hidden content counts only when it holds another character.
_WHITE_SPACE = ("\t\n\v\f\r \u0085        "
                "         　")


def _strip_css_comments(style: str) -> str:
    """Remove each ``/* ... */``; a comment with no ``*/`` runs to the end of the value."""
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


def _css_unescape(value: str) -> str:
    """CSS escapes: ``\\`` and one to six hex digits is that code point (U+FFFD for 0, a
    surrogate or above U+10FFFF), and one whitespace character after the digits is consumed
    (CR LF counts as one); ``\\`` and any other character is that character. A ``\\`` before a
    line break or at the end is kept as written."""
    if "\\" not in value:
        return value
    out: List[str] = []
    i, n = 0, len(value)
    while i < n:
        slash = value.find("\\", i)
        if slash < 0:
            out.append(value[i:])
            break
        out.append(value[i:slash])
        i = slash
        if i + 1 >= n or value[i + 1] in "\n\r\f":
            out.append("\\")
            i += 1
            continue
        j = i + 1
        while j < n and j - i - 1 < 6 and value[j] in _HEX_DIGITS:
            j += 1
        if j == i + 1:
            out.append(value[j])
            i = j + 1
            continue
        code = int(value[i + 1:j], 16)
        out.append("�" if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF else chr(code))
        if value[j:j + 2] == "\r\n":
            j += 2
        elif value[j:j + 1] in (" ", "\t", "\n", "\r", "\f"):
            j += 1
        i = j
    return "".join(out)


def style_hides(style: str) -> bool:
    """True when an inline style (character references already decoded) hides its element
    (§4.3.3): comments removed, split on ``;`` and at the first ``:``, CSS escapes decoded,
    name and value trimmed of ASCII whitespace, a trailing ``!important`` (optional ASCII
    whitespace after ``!``) removed and the value trimmed again, compared ASCII
    case-insensitively. ``font-size:0`` and ``opacity:0`` hide too (a SHOULD)."""
    for declaration in _strip_css_comments(style).split(";"):
        name, colon, value = declaration.partition(":")
        if not colon:
            continue
        name = _css_unescape(name).strip(_ASCII_WS).translate(_ASCII_LOWER)
        value = _css_unescape(value).strip(_ASCII_WS)
        value = _IMPORTANT.sub("", value).strip(_ASCII_WS).translate(_ASCII_LOWER)
        if (name, value) in HIDING_DECLARATIONS:
            return True
        if name == "font-size" and _ZERO.fullmatch(value):
            return True
        if name == "opacity" and _ZERO_OPACITY.fullmatch(value):
            return True
    return False


# --- tokenizer pieces ------------------------------------------------------------------

VOID_ELEMENTS = {"area", "base", "basefont", "bgsound", "br", "col", "embed", "frame", "hr", "img",
                 "input", "keygen", "link", "meta", "param", "source", "track", "wbr"}
RAWTEXT_ELEMENTS = {"style", "xmp", "iframe", "noembed", "noframes"}  # no references decoded
RCDATA_ELEMENTS = {"textarea", "title"}  # references decoded
HTML_WS = "\t\n\f "
_TAG_NAME_END = HTML_WS + "/>"
_WS_OR_SLASH = HTML_WS + "/"
_ATTR_NAME_END = HTML_WS + "/>="
_UNQUOTED_END = HTML_WS + ">"
_END_TAG_FOLLOWERS = tuple(_TAG_NAME_END)
ALPHA = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
ALNUM = ALPHA | set("0123456789")
_DIGITS = set("0123456789")

# The WHATWG named character reference table, legacy names without ";" included.
NAMED_REFERENCES = html.entities.html5
LONGEST_NAME = max(len(name) for name in NAMED_REFERENCES)


def _numeric_reference(code: int) -> str:
    """WHATWG numeric character reference end state."""
    if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return "�"
    if 0x80 <= code <= 0x9F:
        try:
            return bytes([code]).decode("cp1252")
        except UnicodeDecodeError:
            return chr(code)
    return chr(code)


def decode_references(text: str, in_attribute: bool) -> str:
    """Decode character references as the WHATWG tokenizer does. Numeric references need no
    ``;``. A named reference is the longest name in the table; in an attribute value, a name
    without ``;`` followed by ``=`` or an ASCII alphanumeric is left as written."""
    if "&" not in text:
        return text
    out: List[str] = []
    i, n = 0, len(text)
    while True:
        amp = text.find("&", i)
        if amp < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:amp])
        i = amp + 1
        if text[i:i + 1] == "#":
            j = i + 1
            hexadecimal = text[j:j + 1] in ("x", "X")
            j += hexadecimal
            digits = _HEX_DIGITS if hexadecimal else _DIGITS
            k = j
            while k < n and text[k] in digits:
                k += 1
            if k == j:
                out.append("&")
                continue
            # Past seven significant digits the value is above U+10FFFF however long it runs.
            significant = text[j:k].lstrip("0")
            code = 0x110000 if len(significant) > 7 else int(significant or "0", 16 if hexadecimal else 10)
            if text[k:k + 1] == ";":
                k += 1
            out.append(_numeric_reference(code))
            i = k
            continue
        k = i
        while k < n and k - i < LONGEST_NAME and text[k] in ALNUM:
            k += 1
        if text[k:k + 1] == ";":
            k += 1
        name = next((text[i:end] for end in range(k, i, -1) if text[i:end] in NAMED_REFERENCES), None)
        if name is None:
            out.append("&")
            continue
        after = text[i + len(name):i + len(name) + 1]
        if in_attribute and not name.endswith(";") and (after == "=" or (after and after in ALNUM)):
            out.append("&")
            continue
        out.append(NAMED_REFERENCES[name])
        i += len(name)


def _read_tag(s: str, i: int):
    """Read the tag at ``s[i]`` (``<`` then a letter, or ``</`` then a letter). Returns
    ``(end, name, attributes, self-closing)``, or ``None`` when the input ends inside the tag
    (the tag is dropped). Names are ASCII-lowercased; the first of two attributes with one name
    wins."""
    n = len(s)
    j = i + (2 if s[i + 1] == "/" else 1)
    k = j
    while k < n and s[k] not in _TAG_NAME_END:
        k += 1
    if k >= n:
        return None
    name = s[j:k].translate(_ASCII_LOWER).replace("\0", "\ufffd")
    attrs: Dict[str, str] = {}
    self_closing = False
    while True:
        while k < n and s[k] in _WS_OR_SLASH:
            if s[k] == "/" and s[k + 1:k + 2] == ">":
                self_closing = True
            k += 1
        if k >= n:
            return None
        if s[k] == ">":
            return k + 1, name, attrs, self_closing
        start = k
        k += 1  # an attribute name may start with "="
        while k < n and s[k] not in _ATTR_NAME_END:
            k += 1
        attr = s[start:k].translate(_ASCII_LOWER).replace("\0", "\ufffd")
        while k < n and s[k] in HTML_WS:
            k += 1
        value = ""
        if k < n and s[k] == "=":
            k += 1
            while k < n and s[k] in HTML_WS:
                k += 1
            if k >= n:
                return None
            if s[k] in "\"'":
                close = s.find(s[k], k + 1)
                if close < 0:
                    return None
                value, k = s[k + 1:close], close + 1
            elif s[k] != ">":
                start = k
                while k < n and s[k] not in _UNQUOTED_END:
                    k += 1
                value = s[start:k]
            value = decode_references(value.replace("\0", "\ufffd"), True)
        if attr not in attrs:
            attrs[attr] = value
        if k >= n:
            return None


def _end_tag_at(s: str, i: int, name: str) -> bool:
    """True when ``s[i:]`` is ``</`` + name (ASCII case-insensitive) then whitespace, / or >."""
    return (s.startswith("</", i) and s[i + 2:i + 2 + len(name)].translate(_ASCII_LOWER) == name
            and s[i + 2 + len(name):i + 3 + len(name)] in _END_TAG_FOLLOWERS)


def _raw_text_end(s: str, i: int, name: str) -> int:
    """Where the content of a raw-text or RCDATA element starting at ``s[i]`` ends."""
    while True:
        k = s.find("</", i)
        if k < 0:
            return len(s)
        if _end_tag_at(s, k, name):
            return k
        i = k + 2


def _script_end(s: str, i: int) -> int:
    """Where script data starting at ``s[i]`` ends: the WHATWG script data states, including
    the ``<!--`` escape and the ``<script>`` double escape."""
    state, dashes, n = "data", 0, len(s)
    while i < n:
        if state == "data":
            k = s.find("<", i)
            if k < 0:
                return n
            i = k
            if _end_tag_at(s, i, "script"):
                return i
            if s.startswith("<!--", i):
                state, dashes, i = "escaped", 2, i + 4
                continue
            i += 1
            continue
        ch = s[i]
        if ch == "-":
            dashes += 1
            i += 1
            continue
        if ch == ">" and dashes >= 2:
            state = "data"
        elif ch == "<":
            if state == "escaped" and _end_tag_at(s, i, "script"):
                return i
            opener = "<" if state == "escaped" else "</"
            if s.startswith(opener, i):
                j = i + len(opener)
                k = j
                while k < n and k - j < 7 and s[k] in ALPHA:
                    k += 1
                if k < n and k > j and s[j:k].translate(_ASCII_LOWER) == "script" and s[k] in _TAG_NAME_END:
                    state = "double" if state == "escaped" else "escaped"
                    dashes, i = 0, k
                    continue
        dashes = 0
        i += 1
    return n


def _comment_end(s: str, i: int) -> int:
    """Where the comment that starts ``<!--`` at ``s[i]`` ends: after the first ``-->`` or
    ``--!>``, or at the end of the input. One forward scan, so many comments stay linear."""
    j = s.find("--", i + 4)
    while j >= 0:
        if s.startswith("-->", j):
            return j + 3
        if s.startswith("--!>", j):
            return j + 4
        j = s.find("--", j + 1)
    return len(s)


# --- tree construction -------------------------------------------------------------------

HEAD_ELEMENTS = {"base", "basefont", "bgsound", "link", "meta", "title", "noframes", "style",
                 "script", "template"}
SPECIAL = {
    "address", "applet", "area", "article", "aside", "base", "basefont", "bgsound", "blockquote",
    "body", "br", "button", "caption", "center", "col", "colgroup", "dd", "details", "dir", "div",
    "dl", "dt", "embed", "fieldset", "figcaption", "figure", "footer", "form", "frame", "frameset",
    "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hgroup", "hr", "html", "iframe", "img",
    "input", "keygen", "li", "link", "listing", "main", "marquee", "menu", "meta", "nav", "noembed",
    "noframes", "noscript", "object", "ol", "p", "param", "plaintext", "pre", "script", "search",
    "section", "select", "source", "style", "summary", "table", "tbody", "td", "template",
    "textarea", "tfoot", "th", "thead", "title", "tr", "track", "ul", "wbr", "xmp",
}
SCOPE = {"applet", "caption", "html", "table", "td", "th", "marquee", "object", "template"}
BUTTON_SCOPE = SCOPE | {"button"}
LIST_ITEM_SCOPE = SCOPE | {"ol", "ul"}
TABLE_SCOPE = {"html", "table", "template"}
# Elements that "generate implied end tags" closes.
IMPLIED_END = {"dd", "dt", "li", "optgroup", "option", "p", "rb", "rp", "rt", "rtc"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
CLOSES_P = {"address", "article", "aside", "blockquote", "center", "details", "dialog", "dir",
            "div", "dl", "fieldset", "figcaption", "figure", "footer", "header", "hgroup", "main",
            "menu", "nav", "ol", "p", "search", "section", "summary", "ul", "pre", "listing", "form",
            "plaintext", "hr", "xmp", "li", "dd", "dt"} | HEADINGS
BLOCK_END_TAGS = {"address", "article", "aside", "blockquote", "button", "center", "details",
                  "dialog", "dir", "div", "dl", "fieldset", "figcaption", "figure", "footer",
                  "header", "hgroup", "listing", "main", "menu", "nav", "ol", "pre", "search",
                  "section", "summary", "ul", "form", "applet", "marquee", "object", "dd", "dt"}
FORMATTING = {"a", "b", "big", "code", "em", "font", "i", "nobr", "s", "small", "strike", "strong",
              "tt", "u"}
# Start tags that do not reconstruct the active formatting elements first.
NO_RECONSTRUCT = (CLOSES_P - {"xmp"}) | HEAD_ELEMENTS | {
    "html", "body", "head", "frameset", "frame", "table", "caption", "col", "colgroup", "tbody",
    "td", "tfoot", "th", "thead", "tr", "iframe", "noembed", "textarea", "param", "source",
    "track", "rb", "rp", "rt", "rtc", "hr"}
# Elements that add a marker to the list of active formatting elements.
MARKER_ELEMENTS = {"td", "th", "caption", "applet", "marquee", "object", "template"}
TABLE_CONTEXT = {"table", "tbody", "thead", "tfoot", "tr"}
# The nearest of these or of TABLE_CONTEXT on the stack decides "in table" mode.
TABLE_MODE_END = {"td", "th", "caption", "template", "body", "html"}
TABLE_SECTIONS = {"tbody", "thead", "tfoot"}
TABLE_CHILDREN = {"caption", "colgroup", "col", "tbody", "thead", "tfoot", "tr", "td", "th"}
# Start tags that "in table" keeps in the table instead of foster parenting them.
TABLE_KEEPS = TABLE_CHILDREN | {"table", "style", "script", "template", "input", "form"}


class _Limit(Exception):
    """More than MAX_OPEN_ELEMENTS elements would be open."""


class Node:
    __slots__ = ("tag", "attrs", "parent", "children", "index")

    def __init__(self, tag: str, attrs: Dict[str, str], parent: Optional["Node"],
                 before: Optional["Node"] = None) -> None:
        self.tag, self.attrs, self.parent = tag, attrs, None
        self.children: List[object] = []  # Node and Text, in tree order
        self.index = -1  # position on the stack of open elements, -1 when not open
        if parent is not None:
            self.move_to(parent, before)

    def move_to(self, parent: "Node", before: Optional["Node"] = None) -> None:
        """Append to parent, or insert before the child ``before``."""
        if self.parent is not None:
            _detach(self.parent, self)
        self.parent = parent
        _add_child(parent, self, before)


class Text:
    __slots__ = ("parent", "data")

    def __init__(self, parent: Node, data: str) -> None:
        self.parent, self.data = parent, data


def _position(children: List[object], child: object) -> int:
    # Searched from the end: children are added at or next to the end (a fostered child goes
    # just before the open table, its parent's last child), so this stays constant time.
    for index in range(len(children) - 1, -1, -1):
        if children[index] is child:
            return index
    raise ValueError("not a child")


def _detach(parent: Node, child: object) -> None:
    del parent.children[_position(parent.children, child)]


def _add_child(parent: Node, child: object, before: Optional[Node] = None) -> None:
    if before is None:
        parent.children.append(child)
    else:
        parent.children.insert(_position(parent.children, before), child)


class TreeBuilder:
    """The stack of open elements and where each piece of text is inserted.

    Each open element knows its stack position, and ``positions`` holds, per tag, the
    positions of the open elements with that tag, so "is X in scope" compares the topmost
    position of X with the topmost position of a boundary tag instead of walking the stack.
    """

    def __init__(self) -> None:
        self.root = Node("#document", {}, None)
        self.html = Node("html", {}, self.root)
        self.stack: List[Node] = []
        self.positions: Dict[str, List[int]] = {}
        self.special: List[int] = []  # positions of open SPECIAL elements
        self._push(self.html)
        self.head: Optional[Node] = None
        self.body: Optional[Node] = None
        self.form: Optional[Node] = None  # the form element pointer
        self.initial = True  # the "initial" insertion mode: no token yet but whitespace or comments
        self.quirks = True  # quirks mode unless a DOCTYPE in the initial mode says otherwise
        self.formatting: List[object] = []  # active formatting elements: Node, or ("marker", Node)

    # --- the stack, with positions kept current --------------------------------------
    def _push(self, node: Node) -> None:
        if len(self.stack) >= MAX_OPEN_ELEMENTS:
            raise _Limit()
        node.index = len(self.stack)
        self.stack.append(node)
        self.positions.setdefault(node.tag, []).append(node.index)
        if node.tag in SPECIAL:
            self.special.append(node.index)

    def pop(self) -> Node:
        node = self.stack.pop()
        self.positions[node.tag].pop()
        if node.tag in SPECIAL:
            self.special.pop()
        node.index = -1
        return node

    def _reindex(self) -> None:
        """After an insertion or removal in the middle of the stack (the adoption agency
        algorithm, </form> and a nested <a>), every position is recomputed."""
        self.positions = {}
        self.special = []
        for index, node in enumerate(self.stack):
            node.index = index
            self.positions.setdefault(node.tag, []).append(index)
            if node.tag in SPECIAL:
                self.special.append(index)

    def _remove(self, node: Node) -> None:
        del self.stack[node.index]
        node.index = -1
        self._reindex()

    def current(self) -> Node:
        return self.stack[-1]

    def last(self, tags) -> int:
        """Stack position of the topmost open element whose tag is in ``tags``, or -1."""
        best = -1
        for tag in tags:
            found = self.positions.get(tag)
            if found and found[-1] > best:
                best = found[-1]
        return best

    def is_open(self, tag: str) -> bool:
        return bool(self.positions.get(tag))

    def in_scope(self, tags, boundary) -> bool:
        target = self.last(tags)
        return target >= 0 and target >= self.last(boundary)

    def in_scope_node(self, node: Node, boundary) -> bool:
        return node.index >= 0 and node.index >= self.last(boundary)

    def in_table_mode(self) -> bool:
        """The insertion mode is "in table" (or in a table body or row): the nearest open
        table-related element is a table, a table section or a row."""
        context = self.last(TABLE_CONTEXT)
        return context >= 0 and context > self.last(TABLE_MODE_END)

    def pop_until(self, tags, clear: bool = False) -> None:
        """Pop until an element in tags has been popped. With clear, each cell or caption popped
        clears the active formatting elements up to the last marker."""
        while len(self.stack) > 1:
            node = self.pop()
            if clear and node.tag in ("td", "th", "caption"):
                self.clear_to_marker()
            if node.tag in tags:
                return

    def pop_to(self, tags, clear: bool = False) -> None:
        """Pop until the current node is one of tags."""
        while len(self.stack) > 1 and self.current().tag not in tags:
            node = self.pop()
            if clear and node.tag in ("td", "th", "caption"):
                self.clear_to_marker()

    # --- active formatting elements -------------------------------------------------------
    def clear_to_marker(self) -> None:
        while self.formatting:
            if isinstance(self.formatting.pop(), tuple):
                return

    def after_last_marker(self) -> list:
        entries = self.formatting
        for index in range(len(entries) - 1, -1, -1):
            if isinstance(entries[index], tuple):
                return entries[index + 1:]
        return entries

    def push_formatting(self, node: Node) -> None:
        """Push onto the list, keeping at most three equal entries after the last marker."""
        same = [entry for entry in self.after_last_marker()
                if entry.tag == node.tag and entry.attrs == node.attrs]
        if len(same) >= 3:
            self.formatting.remove(same[0])
        self.formatting.append(node)

    def reconstruct(self) -> None:
        """Reopen, with the same attributes, each formatting element after the last marker
        that is no longer open."""
        entries = self.formatting
        if not entries or isinstance(entries[-1], tuple) or entries[-1].index >= 0:
            return
        index = len(entries) - 1
        while index > 0 and not isinstance(entries[index - 1], tuple) and entries[index - 1].index < 0:
            index -= 1
        foster = self.current().tag in TABLE_CONTEXT and self.in_table_mode()
        for position in range(index, len(entries)):
            old = entries[position]
            clone = self.insert(old.tag, dict(old.attrs), True, foster)
            foster = False
            entries[position] = clone

    def adoption_agency(self, tag: str) -> bool:
        """The WHATWG adoption agency algorithm. False means: act as for any other end tag."""
        current = self.current()
        if current.tag == tag and current not in self.formatting:
            self.pop()
            return True
        for _ in range(8):
            element = next((entry for entry in reversed(self.after_last_marker()) if entry.tag == tag), None)
            if element is None:
                return False
            if element.index < 0:
                self.formatting.remove(element)
                return True
            if not self.in_scope_node(element, SCOPE):
                return True
            position = element.index
            furthest = next((node for node in self.stack[position + 1:] if node.tag in SPECIAL), None)
            if furthest is None:
                while len(self.stack) > position:
                    self.pop()
                self.formatting.remove(element)
                return True
            common = self.stack[position - 1]
            bookmark = self.formatting.index(element)
            node = last = furthest
            node_index = furthest.index
            inner = 0
            # Raw edits of the stack list below; positions are recomputed after them.
            while True:
                inner += 1
                node_index -= 1
                node = self.stack[node_index]
                if node is element:
                    break
                if inner > 3 and node in self.formatting:
                    if self.formatting.index(node) < bookmark:
                        bookmark -= 1
                    self.formatting.remove(node)
                if node not in self.formatting:
                    del self.stack[node_index]
                    node.index = -1
                    continue
                clone = Node(node.tag, dict(node.attrs), None)
                self.formatting[self.formatting.index(node)] = clone
                self.stack[node_index] = clone
                node.index = -1
                node = clone
                if last is furthest:
                    bookmark = self.formatting.index(clone) + 1
                last.move_to(node)
                last = node
            self._reindex()
            if common.tag in TABLE_CONTEXT:
                last.move_to(*self.foster_place())
            else:
                last.move_to(common)
            clone = Node(element.tag, dict(element.attrs), None)
            for child in furthest.children:
                child.parent = clone
            clone.children, furthest.children = furthest.children, []
            clone.move_to(furthest)
            if self.formatting.index(element) < bookmark:
                bookmark -= 1
            self.formatting.remove(element)
            self.formatting.insert(bookmark, clone)
            del self.stack[element.index]
            element.index = -1
            self.stack.insert(self.stack.index(furthest) + 1, clone)
            self._reindex()
        return True

    def any_other_end(self, tag: str) -> None:
        """Pop to the topmost open element with this tag, unless a special element is above it."""
        found = self.positions.get(tag)
        if not found:
            return
        target = found[-1]
        if self.special and self.special[-1] > target:
            return
        while len(self.stack) > target:
            self.pop()

    def foster_place(self) -> Tuple[Node, Optional[Node]]:
        """(parent, child to insert before): immediately before the last open table."""
        found = self.positions.get("table")
        if found:
            table = self.stack[found[-1]]
            return table.parent, table
        return self.current(), None

    def start_body(self) -> None:
        if self.body is None:
            if self.head is not None and self.head.index >= 0:
                self.pop_until({"head"})
            if len(self.stack) >= MAX_OPEN_ELEMENTS:
                raise _Limit()
            self.body = Node("body", {}, self.html)
            self._push(self.body)

    def insert(self, tag: str, attrs: Dict[str, str], push: bool, foster: bool = False) -> Node:
        if push and len(self.stack) >= MAX_OPEN_ELEMENTS:
            raise _Limit()
        parent, before = self.foster_place() if foster else (self.current(), None)
        node = Node(tag, attrs, parent, before)
        if push:
            self._push(node)
        return node

    def text(self, data: str, node: Optional[Node] = None) -> None:
        if not data:
            return
        before = None
        if node is None:
            whitespace = data.strip(HTML_WS) == ""
            if self.current().tag == "colgroup" and self.in_table_mode():
                if whitespace and self.body is None:
                    return
                if not whitespace:
                    self.pop()
            if self.body is None and self.current().tag in ("html", "head"):
                if whitespace:
                    return
                self.start_body()
            node = self.current()
            if node.tag in TABLE_CONTEXT and self.in_table_mode():
                if not whitespace:
                    self.reconstruct()
                    node = self.current()
                    if node.tag in TABLE_CONTEXT:
                        node, before = self.foster_place()
            elif node.tag not in ("html", "head", "colgroup"):
                self.reconstruct()
                node = self.current()
        _add_child(node, Text(node, data), before)

    def doctype(self, raw: str) -> None:
        """A DOCTYPE token: in the initial insertion mode it sets the document mode."""
        if self.initial:
            self.quirks = doctype_is_quirks(raw)
        self.initial = False

    def start(self, tag: str, attrs: Dict[str, str]) -> Optional[Node]:
        """Process a start tag. Returns the element whose content follows (for raw text), or
        None when the tag was ignored or is void."""
        if tag == "image":
            tag = "img"
        if tag == "html" or (tag == "body" and self.body is not None):
            self.merge_attributes(tag, attrs)
            return None
        if tag == "body":
            self.start_body()
            self.body.attrs.update(attrs)
            return None
        if self.current().tag == "colgroup" and self.in_table_mode() and tag not in ("col", "template", "html"):
            self.pop()  # anything else closes the column group
        if tag == "head":
            if self.head is None and self.body is None:
                self.head = self.insert("head", attrs, True)
            return None
        if self.body is None and self.current().tag in ("html", "head"):
            if tag in HEAD_ELEMENTS:
                # Before the body these go into the head, implied when there was no <head>.
                if self.head is None:
                    self.head = Node("head", {}, self.html)
                if tag not in VOID_ELEMENTS and len(self.stack) >= MAX_OPEN_ELEMENTS:
                    raise _Limit()
                node = Node(tag, attrs, self.head)
                if tag in VOID_ELEMENTS:
                    return None
                self._push(node)
                return node
            self.start_body()
        if tag in TABLE_CHILDREN:
            if not self.in_scope({"table"}, TABLE_SCOPE):
                return None
            # Implied parents: a cell needs a row, a row needs a table section, a column needs
            # a column group.
            if tag in ("td", "th"):
                self.pop_to({"tr", "table", "template", "html"} | TABLE_SECTIONS, clear=True)
            elif tag == "tr":
                self.pop_to({"table", "template", "html"} | TABLE_SECTIONS, clear=True)
            elif tag == "col":
                self.pop_to({"table", "template", "html", "colgroup"}, clear=True)
            else:
                self.pop_to({"table", "template", "html"}, clear=True)
            if self.current().tag == "table" and tag in ("td", "th", "tr"):
                self.insert("tbody", {}, True)
            if self.current().tag in TABLE_SECTIONS and tag in ("td", "th"):
                self.insert("tr", {}, True)
            if self.current().tag == "table" and tag == "col":
                self.insert("colgroup", {}, True)
            node = self.insert(tag, attrs, tag != "col")
            if tag in MARKER_ELEMENTS:
                self.formatting.append(("marker", node))
            return node
        table_mode = self.in_table_mode()
        if tag == "table" and table_mode:
            self.pop_until({"table"})
            table_mode = self.in_table_mode()
        if tag == "form":
            if self.form is not None:
                return None
            if table_mode:
                self.form = self.insert(tag, attrs, False)
                return None
        if tag in CLOSES_P and self.in_scope({"p"}, BUTTON_SCOPE):
            self.pop_until({"p"})
        if tag == "table" and not table_mode and not self.quirks and self.in_scope({"p"}, BUTTON_SCOPE):
            self.pop_until({"p"})
        if tag in HEADINGS and self.current().tag in HEADINGS:
            self.pop()
        if tag in ("li", "dd", "dt"):
            siblings = {"li"} if tag == "li" else {"dd", "dt"}
            for node in reversed(self.stack):
                if node.tag in siblings:
                    self.pop_until({node.tag})
                    break
                if node.tag in SPECIAL and node.tag not in ("address", "div", "p"):
                    break
        if tag == "button" and self.in_scope({"button"}, SCOPE):
            self.pop_until({"button"})
        if tag in ("option", "optgroup") and self.current().tag == "option":
            self.pop()
        if tag in ("rp", "rt", "rb", "rtc") and self.in_scope({"ruby"}, SCOPE):
            # Generate implied end tags (for rp and rt, all but rtc).
            while self.current().tag in IMPLIED_END and not (tag in ("rp", "rt") and self.current().tag == "rtc"):
                self.pop()
        if tag == "a":
            earlier = next((entry for entry in reversed(self.after_last_marker()) if entry.tag == "a"), None)
            if earlier is not None:
                self.adoption_agency("a")
                if earlier in self.formatting:
                    self.formatting.remove(earlier)
                if earlier.index >= 0:
                    self._remove(earlier)
        if tag not in NO_RECONSTRUCT:
            self.reconstruct()
        if tag == "nobr" and self.in_scope({"nobr"}, SCOPE):
            self.adoption_agency("nobr")
            self.reconstruct()
        foster = self.current().tag in TABLE_CONTEXT and table_mode and tag not in TABLE_KEEPS
        void = tag in VOID_ELEMENTS
        node = self.insert(tag, attrs, not void, foster)
        if tag in FORMATTING:
            self.push_formatting(node)
        if tag in MARKER_ELEMENTS:
            self.formatting.append(("marker", node))
        if tag == "form":
            self.form = node
        return None if void else node

    def merge_attributes(self, tag: str, attrs: Dict[str, str]) -> None:
        """A later <html> or <body> start tag adds the attributes the element lacks."""
        target = self.html if tag == "html" or self.body is None else self.body
        for key, value in attrs.items():
            target.attrs.setdefault(key, value)

    def end(self, tag: str) -> None:
        if tag == "template":
            return  # no template element is ever open: its start tag is a cut tag
        if self.body is None:
            if tag == "head" and self.head is not None and self.head.index >= 0:
                self.pop_until({"head"})
            elif tag in ("body", "html", "br"):
                self.start_body()
            return
        if tag in ("body", "html", "br"):
            return  # </body> and </html> close no element
        if tag in FORMATTING:
            if not self.adoption_agency(tag):
                self.any_other_end(tag)
            return
        if tag == "form":
            # Implied end tags are generated, then the form element is removed from the stack;
            # other elements opened inside it stay open.
            node, self.form = self.form, None
            if node is not None and self.in_scope_node(node, SCOPE):
                while self.current().tag in IMPLIED_END:
                    self.pop()
                self._remove(node)
            return
        if tag == "p":
            if self.in_scope({"p"}, BUTTON_SCOPE):
                self.pop_until({"p"})
        elif tag == "li":
            if self.in_scope({"li"}, LIST_ITEM_SCOPE):
                self.pop_until({"li"})
        elif tag in HEADINGS:
            if self.in_scope(HEADINGS, SCOPE):
                self.pop_until(HEADINGS)
        elif tag in BLOCK_END_TAGS:
            if self.in_scope({tag}, SCOPE):
                self.pop_until({tag})
                if tag in MARKER_ELEMENTS:
                    self.clear_to_marker()
        elif tag in TABLE_CHILDREN or tag == "table":
            if self.in_scope({tag}, TABLE_SCOPE):
                self.pop_until({tag}, clear=True)
        else:
            self.any_other_end(tag)


def parse_html(markup: str) -> Tuple[TreeBuilder, bool, str]:
    """``(tree, truncated, cut)``: the document tree of ``markup``, whether the open-element
    limit cut it short, and the markup from the first cut tag to the end, or ``""`` when there
    is none (§4.3.3)."""
    s = markup.replace("\r\n", "\n").replace("\r", "\n")
    tree = TreeBuilder()
    state = {"truncated": False}
    i, n = 0, len(s)

    def text(data: str, node: Optional[Node] = None) -> None:
        if state["truncated"]:
            return
        try:
            tree.text(data, node)
        except _Limit:
            state["truncated"] = True

    def data(raw: str) -> None:
        """Text read in the data state. A character other than whitespace ends the initial
        insertion mode (a reference can give whitespace, and U+0000 is not whitespace).
        U+0000 in the data state is dropped by tree construction in every insertion mode."""
        decoded = decode_references(raw, False)
        if decoded.strip(_ASCII_WS):
            tree.initial = False
        text(decoded.replace("\0", ""))

    while i < n:
        lt = s.find("<", i)
        if lt < 0:
            data(s[i:])
            break
        if lt > i:
            data(s[i:lt])
        i = lt
        nxt = s[i + 1:i + 2]
        after = s[i + 2:i + 3]
        if s.startswith("<!--", i):
            if s.startswith("<!-->", i):
                i += 5
            elif s.startswith("<!--->", i):
                i += 6
            else:
                i = _comment_end(s, i)
        elif nxt in ("!", "?") or (nxt == "/" and after not in ALPHA and after not in ("", ">")):
            # A DOCTYPE or a bogus comment; either ends at the next ">".
            close = s.find(">", i + 2)
            end = n if close < 0 else close + 1
            if s[i + 2:i + 9].translate(_ASCII_LOWER) == "doctype":
                tree.doctype(s[i:end])
            i = end
        elif nxt == "/" and after == ">":
            i += 3
        elif nxt == "/" and after == "":
            tree.initial = False
            text("</")
            i = n
        elif nxt in ALPHA or (nxt == "/" and after in ALPHA):
            tag = _read_tag(s, i)
            if tag is None:
                break
            tree.initial = False
            i, name, attrs, _ = tag
            if nxt != "/" and name in CUT_TAGS:
                return tree, state["truncated"], s[lt:]
            node = None
            if state["truncated"]:
                # Past the limit nothing more is rendered, but <html> and <body> attributes
                # still apply to the whole document, and raw text still hides its markup.
                if nxt == "/":
                    continue
                if name in ("html", "body"):
                    tree.merge_attributes(name, attrs)
                if not (name in RAWTEXT_ELEMENTS or name in RCDATA_ELEMENTS or name in ("script", "plaintext")):
                    continue
            else:
                try:
                    if nxt == "/":
                        tree.end(name)
                        continue
                    node = tree.start(name, attrs)
                except _Limit:
                    state["truncated"] = True
                    continue
                if node is None:
                    continue
            if name == "plaintext":
                # The tree builder stays in "in body", so this text reconstructs the active
                # formatting elements like any other text (a hidden one stays hidden).
                text(s[i:].replace("\0", "\ufffd"))
                break
            if name in RAWTEXT_ELEMENTS or name in RCDATA_ELEMENTS or name == "script":
                stop = _script_end(s, i) if name == "script" else _raw_text_end(s, i, name)
                # U+0000 in RCDATA, RAWTEXT and script data is U+FFFD.
                content = s[i:stop].replace("\0", "\ufffd")
                text(decode_references(content, False) if name in RCDATA_ELEMENTS else content, node)
                end = _read_tag(s, stop) if stop < n else None
                if end is None:
                    break
                i = end[0]
                if node is not None and not state["truncated"] and tree.current() is node:
                    tree.pop()
        else:
            tree.initial = False
            text("<")
            i += 1
    return tree, state["truncated"], ""


# --- rendering ---------------------------------------------------------------------------

BLOCK = {"address", "article", "aside", "blockquote", "caption", "center", "dd", "details",
         "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1",
         "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre",
         "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
PARAGRAPH = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dl", "pre"}
_SPACE = re.compile(r"[ \t\n\r\f\v]+")
_LINK = re.compile(r"https?://", re.I)


@dataclass
class Rendering:
    text: str
    hidden: bool  # hidden content holding a non-White_Space character was left out
    truncated: bool  # the open-element limit stopped the rendering
    failed: bool = False  # an internal error: nothing was rendered


class _Renderer:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.current: List[str] = []
        self.depth = 0  # blockquote depth
        self.pre = 0
        self.anchors: List[Tuple[str, List[str]]] = []

    def _line(self, parts: List[str]) -> str:
        joined = "".join(parts)
        return joined.rstrip() if self.pre else joined.strip()

    def _prefix(self) -> str:
        return "> " * min(self.depth, MAX_QUOTE_DEPTH)

    def flush(self, blank_after: bool = False) -> None:
        line = self._line(self.current)
        self.current = []
        if line:
            self.lines.append(self._prefix() + line)
        if blank_after and not self.depth and self.lines and self.lines[-1] != "":
            self.lines.append("")

    def _flush_br(self) -> None:
        # A <br> ends the line even when it is empty, so consecutive breaks keep a blank line.
        line = self._line(self.current[:-1])
        self.current = []
        if line:
            self.lines.append(self._prefix() + line)
        elif not self.depth:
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

    def start(self, node: Node) -> None:
        tag = node.tag
        if tag == "br":
            self.current.append("\n")
            self._flush_br()
            return
        if tag == "hr":
            self.flush(blank_after=True)
            return
        if tag == "blockquote":
            self.flush(blank_after=True)
            self.depth += 1
        elif tag in BLOCK:
            self.flush(blank_after=tag in PARAGRAPH)
        if tag == "pre":
            self.pre += 1
        if tag == "a":
            self.anchors.append(((node.attrs.get("href") or "").strip(), []))

    def end(self, node: Node) -> None:
        tag = node.tag
        if tag == "a" and self.anchors:
            href, parts = self.anchors.pop()
            visible = _SPACE.sub(" ", "".join(parts)).strip()
            if visible and _LINK.match(href) and visible.rstrip("/") != href.rstrip("/"):
                self._write(f" <{href}>")
        if tag == "blockquote":
            self.flush()
            self.depth = max(0, self.depth - 1)
            self.flush(blank_after=True)
        elif tag in BLOCK:
            self.flush(blank_after=tag in PARAGRAPH)
        if tag == "pre" and self.pre:
            self.pre -= 1

    def data(self, data: str) -> None:
        if self.pre:
            for number, piece in enumerate(data.split("\n")):
                if number:
                    self.current.append("\n")
                    self._flush_br()
                self._write(piece)
            return
        text = _SPACE.sub(" ", data)
        if not text.strip() and self._ends_with_space():
            return
        self._write(text)

    def finish(self) -> str:
        self.flush()
        return _tidy(self.lines)


def _hides(node: Node) -> bool:
    """The element hides its content: the hidden attribute, a hiding inline style (the first
    style attribute), content a browser never renders, or a dialog without open."""
    attrs = node.attrs
    if "hidden" in attrs or node.tag in UNRENDERED_CONTENT:
        return True
    if node.tag == "dialog" and "open" not in attrs:
        return True
    style = attrs.get("style")
    return bool(style) and style_hides(style)


def _render(root: Node) -> Tuple[str, bool]:
    """Walk the tree in order, rendering visible text and noting hidden text. Iterative, so
    tree depth never reaches the recursion limit."""
    renderer = _Renderer()
    hidden_found = False
    # (item, excluded, hidden, entering); an element is pushed again with entering False so
    # that its end effects run after its children.
    pending: List[tuple] = [(root, False, False, True)]
    while pending:
        item, excluded, hidden, entering = pending.pop()
        if isinstance(item, Text):
            if excluded:
                continue
            if hidden:
                hidden_found = hidden_found or _counts_as_hidden(item.data)
            else:
                renderer.data(item.data)
            continue
        if not entering:
            renderer.end(item)
            continue
        excluded = excluded or item.tag in EXCLUDED_ELEMENTS
        hidden = hidden or _hides(item)
        if not (excluded or hidden) and item.tag != "#document":
            renderer.start(item)
            if item.tag not in VOID_ELEMENTS:
                pending.append((item, excluded, hidden, False))
        children = item.children
        summary = None
        closed_details = item.tag == "details" and "open" not in item.attrs
        if closed_details:
            # A details without open shows only its first summary child.
            summary = next((child for child in children
                            if isinstance(child, Node) and child.tag == "summary"), None)
        for child in reversed(children):
            pending.append((child, excluded, hidden or (closed_details and child is not summary), True))
    return renderer.finish(), hidden_found


def _counts_as_hidden(data: str) -> bool:
    """Hidden content counts when it holds a character other than White_Space and U+FFFD
    (the tokenizer's stand-in for U+0000)."""
    return bool(data.replace("\ufffd", "").strip(_WHITE_SPACE))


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


def render_html(markup: str) -> Rendering:
    """Render HTML as text (§4.3.3). Never raises. On an internal error nothing is rendered:
    the result says so and counts as hidden content, so that no unchecked text, hidden text
    included, reaches the object."""
    try:
        tree, truncated, cut = parse_html(markup)
        text, hidden = _render(tree.root)
        return Rendering(text, hidden or _counts_as_hidden(cut), truncated)
    except Exception:  # noqa: BLE001 - never a best-effort strip that could show hidden text
        return Rendering("", True, False, True)


def html_to_text(markup: str) -> Tuple[str, bool]:
    """Render HTML as text. Returns ``(text, hidden_content_found)``. Never raises."""
    result = render_html(markup)
    return result.text, result.hidden
