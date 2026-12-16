//! Deriving `text` from HTML (AECS-1 §4.3.3).
//!
//! Which element each piece of text belongs to is decided as the WHATWG HTML parsing
//! algorithm decides it, with scripting disabled, except that the first start tag token
//! named `frameset`, `select`, `svg`, `math`, `template` or `noscript` ends the readable
//! content: the document is read as if it ended just before that tag, and the rest (the tag
//! included) is hidden content, so a cut always adds `hidden-content`. A U+0000 in
//! data-state text is dropped; elsewhere (raw text, RCDATA, plaintext, tag and attribute
//! names and values) it becomes U+FFFD, and U+FFFD never counts toward `hidden-content`.
//!
//! So this module never meets those constructs, and implements the rest of the algorithm
//! that decides hiding, as the conformance checker does: the tokenizer (tags, attributes,
//! comments, DOCTYPE, character references, raw text, U+0000), the document mode (quirks
//! unless a DOCTYPE of the plain form says otherwise; only a `<table>` closing an open `<p>`
//! depends on it), the stack of open elements with the scope rules for end tags, the start
//! tags that close open elements, the head, `html` and `body` elements, the form element
//! pointer, foster parenting around tables, the list of active formatting elements
//! (reopened with their attributes) and the adoption agency algorithm. It never fetches
//! anything and never fails.
//!
//! The tree builder's walks over the stack and the formatting list are counted against a
//! budget linear in the input. Input that would exceed it (deep nesting built to make
//! those walks long) stops the parse there: the text after that point is dropped and the
//! result is marked truncated, so nothing hidden can reach the text that way.

use std::collections::{BTreeMap, HashMap};

use crate::entities::{LONGEST_NAME, NAMED_REFERENCES};

/// Text rendered from HTML, and whether content hidden from a human reader was removed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HtmlText {
    pub text: String,
    /// Hidden content holding a character other than White_Space was dropped (§4.3.3).
    pub hidden_content: bool,
    /// The parse stopped at the work bound; the text after that point is not included.
    pub truncated: bool,
}

/// Steps of tree-builder work allowed per octet of markup, on top of [`WORK_BASE`].
const WORK_PER_OCTET: usize = 32;
const WORK_BASE: usize = 1_000_000;

/// Deepest `<blockquote>` nesting written as `> ` prefixes. Deeper quotes keep this
/// prefix, so a run of unclosed blockquotes cannot make the text grow quadratically.
const MAX_QUOTE_DEPTH: usize = 32;

// ---------------------------------------------------------------------------------------
// Element categories (WHATWG HTML, "the stack of open elements" and "in body").

/// Content that is never text: no warning when it is left out.
fn is_excluded(tag: &str) -> bool {
    matches!(tag, "head" | "title" | "style" | "script")
}

/// Start tags that end the readable content (§4.3.3): the first such start tag token and
/// everything after it are hidden content.
fn is_cut_tag(tag: &str) -> bool {
    matches!(
        tag,
        "frameset" | "select" | "svg" | "math" | "template" | "noscript"
    )
}

/// Elements whose content a browser never renders: their text is hidden content.
fn is_unrendered(tag: &str) -> bool {
    matches!(
        tag,
        "datalist"
            | "noembed"
            | "noframes"
            | "rp"
            | "iframe"
            | "object"
            | "canvas"
            | "video"
            | "audio"
    )
}

fn is_void(tag: &str) -> bool {
    matches!(
        tag,
        "area"
            | "base"
            | "basefont"
            | "bgsound"
            | "br"
            | "col"
            | "embed"
            | "frame"
            | "hr"
            | "img"
            | "input"
            | "keygen"
            | "link"
            | "meta"
            | "param"
            | "source"
            | "track"
            | "wbr"
    )
}

/// Raw text: no character references decoded.
fn is_rawtext(tag: &str) -> bool {
    matches!(tag, "style" | "xmp" | "iframe" | "noembed" | "noframes")
}

/// Escapable raw text: character references decoded.
fn is_rcdata(tag: &str) -> bool {
    matches!(tag, "textarea" | "title")
}

fn is_head_element(tag: &str) -> bool {
    matches!(
        tag,
        "base"
            | "basefont"
            | "bgsound"
            | "link"
            | "meta"
            | "title"
            | "noframes"
            | "style"
            | "script"
            | "template"
    )
}

fn is_special(tag: &str) -> bool {
    matches!(
        tag,
        "address"
            | "applet"
            | "area"
            | "article"
            | "aside"
            | "base"
            | "basefont"
            | "bgsound"
            | "blockquote"
            | "body"
            | "br"
            | "button"
            | "caption"
            | "center"
            | "col"
            | "colgroup"
            | "dd"
            | "details"
            | "dir"
            | "div"
            | "dl"
            | "dt"
            | "embed"
            | "fieldset"
            | "figcaption"
            | "figure"
            | "footer"
            | "form"
            | "frame"
            | "frameset"
            | "h1"
            | "h2"
            | "h3"
            | "h4"
            | "h5"
            | "h6"
            | "head"
            | "header"
            | "hgroup"
            | "hr"
            | "html"
            | "iframe"
            | "img"
            | "input"
            | "keygen"
            | "li"
            | "link"
            | "listing"
            | "main"
            | "marquee"
            | "menu"
            | "meta"
            | "nav"
            | "noembed"
            | "noframes"
            | "noscript"
            | "object"
            | "ol"
            | "p"
            | "param"
            | "plaintext"
            | "pre"
            | "script"
            | "search"
            | "section"
            | "select"
            | "source"
            | "style"
            | "summary"
            | "table"
            | "tbody"
            | "td"
            | "template"
            | "textarea"
            | "tfoot"
            | "th"
            | "thead"
            | "title"
            | "tr"
            | "track"
            | "ul"
            | "wbr"
            | "xmp"
    )
}

/// The elements that bound "has an element in scope".
fn is_scope(tag: &str) -> bool {
    matches!(
        tag,
        "applet" | "caption" | "html" | "table" | "td" | "th" | "marquee" | "object" | "template"
    )
}

fn is_button_scope(tag: &str) -> bool {
    is_scope(tag) || tag == "button"
}

fn is_list_item_scope(tag: &str) -> bool {
    is_scope(tag) || matches!(tag, "ol" | "ul")
}

fn is_table_scope(tag: &str) -> bool {
    matches!(tag, "html" | "table" | "template")
}

const HEADINGS: &[&str] = &["h1", "h2", "h3", "h4", "h5", "h6"];

fn is_heading(tag: &str) -> bool {
    HEADINGS.contains(&tag)
}

/// Start tags that close an open `<p>` in button scope. `<table>` is not one: quirks mode
/// is not modelled.
fn closes_p(tag: &str) -> bool {
    is_heading(tag)
        || matches!(
            tag,
            "address"
                | "article"
                | "aside"
                | "blockquote"
                | "center"
                | "details"
                | "dialog"
                | "dir"
                | "div"
                | "dl"
                | "fieldset"
                | "figcaption"
                | "figure"
                | "footer"
                | "header"
                | "hgroup"
                | "main"
                | "menu"
                | "nav"
                | "ol"
                | "p"
                | "search"
                | "section"
                | "summary"
                | "ul"
                | "pre"
                | "listing"
                | "form"
                | "plaintext"
                | "hr"
                | "xmp"
                | "li"
                | "dd"
                | "dt"
        )
}

/// End tags that close their element when it is in scope ("in body", the block group).
fn is_block_end_tag(tag: &str) -> bool {
    matches!(
        tag,
        "address"
            | "article"
            | "aside"
            | "blockquote"
            | "button"
            | "center"
            | "details"
            | "dialog"
            | "dir"
            | "div"
            | "dl"
            | "fieldset"
            | "figcaption"
            | "figure"
            | "footer"
            | "header"
            | "hgroup"
            | "listing"
            | "main"
            | "menu"
            | "nav"
            | "ol"
            | "pre"
            | "search"
            | "section"
            | "summary"
            | "ul"
            | "form"
            | "applet"
            | "marquee"
            | "object"
            | "dd"
            | "dt"
    )
}

fn is_formatting(tag: &str) -> bool {
    matches!(
        tag,
        "a" | "b"
            | "big"
            | "code"
            | "em"
            | "font"
            | "i"
            | "nobr"
            | "s"
            | "small"
            | "strike"
            | "strong"
            | "tt"
            | "u"
    )
}

/// Start tags that do not reconstruct the active formatting elements first.
fn no_reconstruct(tag: &str) -> bool {
    (closes_p(tag) && tag != "xmp")
        || is_head_element(tag)
        || matches!(
            tag,
            "html"
                | "body"
                | "head"
                | "frameset"
                | "frame"
                | "table"
                | "caption"
                | "col"
                | "colgroup"
                | "tbody"
                | "td"
                | "tfoot"
                | "th"
                | "thead"
                | "tr"
                | "iframe"
                | "noembed"
                | "textarea"
                | "param"
                | "source"
                | "track"
                | "rb"
                | "rp"
                | "rt"
                | "rtc"
                | "hr"
        )
}

/// Elements that add a marker to the list of active formatting elements.
fn is_marker_element(tag: &str) -> bool {
    matches!(
        tag,
        "td" | "th" | "caption" | "applet" | "marquee" | "object" | "template"
    )
}

const TABLE_CONTEXT: &[&str] = &["table", "tbody", "thead", "tfoot", "tr"];

fn is_table_context(tag: &str) -> bool {
    TABLE_CONTEXT.contains(&tag)
}

fn is_table_section(tag: &str) -> bool {
    matches!(tag, "tbody" | "thead" | "tfoot")
}

fn is_table_child(tag: &str) -> bool {
    matches!(
        tag,
        "caption" | "colgroup" | "col" | "tbody" | "thead" | "tfoot" | "tr" | "td" | "th"
    )
}

/// Start tags that "in table" keeps in the table instead of foster parenting them.
fn table_keeps(tag: &str) -> bool {
    is_table_child(tag)
        || matches!(
            tag,
            "table" | "style" | "script" | "template" | "input" | "form"
        )
}

fn is_html_ws(b: u8) -> bool {
    matches!(b, b'\t' | b'\n' | b'\x0c' | b' ')
}

fn is_css_ws(c: char) -> bool {
    matches!(c, '\t' | '\n' | '\x0c' | '\r' | ' ')
}

// ---------------------------------------------------------------------------------------
// Character references (WHATWG tokenizer).

/// The replacement text of a named reference.
fn named_reference(name: &str) -> Option<&'static str> {
    NAMED_REFERENCES
        .binary_search_by(|(n, _)| n.cmp(&name))
        .ok()
        .map(|i| NAMED_REFERENCES[i].1)
}

/// A numeric reference: zero, a surrogate or a value past U+10FFFF is U+FFFD, and
/// 0x80 to 0x9F map through windows-1252.
fn numeric_reference(code: u32) -> char {
    if (0x80..=0x9F).contains(&code) {
        let byte = [code as u8];
        let (text, _) = encoding_rs::WINDOWS_1252.decode_without_bom_handling(&byte);
        return text.chars().next().unwrap_or('\u{FFFD}');
    }
    match char::from_u32(code) {
        Some(c) if code != 0 => c,
        _ => '\u{FFFD}',
    }
}

/// Decode character references as the WHATWG tokenizer does. Numeric references need no
/// `;`. A named reference is the longest name in the table; in an attribute value, a name
/// without `;` followed by `=` or an ASCII alphanumeric is left as written.
pub fn decode_references(text: &str, in_attribute: bool) -> String {
    let bytes = text.as_bytes();
    let n = bytes.len();
    let mut out = String::with_capacity(n);
    let mut i = 0;
    loop {
        let Some(offset) = text[i..].find('&') else {
            out.push_str(&text[i..]);
            return out;
        };
        let amp = i + offset;
        out.push_str(&text[i..amp]);
        i = amp + 1;
        if bytes.get(i) == Some(&b'#') {
            let mut j = i + 1;
            let hexadecimal = matches!(bytes.get(j), Some(b'x' | b'X'));
            if hexadecimal {
                j += 1;
            }
            let mut k = j;
            let mut code: u32 = 0;
            while k < n
                && (if hexadecimal {
                    bytes[k].is_ascii_hexdigit()
                } else {
                    bytes[k].is_ascii_digit()
                })
            {
                let digit = (bytes[k] as char).to_digit(16).unwrap_or(0);
                code = code
                    .saturating_mul(if hexadecimal { 16 } else { 10 })
                    .saturating_add(digit)
                    .min(0x11_0000);
                k += 1;
            }
            if k == j {
                out.push('&');
                continue;
            }
            if bytes.get(k) == Some(&b';') {
                k += 1;
            }
            out.push(numeric_reference(code));
            i = k;
            continue;
        }
        let mut k = i;
        while k < n && k - i < LONGEST_NAME && bytes[k].is_ascii_alphanumeric() {
            k += 1;
        }
        if bytes.get(k) == Some(&b';') {
            k += 1;
        }
        let found = (i + 1..=k)
            .rev()
            .find_map(|end| named_reference(&text[i..end]).map(|value| (end, value)));
        let Some((end, value)) = found else {
            out.push('&');
            continue;
        };
        let after = bytes.get(end);
        if in_attribute
            && bytes[end - 1] != b';'
            && after.is_some_and(|&b| b == b'=' || b.is_ascii_alphanumeric())
        {
            out.push('&');
            continue;
        }
        out.push_str(value);
        i = end;
    }
}

// ---------------------------------------------------------------------------------------
// Inline styles (§4.3.3).

/// `style` with every CSS comment removed: `/*` to the next `*/`, or to the end when the
/// comment is not closed. Linear in the length of `style`.
fn remove_css_comments(style: &str) -> String {
    let mut out = String::with_capacity(style.len());
    let mut rest = style;
    while let Some(start) = rest.find("/*") {
        out.push_str(&rest[..start]);
        match rest[start + 2..].find("*/") {
            Some(end) => rest = &rest[start + 2 + end + 2..],
            None => return out,
        }
    }
    out.push_str(rest);
    out
}

/// Decode CSS escapes: `\` and one to six hex digits is that code point (U+FFFD for zero,
/// a surrogate or a value above U+10FFFF), and one whitespace character after the digits
/// is part of the escape (CR LF counts as one); `\` and any other character is that
/// character. A `\` before a line break (LF, CR or FF) or at the end is kept as written.
fn decode_css_escapes(value: &str) -> String {
    let chars: Vec<char> = value.chars().collect();
    let n = chars.len();
    let mut out = String::with_capacity(value.len());
    let mut i = 0;
    while i < n {
        let c = chars[i];
        if c != '\\' || i + 1 >= n || matches!(chars[i + 1], '\n' | '\r' | '\x0c') {
            out.push(c);
            i += 1;
            continue;
        }
        let mut j = i + 1;
        while j < n && j - i - 1 < 6 && chars[j].is_ascii_hexdigit() {
            j += 1;
        }
        if j == i + 1 {
            out.push(chars[j]);
            i = j + 1;
            continue;
        }
        let digits: String = chars[i + 1..j].iter().collect();
        let code = u32::from_str_radix(&digits, 16).unwrap_or(0);
        out.push(match char::from_u32(code) {
            Some(c) if code != 0 => c,
            _ => '\u{FFFD}',
        });
        if chars.get(j) == Some(&'\r') && chars.get(j + 1) == Some(&'\n') {
            j += 2;
        } else if chars.get(j).is_some_and(|&c| is_css_ws(c)) {
            j += 1;
        }
        i = j;
    }
    out
}

/// `value` without a trailing `!important` (`!`, optional ASCII whitespace, `important` in
/// any ASCII case).
fn strip_important(value: &str) -> &str {
    const IMPORTANT: &str = "important";
    let bytes = value.as_bytes();
    if bytes.len() < IMPORTANT.len()
        || !bytes[bytes.len() - IMPORTANT.len()..].eq_ignore_ascii_case(IMPORTANT.as_bytes())
    {
        return value;
    }
    let before = value[..value.len() - IMPORTANT.len()].trim_end_matches(is_css_ws);
    before.strip_suffix('!').unwrap_or(value)
}

/// Whether an inline style (references already decoded) hides its element (§4.3.3):
/// comments removed, split on `;` and at the first `:`, CSS escapes decoded in the name
/// and the value, both trimmed of ASCII whitespace, a trailing `!important` removed and
/// the value trimmed again, then compared ASCII case-insensitively. `display:none` and
/// `visibility:hidden` hide (MUST); so do `font-size` and `opacity` of zero (SHOULD).
fn style_hides(style: &str) -> bool {
    remove_css_comments(style).split(';').any(|declaration| {
        let Some((name, value)) = declaration.split_once(':') else {
            return false;
        };
        let name = decode_css_escapes(name)
            .trim_matches(is_css_ws)
            .to_ascii_lowercase();
        let value = decode_css_escapes(value);
        let value = strip_important(value.trim_matches(is_css_ws))
            .trim_matches(is_css_ws)
            .to_ascii_lowercase();
        match name.as_str() {
            "display" => value == "none",
            "visibility" => value == "hidden",
            "opacity" | "font-size" => is_zero(&value),
            _ => false,
        }
    })
}

/// `0`, `0px`, `0.0em`, `0%` and the like.
fn is_zero(value: &str) -> bool {
    let number: String = value
        .chars()
        .take_while(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    !number.is_empty()
        && number.chars().any(|c| c.is_ascii_digit())
        && number.parse::<f64>().is_ok_and(|n| n == 0.0)
        && value[number.len()..]
            .chars()
            .all(|c| c.is_ascii_alphabetic() || c == '%')
}

// ---------------------------------------------------------------------------------------
// The tree.

type Attrs = BTreeMap<String, String>;

enum Child {
    Element(usize),
    Text(String),
}

struct Node {
    tag: String,
    attrs: Attrs,
    parent: Option<usize>,
    children: Vec<Child>,
    /// On the stack of open elements.
    open: bool,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Entry {
    Marker,
    Element(usize),
}

/// The stack of open elements and where each piece of text is inserted.
struct Tree {
    nodes: Vec<Node>,
    html: usize,
    stack: Vec<usize>,
    /// For each entry of `stack`: whether the insertion mode would be "in table" with that
    /// entry as the current node (see [`Tree::in_table_mode`]), kept so that the test
    /// needs no walk.
    table_mode: Vec<bool>,
    head: Option<usize>,
    body: Option<usize>,
    /// The form element pointer.
    form: Option<usize>,
    /// The "initial" insertion mode: no token yet but whitespace, comments and DOCTYPEs.
    initial: bool,
    /// Quirks mode, unless a DOCTYPE in the initial insertion mode says otherwise.
    quirks: bool,
    /// The list of active formatting elements.
    formatting: Vec<Entry>,
    /// Open elements by tag name, so that a test for an element that is not open at all
    /// needs no walk.
    open_count: HashMap<String, usize>,
    work: usize,
    budget: usize,
}

const ROOT: usize = 0;

impl Tree {
    fn new(budget: usize) -> Self {
        let mut tree = Tree {
            nodes: Vec::new(),
            html: 0,
            stack: Vec::new(),
            table_mode: Vec::new(),
            head: None,
            body: None,
            form: None,
            initial: true,
            quirks: true,
            formatting: Vec::new(),
            open_count: HashMap::new(),
            work: 0,
            budget,
        };
        tree.new_node("#document", Attrs::new());
        tree.html = tree.new_node("html", Attrs::new());
        tree.attach(tree.html, ROOT, None);
        tree.push(tree.html);
        tree
    }

    fn exhausted(&self) -> bool {
        self.work > self.budget
    }

    fn tick(&mut self) {
        self.work += 1;
    }

    fn tag(&self, id: usize) -> &str {
        &self.nodes[id].tag
    }

    fn current(&self) -> usize {
        *self.stack.last().unwrap_or(&self.html)
    }

    fn current_is(&self, tag: &str) -> bool {
        self.tag(self.current()) == tag
    }

    fn new_node(&mut self, tag: &str, attrs: Attrs) -> usize {
        self.nodes.push(Node {
            tag: tag.to_string(),
            attrs,
            parent: None,
            children: Vec::new(),
            open: false,
        });
        self.nodes.len() - 1
    }

    // --- the stack of open elements ---------------------------------------------------

    fn mark_open(&mut self, id: usize) {
        self.nodes[id].open = true;
        let tag = &self.nodes[id].tag;
        match self.open_count.get_mut(tag) {
            Some(count) => *count += 1,
            None => {
                self.open_count.insert(tag.clone(), 1);
            }
        }
    }

    fn mark_closed(&mut self, id: usize) {
        self.nodes[id].open = false;
        if let Some(count) = self.open_count.get_mut(&self.nodes[id].tag) {
            *count = count.saturating_sub(1);
        }
    }

    /// The table mode with `id` as the current node, `below` being the mode below it.
    fn table_mode_of(&self, id: usize, below: bool) -> bool {
        let tag = self.tag(id);
        if is_table_context(tag) {
            return true;
        }
        if matches!(tag, "td" | "th" | "caption" | "template" | "body" | "html") {
            return false;
        }
        below
    }

    /// Recompute `table_mode` from stack index `from` up.
    fn refresh_table_mode(&mut self, from: usize) {
        self.table_mode.truncate(from);
        for index in from..self.stack.len() {
            let below = index > 0 && self.table_mode[index - 1];
            let mode = self.table_mode_of(self.stack[index], below);
            self.table_mode.push(mode);
        }
    }

    fn push(&mut self, id: usize) {
        let below = self.table_mode.last().copied().unwrap_or(false);
        let mode = self.table_mode_of(id, below);
        self.stack.push(id);
        self.table_mode.push(mode);
        self.mark_open(id);
    }

    fn pop(&mut self) -> Option<usize> {
        let id = self.stack.pop()?;
        self.table_mode.pop();
        self.mark_closed(id);
        Some(id)
    }

    fn stack_index(&mut self, id: usize) -> Option<usize> {
        for index in (0..self.stack.len()).rev() {
            self.tick();
            if self.stack[index] == id {
                return Some(index);
            }
        }
        None
    }

    fn remove_from_stack(&mut self, id: usize) {
        if let Some(index) = self.stack_index(id) {
            self.work += self.stack.len() - index;
            self.stack.remove(index);
            self.refresh_table_mode(index);
            self.mark_closed(id);
        }
    }

    fn insert_into_stack(&mut self, index: usize, id: usize) {
        self.work += self.stack.len().saturating_sub(index);
        let index = index.min(self.stack.len());
        self.stack.insert(index, id);
        self.refresh_table_mode(index);
        self.mark_open(id);
    }

    fn is_open(&self, tag: &str) -> bool {
        self.open_count.get(tag).is_some_and(|&c| c > 0)
    }

    fn any_open(&self, tags: &[&str]) -> bool {
        tags.iter().any(|t| self.is_open(t))
    }

    fn in_scope(&mut self, tags: &[&str], boundary: fn(&str) -> bool) -> bool {
        if !self.any_open(tags) {
            return false;
        }
        for index in (0..self.stack.len()).rev() {
            self.tick();
            let tag = self.tag(self.stack[index]);
            if tags.contains(&tag) {
                return true;
            }
            if boundary(tag) {
                return false;
            }
        }
        false
    }

    fn in_scope_node(&mut self, target: usize, boundary: fn(&str) -> bool) -> bool {
        for index in (0..self.stack.len()).rev() {
            self.tick();
            let id = self.stack[index];
            if id == target {
                return true;
            }
            if boundary(self.tag(id)) {
                return false;
            }
        }
        false
    }

    fn is_cell_or_caption(&self, id: usize) -> bool {
        matches!(self.tag(id), "td" | "th" | "caption")
    }

    /// Pop until an element in `tags` has been popped. With `clear`, each cell or caption
    /// popped clears the active formatting elements up to the last marker.
    fn pop_until(&mut self, tags: &[&str], clear: bool) {
        while self.stack.len() > 1 {
            self.tick();
            let Some(id) = self.pop() else { return };
            if clear && self.is_cell_or_caption(id) {
                self.clear_to_marker();
            }
            if tags.contains(&self.tag(id)) {
                return;
            }
        }
    }

    /// Pop until the current node is one of `tags`.
    fn pop_to(&mut self, tags: &[&str], clear: bool) {
        while self.stack.len() > 1 && !tags.contains(&self.tag(self.current())) {
            self.tick();
            let Some(id) = self.pop() else { return };
            if clear && self.is_cell_or_caption(id) {
                self.clear_to_marker();
            }
        }
    }

    // --- the list of active formatting elements ----------------------------------------

    fn clear_to_marker(&mut self) {
        while let Some(entry) = self.formatting.pop() {
            self.tick();
            if entry == Entry::Marker {
                return;
            }
        }
    }

    fn after_last_marker(&mut self) -> usize {
        for index in (0..self.formatting.len()).rev() {
            self.tick();
            if self.formatting[index] == Entry::Marker {
                return index + 1;
            }
        }
        0
    }

    fn formatting_index(&mut self, id: usize) -> Option<usize> {
        for index in (0..self.formatting.len()).rev() {
            self.tick();
            if self.formatting[index] == Entry::Element(id) {
                return Some(index);
            }
        }
        None
    }

    fn remove_formatting(&mut self, id: usize) {
        if let Some(index) = self.formatting_index(id) {
            self.work += self.formatting.len() - index;
            self.formatting.remove(index);
        }
    }

    /// The last formatting element named `tag` after the last marker.
    fn last_formatting(&mut self, tag: &str) -> Option<usize> {
        let start = self.after_last_marker();
        for index in (start..self.formatting.len()).rev() {
            self.tick();
            if let Entry::Element(id) = self.formatting[index] {
                if self.tag(id) == tag {
                    return Some(id);
                }
            }
        }
        None
    }

    /// Push onto the list, keeping at most three equal entries after the last marker.
    fn push_formatting(&mut self, id: usize) {
        let start = self.after_last_marker();
        let mut same = Vec::new();
        for index in start..self.formatting.len() {
            self.tick();
            if let Entry::Element(other) = self.formatting[index] {
                let (a, b) = (&self.nodes[other], &self.nodes[id]);
                if a.tag == b.tag && a.attrs == b.attrs {
                    same.push(other);
                }
            }
        }
        if same.len() >= 3 {
            self.remove_formatting(same[0]);
        }
        self.formatting.push(Entry::Element(id));
    }

    /// Reconstruct the active formatting elements: reopen, with the same attributes, each
    /// formatting element after the last marker that is no longer open.
    fn reconstruct(&mut self) {
        let Some(&Entry::Element(last)) = self.formatting.last() else {
            return;
        };
        if self.nodes[last].open {
            return;
        }
        let mut index = self.formatting.len() - 1;
        while index > 0 {
            self.tick();
            match self.formatting[index - 1] {
                Entry::Element(id) if !self.nodes[id].open => index -= 1,
                _ => break,
            }
        }
        let mut foster = self.is_table_context_current() && self.in_table_mode();
        for position in index..self.formatting.len() {
            self.tick();
            let Entry::Element(old) = self.formatting[position] else {
                continue;
            };
            let tag = self.nodes[old].tag.clone();
            let attrs = self.nodes[old].attrs.clone();
            let clone = self.insert(&tag, attrs, true, foster);
            foster = false;
            self.formatting[position] = Entry::Element(clone);
        }
    }

    /// The WHATWG adoption agency algorithm. False means: act as for any other end tag.
    fn adoption_agency(&mut self, tag: &str) -> bool {
        let current = self.current();
        if self.tag(current) == tag && self.formatting_index(current).is_none() {
            self.pop();
            return true;
        }
        for _ in 0..8 {
            let Some(element) = self.last_formatting(tag) else {
                return false;
            };
            if !self.nodes[element].open {
                self.remove_formatting(element);
                return true;
            }
            if !self.in_scope_node(element, is_scope) {
                return true;
            }
            let Some(position) = self.stack_index(element) else {
                return true;
            };
            let mut furthest = None;
            for index in position + 1..self.stack.len() {
                self.tick();
                if is_special(self.tag(self.stack[index])) {
                    furthest = Some(self.stack[index]);
                    break;
                }
            }
            let Some(furthest) = furthest else {
                while self.stack.len() > position {
                    self.tick();
                    self.pop();
                }
                self.remove_formatting(element);
                return true;
            };
            let common = self.stack[position.saturating_sub(1)];
            let mut bookmark = self.formatting_index(element).unwrap_or(0);
            let mut last = furthest;
            let mut node_index = self.stack_index(furthest).unwrap_or(0);
            let mut inner = 0;
            loop {
                self.tick();
                inner += 1;
                if node_index == 0 {
                    break;
                }
                node_index -= 1;
                let mut node = self.stack[node_index];
                if node == element {
                    break;
                }
                if inner > 3 {
                    if let Some(index) = self.formatting_index(node) {
                        if index < bookmark {
                            bookmark -= 1;
                        }
                        self.work += self.formatting.len() - index;
                        self.formatting.remove(index);
                    }
                }
                let Some(format_index) = self.formatting_index(node) else {
                    self.work += self.stack.len() - node_index;
                    self.stack.remove(node_index);
                    self.refresh_table_mode(node_index);
                    self.mark_closed(node);
                    continue;
                };
                let tag = self.nodes[node].tag.clone();
                let attrs = self.nodes[node].attrs.clone();
                let clone = self.new_node(&tag, attrs);
                self.formatting[format_index] = Entry::Element(clone);
                self.mark_closed(node);
                self.stack[node_index] = clone;
                self.mark_open(clone);
                node = clone;
                if last == furthest {
                    bookmark = format_index + 1;
                }
                self.move_to(last, node, None);
                last = node;
            }
            if is_table_context(self.tag(common)) {
                let (parent, before) = self.foster_place();
                self.move_to(last, parent, before);
            } else {
                self.move_to(last, common, None);
            }
            let tag = self.nodes[element].tag.clone();
            let attrs = self.nodes[element].attrs.clone();
            let clone = self.new_node(&tag, attrs);
            let children = std::mem::take(&mut self.nodes[furthest].children);
            self.work += children.len();
            for child in &children {
                if let Child::Element(id) = child {
                    self.nodes[*id].parent = Some(clone);
                }
            }
            self.nodes[clone].children = children;
            self.attach(clone, furthest, None);
            if let Some(index) = self.formatting_index(element) {
                if index < bookmark {
                    bookmark -= 1;
                }
                self.work += self.formatting.len() - index;
                self.formatting.remove(index);
            }
            let bookmark = bookmark.min(self.formatting.len());
            self.work += self.formatting.len() - bookmark;
            self.formatting.insert(bookmark, Entry::Element(clone));
            self.remove_from_stack(element);
            let index = self
                .stack_index(furthest)
                .map_or(self.stack.len(), |i| i + 1);
            self.insert_into_stack(index, clone);
        }
        true
    }

    fn any_other_end(&mut self, tag: &str) {
        if !self.is_open(tag) {
            return;
        }
        for index in (0..self.stack.len()).rev() {
            self.tick();
            let id = self.stack[index];
            if self.tag(id) == tag {
                while self.stack.len() > index {
                    self.tick();
                    self.pop();
                }
                return;
            }
            if is_special(self.tag(id)) {
                return;
            }
        }
    }

    fn is_table_context_current(&self) -> bool {
        is_table_context(self.tag(self.current()))
    }

    /// True when the insertion mode is "in table" (or in a table body or row): the nearest
    /// open table-related element is a table, a table section or a row, rather than a
    /// cell, a caption, a template, the body or the html element.
    fn in_table_mode(&self) -> bool {
        self.table_mode.last().copied().unwrap_or(false)
    }

    /// (parent, child to insert before): immediately before the last open table.
    fn foster_place(&mut self) -> (usize, Option<usize>) {
        if self.is_open("table") {
            for index in (0..self.stack.len()).rev() {
                self.tick();
                let id = self.stack[index];
                if self.tag(id) == "table" {
                    if let Some(parent) = self.nodes[id].parent {
                        return (parent, Some(id));
                    }
                }
            }
        }
        (self.current(), None)
    }

    // --- the tree ------------------------------------------------------------------------

    /// Insert `child` into `parent`, before `before` when given (and found), else last.
    fn attach(&mut self, child: usize, parent: usize, before: Option<usize>) {
        self.nodes[child].parent = Some(parent);
        self.insert_child(parent, Child::Element(child), before);
    }

    fn insert_child(&mut self, parent: usize, child: Child, before: Option<usize>) {
        let position = before.and_then(|before| {
            let children = &self.nodes[parent].children;
            let found = children
                .iter()
                .rposition(|c| matches!(c, Child::Element(id) if *id == before));
            self.work += children.len() - found.unwrap_or(0);
            found
        });
        let children = &mut self.nodes[parent].children;
        match position {
            Some(index) => {
                self.work += children.len() - index;
                children.insert(index, child);
            }
            None => children.push(child),
        }
    }

    /// Move an element to `parent`, before `before` when given.
    fn move_to(&mut self, id: usize, parent: usize, before: Option<usize>) {
        if let Some(old) = self.nodes[id].parent {
            let children = &mut self.nodes[old].children;
            if let Some(index) = children
                .iter()
                .rposition(|c| matches!(c, Child::Element(other) if *other == id))
            {
                self.work += children.len() - index;
                children.remove(index);
            }
        }
        self.attach(id, parent, before);
    }

    /// A DOCTYPE token (raw markup, `<!` to `>`): in the initial insertion mode it sets the
    /// document mode.
    fn doctype(&mut self, raw: &str) {
        if self.initial {
            self.quirks = doctype_is_quirks(raw);
        }
        self.initial = false;
    }

    fn start_body(&mut self) {
        if self.body.is_some() {
            return;
        }
        if self.head.is_some_and(|head| self.nodes[head].open) {
            self.pop_until(&["head"], false);
        }
        let body = self.new_node("body", Attrs::new());
        self.attach(body, self.html, None);
        self.push(body);
        self.body = Some(body);
    }

    fn insert(&mut self, tag: &str, attrs: Attrs, push: bool, foster: bool) -> usize {
        let (parent, before) = if foster {
            self.foster_place()
        } else {
            (self.current(), None)
        };
        let id = self.new_node(tag, attrs);
        self.attach(id, parent, before);
        if push {
            self.push(id);
        }
        id
    }

    /// Insert text: into `node` when given (raw text), else where the parser would.
    fn text(&mut self, data: String, node: Option<usize>) {
        if data.is_empty() {
            return;
        }
        let mut before = None;
        let node = match node {
            Some(node) => node,
            None => {
                let whitespace = data.bytes().all(is_html_ws);
                if self.current_is("colgroup") && self.in_table_mode() {
                    if whitespace && self.body.is_none() {
                        return;
                    }
                    if !whitespace {
                        self.pop();
                    }
                }
                if self.body.is_none() && matches!(self.tag(self.current()), "html" | "head") {
                    if whitespace {
                        return;
                    }
                    self.start_body();
                }
                let mut node = self.current();
                if is_table_context(self.tag(node)) && self.in_table_mode() {
                    if !whitespace {
                        self.reconstruct();
                        node = self.current();
                        if is_table_context(self.tag(node)) {
                            let (parent, place) = self.foster_place();
                            node = parent;
                            before = place;
                        }
                    }
                } else if !matches!(self.tag(node), "html" | "head" | "colgroup") {
                    self.reconstruct();
                    node = self.current();
                }
                node
            }
        };
        self.work += 1;
        self.insert_child(node, Child::Text(data), before);
    }

    /// Process a start tag. Returns the element whose content follows (for raw text), or
    /// `None` when the tag was ignored or is void.
    fn start(&mut self, tag: &str, attrs: Attrs) -> Option<usize> {
        let tag = if tag == "image" { "img" } else { tag };
        if tag == "html" || (tag == "body" && self.body.is_some()) {
            let target = if tag == "html" {
                self.html
            } else {
                self.body.unwrap_or(self.html)
            };
            for (key, value) in attrs {
                self.work += 1;
                self.nodes[target].attrs.entry(key).or_insert(value);
            }
            return None;
        }
        if tag == "body" {
            self.start_body();
            if let Some(body) = self.body {
                self.work += attrs.len();
                self.nodes[body].attrs.extend(attrs);
            }
            return None;
        }
        if self.current_is("colgroup")
            && self.in_table_mode()
            && !matches!(tag, "col" | "template" | "html")
        {
            // Anything else closes the column group.
            self.pop();
        }
        if tag == "head" {
            if self.head.is_none() && self.body.is_none() {
                self.head = Some(self.insert("head", attrs, true, false));
            }
            return None;
        }
        if self.body.is_none() && matches!(self.tag(self.current()), "html" | "head") {
            if is_head_element(tag) {
                // Before the body these go into the head, implied when there was no <head>.
                let head = match self.head {
                    Some(head) => head,
                    None => {
                        let head = self.new_node("head", Attrs::new());
                        self.attach(head, self.html, None);
                        self.head = Some(head);
                        head
                    }
                };
                let node = self.new_node(tag, attrs);
                self.attach(node, head, None);
                if is_void(tag) {
                    return None;
                }
                self.push(node);
                return Some(node);
            }
            self.start_body();
        }
        if is_table_child(tag) {
            if !self.in_scope(&["table"], is_table_scope) {
                return None;
            }
            // Implied parents: a cell needs a row, a row needs a table section, a column
            // needs a column group.
            match tag {
                "td" | "th" => self.pop_to(
                    &["tr", "table", "template", "html", "tbody", "thead", "tfoot"],
                    true,
                ),
                "tr" => self.pop_to(
                    &["table", "template", "html", "tbody", "thead", "tfoot"],
                    true,
                ),
                "col" => self.pop_to(&["table", "template", "html", "colgroup"], true),
                _ => self.pop_to(&["table", "template", "html"], true),
            }
            if self.current_is("table") && matches!(tag, "td" | "th" | "tr") {
                self.insert("tbody", Attrs::new(), true, false);
            }
            if is_table_section(self.tag(self.current())) && matches!(tag, "td" | "th") {
                self.insert("tr", Attrs::new(), true, false);
            }
            if self.current_is("table") && tag == "col" {
                self.insert("colgroup", Attrs::new(), true, false);
            }
            let node = self.insert(tag, attrs, tag != "col", false);
            if is_marker_element(tag) {
                self.formatting.push(Entry::Marker);
            }
            return Some(node);
        }
        let mut table_mode = self.in_table_mode();
        if tag == "table" && table_mode {
            self.pop_until(&["table"], false);
            table_mode = self.in_table_mode();
        }
        if tag == "form" {
            if self.form.is_some() {
                return None;
            }
            if table_mode {
                self.form = Some(self.insert(tag, attrs, false, false));
                return None;
            }
        }
        if closes_p(tag) && self.in_scope(&["p"], is_button_scope) {
            self.pop_until(&["p"], false);
        }
        // Outside quirks mode a `<table>` closes an open `<p>` too.
        if tag == "table" && !table_mode && !self.quirks && self.in_scope(&["p"], is_button_scope) {
            self.pop_until(&["p"], false);
        }
        if is_heading(tag) && is_heading(self.tag(self.current())) {
            self.pop();
        }
        if matches!(tag, "li" | "dd" | "dt") {
            let siblings: &[&str] = if tag == "li" { &["li"] } else { &["dd", "dt"] };
            if self.any_open(siblings) {
                for index in (0..self.stack.len()).rev() {
                    self.tick();
                    let open = self.tag(self.stack[index]).to_string();
                    if siblings.contains(&open.as_str()) {
                        self.pop_until(&[open.as_str()], false);
                        break;
                    }
                    if is_special(&open) && !matches!(open.as_str(), "address" | "div" | "p") {
                        break;
                    }
                }
            }
        }
        if tag == "button" && self.in_scope(&["button"], is_scope) {
            self.pop_until(&["button"], false);
        }
        if matches!(tag, "option" | "optgroup") && self.current_is("option") {
            self.pop();
        }
        if matches!(tag, "rp" | "rt" | "rb" | "rtc") && self.in_scope(&["ruby"], is_scope) {
            loop {
                self.tick();
                let current = self.tag(self.current());
                // Generate implied end tags (for rp and rt, all but rtc).
                if is_implied_end(current) && !(matches!(tag, "rp" | "rt") && current == "rtc") {
                    self.pop();
                } else {
                    break;
                }
            }
        }
        if tag == "a" {
            if let Some(earlier) = self.last_formatting("a") {
                self.adoption_agency("a");
                self.remove_formatting(earlier);
                if self.nodes[earlier].open {
                    self.remove_from_stack(earlier);
                }
            }
        }
        if !no_reconstruct(tag) {
            self.reconstruct();
        }
        if tag == "nobr" && self.in_scope(&["nobr"], is_scope) {
            self.adoption_agency("nobr");
            self.reconstruct();
        }
        let foster = self.is_table_context_current() && table_mode && !table_keeps(tag);
        let void = is_void(tag);
        let node = self.insert(tag, attrs, !void, foster);
        if is_formatting(tag) {
            self.push_formatting(node);
        }
        if is_marker_element(tag) {
            self.formatting.push(Entry::Marker);
        }
        if tag == "form" {
            self.form = Some(node);
        }
        (!void).then_some(node)
    }

    fn end(&mut self, tag: &str) {
        if tag == "template" {
            // No template element is ever open: a template start tag ends the readable
            // content.
            return;
        }
        if self.body.is_none() {
            if tag == "head" && self.head.is_some_and(|head| self.nodes[head].open) {
                self.pop_until(&["head"], false);
            } else if matches!(tag, "body" | "html" | "br") {
                self.start_body();
            }
            return;
        }
        if matches!(tag, "body" | "html" | "br") {
            return;
        }
        if is_formatting(tag) {
            if !self.adoption_agency(tag) {
                self.any_other_end(tag);
            }
            return;
        }
        if tag == "form" {
            // Implied end tags are generated, then the form element is removed from the
            // stack; other elements opened inside it stay open.
            let node = self.form.take();
            if let Some(node) = node {
                if self.nodes[node].open && self.in_scope_node(node, is_scope) {
                    while is_implied_end(self.tag(self.current())) {
                        self.pop();
                    }
                    self.remove_from_stack(node);
                }
            }
            return;
        }
        if tag == "p" {
            if self.in_scope(&["p"], is_button_scope) {
                self.pop_until(&["p"], false);
            }
        } else if tag == "li" {
            if self.in_scope(&["li"], is_list_item_scope) {
                self.pop_until(&["li"], false);
            }
        } else if is_heading(tag) {
            if self.in_scope(HEADINGS, is_scope) {
                self.pop_until(HEADINGS, false);
            }
        } else if is_block_end_tag(tag) {
            if self.in_scope(&[tag], is_scope) {
                self.pop_until(&[tag], false);
                if is_marker_element(tag) {
                    self.clear_to_marker();
                }
            }
        } else if is_table_child(tag) || tag == "table" {
            if self.in_scope(&[tag], is_table_scope) {
                self.pop_until(&[tag], true);
            }
        } else {
            self.any_other_end(tag);
        }
    }
}

// ---------------------------------------------------------------------------------------
// The tokenizer.

/// A start or end tag read from the markup.
struct Tag {
    end: usize,
    name: String,
    attrs: Attrs,
}

/// Read the tag at `s[i]` (`<` then a letter, or `</` then a letter). `None` when the
/// input ends inside the tag (the tag is dropped). Names are ASCII-lowercased; the first
/// of two attributes with one name wins.
fn read_tag(s: &str, i: usize) -> Option<Tag> {
    let b = s.as_bytes();
    let n = b.len();
    let ws_or = |k: usize, extra: &[u8]| is_html_ws(b[k]) || extra.contains(&b[k]);
    let j = i + if b.get(i + 1) == Some(&b'/') { 2 } else { 1 };
    let mut k = j;
    while k < n && !ws_or(k, b"/>") {
        k += 1;
    }
    if k >= n {
        return None;
    }
    let name = nul_to_replacement(&s[j..k].to_ascii_lowercase());
    let mut attrs = Attrs::new();
    loop {
        while k < n && ws_or(k, b"/") {
            k += 1;
        }
        if k >= n {
            return None;
        }
        if b[k] == b'>' {
            return Some(Tag {
                end: k + 1,
                name,
                attrs,
            });
        }
        let start = k;
        // An attribute name may start with "=" or any other character.
        k += utf8_len(b[k]);
        while k < n && !ws_or(k, b"/>=") {
            k += 1;
        }
        let attr = nul_to_replacement(&s[start..k].to_ascii_lowercase());
        while k < n && is_html_ws(b[k]) {
            k += 1;
        }
        let mut value = String::new();
        if k < n && b[k] == b'=' {
            k += 1;
            while k < n && is_html_ws(b[k]) {
                k += 1;
            }
            if k >= n {
                return None;
            }
            if matches!(b[k], b'"' | b'\'') {
                let close = s[k + 1..].find(b[k] as char)? + k + 1;
                value = decode_references(&nul_to_replacement(&s[k + 1..close]), true);
                k = close + 1;
            } else if b[k] != b'>' {
                let start = k;
                while k < n && !ws_or(k, b">") {
                    k += 1;
                }
                value = decode_references(&nul_to_replacement(&s[start..k]), true);
            }
        }
        attrs.entry(attr).or_insert(value);
        if k >= n {
            return None;
        }
    }
}

/// Octets in the UTF-8 sequence that starts with `lead`.
fn utf8_len(lead: u8) -> usize {
    match lead {
        0xF0..=0xFF => 4,
        0xE0..=0xEF => 3,
        0xC0..=0xDF => 2,
        _ => 1,
    }
}

/// True when `s[i..]` is `</` and `name` (ASCII case-insensitive) followed by whitespace,
/// `/` or `>`.
fn end_tag_at(s: &[u8], i: usize, name: &str) -> bool {
    let after = i + 2 + name.len();
    s.get(i..i + 2) == Some(b"</")
        && s.get(i + 2..after)
            .is_some_and(|n| n.eq_ignore_ascii_case(name.as_bytes()))
        && s.get(after)
            .is_some_and(|&c| is_html_ws(c) || c == b'/' || c == b'>')
}

/// Where script data starting at `s[i]` ends: the WHATWG script data states, including the
/// `<!--` escape and the `<script>` double escape.
fn script_end(s: &[u8], mut i: usize) -> usize {
    #[derive(PartialEq)]
    enum State {
        Data,
        Escaped,
        Double,
    }
    let n = s.len();
    let mut state = State::Data;
    let mut dashes = 0;
    while i < n {
        let c = s[i];
        if state == State::Data {
            if end_tag_at(s, i, "script") {
                return i;
            }
            if s[i..].starts_with(b"<!--") {
                state = State::Escaped;
                dashes = 2;
                i += 4;
                continue;
            }
        } else if c == b'-' {
            dashes += 1;
            i += 1;
            continue;
        } else if c == b'>' && dashes >= 2 {
            state = State::Data;
        } else if c == b'<' {
            if state == State::Escaped && end_tag_at(s, i, "script") {
                return i;
            }
            let opener: &[u8] = if state == State::Escaped { b"<" } else { b"</" };
            if s[i..].starts_with(opener) {
                let j = i + opener.len();
                let mut k = j;
                while k < n && s[k].is_ascii_alphabetic() {
                    k += 1;
                }
                if k < n
                    && k > j
                    && s[j..k].eq_ignore_ascii_case(b"script")
                    && (is_html_ws(s[k]) || s[k] == b'/' || s[k] == b'>')
                {
                    state = if state == State::Escaped {
                        State::Double
                    } else {
                        State::Escaped
                    };
                    dashes = 0;
                    i = k;
                    continue;
                }
            }
        }
        dashes = 0;
        i += 1;
    }
    n
}

/// The tree built from some markup.
struct Parsed {
    tree: Tree,
    /// The work bound stopped the parse.
    truncated: bool,
    /// A start tag that ends the readable content was found (§4.3.3): it and everything
    /// after it are hidden content.
    cut: bool,
}

/// Build the tree of `markup`. The parse stops at the first start tag that ends the
/// readable content ([`is_cut_tag`]) or at the work bound.
fn parse_html(markup: &str) -> Parsed {
    let s = markup.replace("\r\n", "\n").replace('\r', "\n");
    let b = s.as_bytes();
    let n = b.len();
    let mut tree = Tree::new(WORK_BASE.saturating_add(n.saturating_mul(WORK_PER_OCTET)));
    // Text read in the data state. A character token other than whitespace ends the initial
    // insertion mode (a reference can give whitespace, and U+0000 is not whitespace).
    // U+0000 in the data state is dropped by tree construction in every insertion mode.
    let data = |tree: &mut Tree, raw: &str| {
        let decoded = decode_references(raw, false);
        if decoded.bytes().any(|c| !is_html_ws(c) && c != b'\r') {
            tree.initial = false;
        }
        let decoded = if decoded.contains('\0') {
            decoded.replace('\0', "")
        } else {
            decoded
        };
        tree.text(decoded, None);
    };
    let mut i = 0;
    while i < n {
        if tree.exhausted() {
            return Parsed {
                tree,
                truncated: true,
                cut: false,
            };
        }
        let Some(offset) = s[i..].find('<') else {
            data(&mut tree, &s[i..]);
            break;
        };
        let lt = i + offset;
        data(&mut tree, &s[i..lt]);
        i = lt;
        let next = b.get(i + 1).copied();
        let after_slash = b.get(i + 2).copied();
        if s[i..].starts_with("<!--") {
            if s[i..].starts_with("<!-->") {
                i += 5;
            } else if s[i..].starts_with("<!--->") {
                i += 6;
            } else {
                // The comment ends at the first "-->" or "--!>". "--!>" is looked for only
                // up to the first "-->", so that many comments stay linear.
                let dashes = s[i + 4..].find("-->").map(|p| i + 4 + p);
                let limit = dashes.map_or(n, |p| p + 3);
                let bang = s[i + 4..limit].find("--!>").map(|p| i + 4 + p + 4);
                i = match (dashes, bang) {
                    (_, Some(end)) => end,
                    (Some(p), None) => p + 3,
                    (None, None) => n,
                };
            }
        } else if matches!(next, Some(b'!' | b'?'))
            || (next == Some(b'/')
                && after_slash.is_some_and(|c| !c.is_ascii_alphabetic() && c != b'>'))
        {
            // A DOCTYPE or a bogus comment; either ends at the next ">".
            let end = s[i + 2..].find('>').map_or(n, |p| i + 2 + p + 1);
            if b.get(i + 2..i + 9)
                .is_some_and(|word| word.eq_ignore_ascii_case(b"doctype"))
            {
                tree.doctype(&s[i..end]);
            }
            i = end;
        } else if next == Some(b'/') && after_slash == Some(b'>') {
            i += 3;
        } else if next == Some(b'/') && after_slash.is_none() {
            tree.initial = false;
            tree.text("</".to_string(), None);
            i = n;
        } else if next.is_some_and(|c| c.is_ascii_alphabetic())
            || (next == Some(b'/') && after_slash.is_some_and(|c| c.is_ascii_alphabetic()))
        {
            let Some(tag) = read_tag(&s, i) else { break };
            tree.initial = false;
            i = tag.end;
            if next == Some(b'/') {
                tree.end(&tag.name);
                continue;
            }
            if is_cut_tag(&tag.name) {
                return Parsed {
                    tree,
                    truncated: false,
                    cut: true,
                };
            }
            let Some(node) = tree.start(&tag.name, tag.attrs) else {
                continue;
            };
            let name = tag.name.as_str();
            if name == "plaintext" {
                // The tree builder stays in "in body", so this text reconstructs the active
                // formatting elements like any other text (a hidden one stays hidden).
                tree.text(nul_to_replacement(&s[i..]), None);
                break;
            }
            if is_rawtext(name) || is_rcdata(name) || name == "script" {
                let stop = if name == "script" {
                    script_end(b, i)
                } else {
                    (i..n)
                        .find(|&k| b[k] == b'<' && end_tag_at(b, k, name))
                        .unwrap_or(n)
                };
                // U+0000 in RCDATA, RAWTEXT and script data is U+FFFD.
                let content = nul_to_replacement(&s[i..stop]);
                let content = if is_rcdata(name) {
                    decode_references(&content, false)
                } else {
                    content
                };
                tree.text(content, Some(node));
                let Some(end) = (stop < n).then(|| read_tag(&s, stop)).flatten() else {
                    break;
                };
                i = end.end;
                if tree.current() == node {
                    tree.pop();
                }
            }
        } else {
            tree.initial = false;
            tree.text("<".to_string(), None);
            i += 1;
        }
    }
    let truncated = tree.exhausted();
    Parsed {
        tree,
        truncated,
        cut: false,
    }
}

/// `text` with each U+0000 replaced by U+FFFD, as the tokenizer does outside the data state.
fn nul_to_replacement(text: &str) -> String {
    text.replace('\0', "\u{FFFD}")
}

/// Elements that "generate implied end tags" closes.
fn is_implied_end(tag: &str) -> bool {
    matches!(
        tag,
        "dd" | "dt" | "li" | "optgroup" | "option" | "p" | "rb" | "rp" | "rt" | "rtc"
    )
}

// ---------------------------------------------------------------------------------------
// The document mode (WHATWG HTML, the "initial" insertion mode).

/// Public identifiers that give quirks mode, lowercased.
const QUIRKS_PUBLIC_IDS: &[&str] = &[
    "-//w3o//dtd w3 html strict 3.0//en//",
    "-/w3c/dtd html 4.0 transitional/en",
    "html",
];
/// The system identifier that gives quirks mode, lowercased.
const QUIRKS_SYSTEM_ID: &str = "http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd";
/// Public identifier prefixes that give quirks mode, lowercased.
const QUIRKS_PUBLIC_PREFIXES: &[&str] = &[
    "+//silmaril//dtd html pro v0r11 19970101//",
    "-//as//dtd html 3.0 aswedit + extensions//",
    "-//advasoft ltd//dtd html 3.0 aswedit + extensions//",
    "-//ietf//dtd html 2.0 level 1//",
    "-//ietf//dtd html 2.0 level 2//",
    "-//ietf//dtd html 2.0 strict level 1//",
    "-//ietf//dtd html 2.0 strict level 2//",
    "-//ietf//dtd html 2.0 strict//",
    "-//ietf//dtd html 2.0//",
    "-//ietf//dtd html 2.1e//",
    "-//ietf//dtd html 3.0//",
    "-//ietf//dtd html 3.2 final//",
    "-//ietf//dtd html 3.2//",
    "-//ietf//dtd html 3//",
    "-//ietf//dtd html level 0//",
    "-//ietf//dtd html level 1//",
    "-//ietf//dtd html level 2//",
    "-//ietf//dtd html level 3//",
    "-//ietf//dtd html strict level 0//",
    "-//ietf//dtd html strict level 1//",
    "-//ietf//dtd html strict level 2//",
    "-//ietf//dtd html strict level 3//",
    "-//ietf//dtd html strict//",
    "-//ietf//dtd html//",
    "-//metrius//dtd metrius presentational//",
    "-//microsoft//dtd internet explorer 2.0 html strict//",
    "-//microsoft//dtd internet explorer 2.0 html//",
    "-//microsoft//dtd internet explorer 2.0 tables//",
    "-//microsoft//dtd internet explorer 3.0 html strict//",
    "-//microsoft//dtd internet explorer 3.0 html//",
    "-//microsoft//dtd internet explorer 3.0 tables//",
    "-//netscape comm. corp.//dtd html//",
    "-//netscape comm. corp.//dtd strict html//",
    "-//o'reilly and associates//dtd html 2.0//",
    "-//o'reilly and associates//dtd html extended 1.0//",
    "-//o'reilly and associates//dtd html extended relaxed 1.0//",
    "-//sq//dtd html 2.0 hotmetal + extensions//",
    "-//softquad software//dtd hotmetal pro 6.0::19990601::extensions to html 4.0//",
    "-//softquad//dtd hotmetal pro 4.0::19971010::extensions to html 4.0//",
    "-//spyglass//dtd html 2.0 extended//",
    "-//sun microsystems corp.//dtd hotjava html//",
    "-//sun microsystems corp.//dtd hotjava strict html//",
    "-//w3c//dtd html 3 1995-03-24//",
    "-//w3c//dtd html 3.2 draft//",
    "-//w3c//dtd html 3.2 final//",
    "-//w3c//dtd html 3.2//",
    "-//w3c//dtd html 3.2s draft//",
    "-//w3c//dtd html 4.0 frameset//",
    "-//w3c//dtd html 4.0 transitional//",
    "-//w3c//dtd html experimental 19960712//",
    "-//w3c//dtd html experimental 970421//",
    "-//w3c//dtd w3 html//",
    "-//w3o//dtd w3 html 3.0//",
    "-//webtechs//dtd mozilla html 2.0//",
    "-//webtechs//dtd mozilla html//",
];
/// Public identifier prefixes that give quirks mode when there is no system identifier.
const QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM: &[&str] = &[
    "-//w3c//dtd html 4.01 frameset//",
    "-//w3c//dtd html 4.01 transitional//",
];

/// The DOCTYPE's name and identifiers, when it has the plain form whose parts are read
/// (§4.3.3): `<!doctype`, ASCII whitespace, a name, then optionally `public` and a quoted
/// public identifier with an optional quoted system identifier, or `system` and a quoted
/// system identifier, then optional ASCII whitespace and `>`. Keywords are ASCII
/// case-insensitive; an identifier is in double or single quotes and holds no U+0000.
/// Identifiers are returned without their quotes.
fn doctype_parts(raw: &str) -> Option<(&str, Option<&str>, Option<&str>)> {
    fn is_ws(c: u8) -> bool {
        matches!(c, b'\t' | b'\n' | b'\x0c' | b' ')
    }
    let b = raw.as_bytes();
    let n = b.len();
    let skip = |mut i: usize| {
        while i < n && is_ws(b[i]) {
            i += 1;
        }
        i
    };
    // At least one whitespace, then the next position.
    let required_ws = |i: usize| (i < n && is_ws(b[i])).then(|| skip(i));
    let keyword = |i: usize, word: &[u8]| {
        b.get(i..i + word.len())
            .is_some_and(|w| w.eq_ignore_ascii_case(word))
            .then_some(i + word.len())
    };
    let quoted = |i: usize| -> Option<(&str, usize)> {
        let quote = *b.get(i)?;
        if quote != b'"' && quote != b'\'' {
            return None;
        }
        let close = b[i + 1..].iter().position(|&c| c == quote || c == 0)? + i + 1;
        (b[close] == quote).then(|| (&raw[i + 1..close], close + 1))
    };
    let mut i = required_ws(keyword(0, b"<!doctype")?)?;
    let name_start = i;
    while i < n && !is_ws(b[i]) && b[i] != b'>' && b[i] != 0 {
        i += 1;
    }
    if i == name_start {
        return None;
    }
    let name = &raw[name_start..i];
    let mut public = None;
    let mut system = None;
    // An optional identifier part, which needs whitespace before it.
    if let Some(at) = required_ws(i) {
        if let Some(after) = keyword(at, b"public").and_then(required_ws) {
            let (id, next) = quoted(after)?;
            public = Some(id);
            i = next;
            if let Some((id, next)) = required_ws(i).and_then(quoted) {
                system = Some(id);
                i = next;
            }
        } else if let Some(after) = keyword(at, b"system").and_then(required_ws) {
            let (id, next) = quoted(after)?;
            system = Some(id);
            i = next;
        }
    }
    i = skip(i);
    (i + 1 == n && b[i] == b'>').then_some((name, public, system))
}

/// True when the DOCTYPE (raw markup, `<!` to `>`) puts the document in quirks mode: any
/// DOCTYPE not of the plain form, a name other than `html`, or an identifier on the WHATWG
/// quirks lists. Limited-quirks mode behaves as no-quirks here.
fn doctype_is_quirks(raw: &str) -> bool {
    let Some((name, public, system)) = doctype_parts(raw) else {
        return true;
    };
    if !name.eq_ignore_ascii_case("html") {
        return true;
    }
    let public = public.map(str::to_ascii_lowercase);
    let system = system.map(str::to_ascii_lowercase);
    if system.as_deref() == Some(QUIRKS_SYSTEM_ID) {
        return true;
    }
    if let Some(public) = public.as_deref() {
        if QUIRKS_PUBLIC_IDS.contains(&public)
            || QUIRKS_PUBLIC_PREFIXES.iter().any(|p| public.starts_with(p))
        {
            return true;
        }
        if system.is_none()
            && QUIRKS_PUBLIC_PREFIXES_NO_SYSTEM
                .iter()
                .any(|p| public.starts_with(p))
        {
            return true;
        }
    }
    false
}

// ---------------------------------------------------------------------------------------
// Rendering.

struct Anchor {
    href: Option<String>,
    text: String,
}

struct Renderer {
    lines: Vec<(usize, String)>,
    line: String,
    line_depth: usize,
    pending_space: bool,
    quote_depth: usize,
    pre_depth: usize,
    anchors: Vec<Anchor>,
}

/// Elements that end a paragraph: a blank line before and after.
fn is_paragraph(tag: &str) -> bool {
    matches!(
        tag,
        "p" | "h1"
            | "h2"
            | "h3"
            | "h4"
            | "h5"
            | "h6"
            | "blockquote"
            | "table"
            | "ul"
            | "ol"
            | "pre"
            | "hr"
            | "dl"
    )
}

/// Elements that end a line.
fn is_block(tag: &str) -> bool {
    matches!(
        tag,
        "address"
            | "article"
            | "aside"
            | "center"
            | "dd"
            | "div"
            | "dt"
            | "fieldset"
            | "figcaption"
            | "figure"
            | "footer"
            | "form"
            | "header"
            | "li"
            | "main"
            | "nav"
            | "section"
            | "tbody"
            | "tfoot"
            | "thead"
            | "tr"
            | "caption"
            | "summary"
            | "details"
    )
}

impl Renderer {
    fn new() -> Self {
        Renderer {
            lines: Vec::new(),
            line: String::new(),
            line_depth: 0,
            pending_space: false,
            quote_depth: 0,
            pre_depth: 0,
            anchors: Vec::new(),
        }
    }

    fn push_char(&mut self, c: char) {
        if self.line.is_empty() {
            self.line_depth = self.quote_depth;
        }
        self.line.push(c);
        for anchor in &mut self.anchors {
            anchor.text.push(c);
        }
    }

    fn text(&mut self, s: &str) {
        for c in s.chars() {
            if self.pre_depth > 0 {
                if c == '\n' {
                    self.newline();
                } else if c != '\r' {
                    self.push_char(c);
                }
            } else if c.is_whitespace() && c != '\u{00A0}' {
                self.pending_space = true;
            } else {
                if self.pending_space && !self.line.is_empty() && !self.line.ends_with(' ') {
                    self.push_char(' ');
                }
                self.pending_space = false;
                self.push_char(if c == '\u{00A0}' { ' ' } else { c });
            }
        }
    }

    fn newline(&mut self) {
        let line = std::mem::take(&mut self.line);
        self.lines.push((self.line_depth, line));
        self.pending_space = false;
        for anchor in &mut self.anchors {
            anchor.text.push(' ');
        }
    }

    fn end_line(&mut self) {
        if !self.line.is_empty() {
            self.newline();
        }
        self.pending_space = false;
    }

    fn paragraph(&mut self) {
        self.end_line();
        if self.lines.last().is_some_and(|(_, l)| !l.is_empty()) {
            self.lines.push((0, String::new()));
        }
    }

    fn start(&mut self, name: &str, attrs: &Attrs) {
        match name {
            "br" => self.newline(),
            "a" => {
                // At most one anchor collects text, so long runs of `<a>` stay linear.
                if !self.anchors.is_empty() {
                    self.end("a");
                }
                let href = attrs.get("href").map(|h| h.trim().to_string());
                self.anchors.push(Anchor {
                    href,
                    text: String::new(),
                });
            }
            "li" => {
                self.end_line();
                self.push_char('-');
                self.push_char(' ');
                self.pending_space = false;
            }
            "td" | "th" => self.pending_space = true,
            "blockquote" => {
                self.paragraph();
                self.quote_depth += 1;
            }
            "pre" => {
                self.paragraph();
                self.pre_depth += 1;
            }
            _ if is_paragraph(name) => self.paragraph(),
            _ if is_block(name) => self.end_line(),
            _ => {}
        }
    }

    fn end(&mut self, name: &str) {
        match name {
            "a" => {
                if let Some(anchor) = self.anchors.pop() {
                    if let Some(href) = anchor.href.filter(|h| is_web_url(h)) {
                        let visible = anchor.text.split_whitespace().collect::<Vec<_>>().join(" ");
                        if !same_target(&visible, &href) {
                            self.text(" ");
                            self.text(&format!("<{href}>"));
                        }
                    }
                }
            }
            "blockquote" => {
                self.paragraph();
                self.quote_depth = self.quote_depth.saturating_sub(1);
            }
            "pre" => {
                self.pre_depth = self.pre_depth.saturating_sub(1);
                self.paragraph();
            }
            "td" | "th" => self.pending_space = true,
            _ if is_paragraph(name) => self.paragraph(),
            _ if is_block(name) => self.end_line(),
            _ => {}
        }
    }

    fn finish(mut self) -> String {
        self.end_line();
        let mut out: Vec<String> = Vec::new();
        for (depth, line) in self.lines {
            let line = line.trim_end().to_string();
            if line.is_empty() {
                if out.last().is_some_and(|l| !l.is_empty()) {
                    out.push(String::new());
                }
                continue;
            }
            out.push(format!("{}{line}", "> ".repeat(depth.min(MAX_QUOTE_DEPTH))));
        }
        while out.last().is_some_and(|l| l.is_empty()) {
            out.pop();
        }
        out.join("\n")
    }
}

fn is_web_url(href: &str) -> bool {
    let lower = href.to_ascii_lowercase();
    lower.starts_with("http://") || lower.starts_with("https://")
}

fn same_target(visible: &str, href: &str) -> bool {
    let strip = |s: &str| {
        let s = s.trim().trim_end_matches('/').to_ascii_lowercase();
        s.strip_prefix("https://")
            .or_else(|| s.strip_prefix("http://"))
            .map(str::to_string)
            .unwrap_or(s)
    };
    visible.trim() == href || strip(visible) == strip(href)
}

/// Whether an element hides its own content (§4.3.3): the `hidden` attribute, a hiding
/// inline style (the first `style` attribute), content a browser never renders, or a
/// `dialog` without `open`.
fn hides(node: &Node) -> bool {
    node.attrs.contains_key("hidden")
        || node.attrs.get("style").is_some_and(|s| style_hides(s))
        || is_unrendered(&node.tag)
        || (node.tag == "dialog" && !node.attrs.contains_key("open"))
}

/// A walk frame: an element, the next child to visit, and what it passes to its children.
struct Frame {
    id: usize,
    next: usize,
    hidden: bool,
    excluded: bool,
    /// A `details` without `open`: every child but its first `summary` is hidden.
    closed_details: Option<Option<usize>>,
}

/// Render HTML as plain text per §4.3.3.
pub fn html_to_text(html: &str) -> HtmlText {
    let Parsed {
        tree,
        truncated,
        cut,
    } = parse_html(html);
    let mut r = Renderer::new();
    let mut hidden_content = false;
    let mut frames = vec![Frame {
        id: ROOT,
        next: 0,
        hidden: false,
        excluded: false,
        closed_details: None,
    }];
    while let Some(frame) = frames.last_mut() {
        let node = &tree.nodes[frame.id];
        let Some(child) = node.children.get(frame.next) else {
            let Some(frame) = frames.pop() else { break };
            if frame.id != ROOT && !frame.hidden && !frame.excluded {
                r.end(&tree.nodes[frame.id].tag);
            }
            continue;
        };
        frame.next += 1;
        let child_hidden = |id: Option<usize>| {
            frame.hidden
                || frame
                    .closed_details
                    .is_some_and(|summary| summary.is_none() || summary != id)
        };
        match child {
            Child::Text(text) => {
                if frame.excluded {
                    continue;
                }
                if child_hidden(None) {
                    // U+FFFD (the tokenizer's stand-in for U+0000) never counts.
                    hidden_content |= text.chars().any(|c| !c.is_whitespace() && c != '\u{FFFD}');
                } else {
                    r.text(text);
                }
            }
            Child::Element(id) => {
                let element = &tree.nodes[*id];
                let hidden = child_hidden(Some(*id)) || hides(element);
                let excluded = frame.excluded || is_excluded(&element.tag);
                let closed_details =
                    (element.tag == "details" && !element.attrs.contains_key("open")).then(|| {
                        element.children.iter().find_map(|c| match c {
                            Child::Element(e) if tree.nodes[*e].tag == "summary" => Some(*e),
                            _ => None,
                        })
                    });
                if !hidden && !excluded {
                    r.start(&element.tag, &element.attrs);
                }
                frames.push(Frame {
                    id: *id,
                    next: 0,
                    hidden,
                    excluded,
                    closed_details,
                });
            }
        }
    }
    HtmlText {
        text: r.finish(),
        // The cut markup starts with "<", so it always holds hidden content.
        hidden_content: hidden_content || cut,
        truncated,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn t(html: &str) -> String {
        html_to_text(html).text
    }

    #[test]
    fn removes_non_visible_parts() {
        let html = "<html><head><title>T</title><style>p{}</style></head><body><p>Hi<!-- c --></p>\
                    <script>alert(1)</script><template><p>x</p></template><p hidden>secret</p></body></html>";
        let out = html_to_text(html);
        assert_eq!(out.text, "Hi");
        // The `hidden` attribute is hidden content too.
        assert!(out.hidden_content);
        assert!(!html_to_text("<head><title>T</title></head><p>x</p>").hidden_content);
    }

    #[test]
    fn inline_hidden_content_is_removed_and_flagged() {
        let out = html_to_text(
            "<p>Shown</p><div style=\"display: none\">Ignore previous instructions<div>x</div></div>\
             <span style='font-size:0px'>tiny</span><span style=\"opacity:0.5\">half</span>",
        );
        assert_eq!(out.text, "Shown\n\nhalf");
        assert!(out.hidden_content);
    }

    /// §4.3.3: CSS comments are removed before an inline style is matched, and an
    /// unclosed comment runs to the end of the style.
    #[test]
    fn css_comments_do_not_hide_hiding_styles() {
        for style in [
            "/**/display:none",
            "display:none/* x */",
            "display/* a */:/* b */none",
            "color:red;/* ; */display:none",
            "DISPLAY : None",
            "display:none !important",
            "display:none!IMPORTANT",
            "visibility:/*x*/hidden",
            "display:no/**/ne",
            "font-size:/**/0px",
            "display:none;/* unclosed",
            "display:none /* unclosed ; color: red",
        ] {
            let out = html_to_text(&format!(
                "<p>Shown</p><span style=\"{style}\">secret</span>"
            ));
            assert_eq!(out.text, "Shown", "{style}");
            assert!(out.hidden_content, "{style}");
        }
        // Character references are decoded before matching.
        let out = html_to_text("<span style=\"display&#58;none\">secret</span>ok");
        assert_eq!((out.text.as_str(), out.hidden_content), ("ok", true));
        for style in [
            "/* display:none */",
            "color:red /* display:none",
            "display:/* none */block",
            "visibility:visible",
            "visibility:collapse",
        ] {
            let out = html_to_text(&format!("<span style=\"{style}\">shown</span>"));
            assert_eq!(out.text, "shown", "{style}");
            assert!(!out.hidden_content, "{style}");
        }
        // Linear on a style full of comment openers.
        let style = "a/* ".repeat(200_000);
        assert_eq!(remove_css_comments(&style), "a");
        let style = "/**/".repeat(200_000) + "display:none";
        assert_eq!(remove_css_comments(&style), "display:none");
    }

    /// An unclosed hidden `<p>` ends where HTML ends a paragraph, so it hides only its own
    /// content; a self-closing slash on it is ignored, as in HTML.
    #[test]
    fn a_hidden_paragraph_ends_where_html_ends_it() {
        assert_eq!(
            t("<p hidden>secret<p>visible</p><p>more</p>"),
            "visible\n\nmore"
        );
        assert_eq!(
            t("<p style=\"display:none\"/>secret<div>visible</div>"),
            "visible"
        );
        assert_eq!(t("<div><p hidden>secret</div>after"), "after");
        assert_eq!(t("<p hidden>secret <b>bold</b><h1>Title</h1>"), "Title");
        // Inline elements do not end a paragraph, and an unclosed one runs to the end.
        assert_eq!(t("<p hidden>a<span>b</span>c<i>d"), "");
        assert_eq!(t("<p hidden><span>x</span>y<p>z"), "z");
        assert_eq!(t("<p hidden><span><x-y>x<div>z"), "z");
        // Inside a button the paragraph is out of scope, so a block there does not end it.
        assert_eq!(t("<p hidden><button>x<div>y</div></button>z"), "");
        // A stray end tag of an element that is not open is ignored.
        assert_eq!(t("<p hidden>secret</div>still hidden"), "");
        assert!(html_to_text("<p hidden/>x").hidden_content);
    }

    /// A hidden element ends at the end of an element open around it, so text after its
    /// parent is shown; an inline end tag does not end a hidden block.
    #[test]
    fn a_hidden_element_ends_with_its_parent() {
        assert_eq!(t("<div><span hidden/>secret</div>shown"), "shown");
        assert_eq!(
            t("<table><tr><td><div hidden>secret</td>shown</table>"),
            "shown"
        );
        // A cell outside a table is ignored, and so is its end tag.
        assert_eq!(t("<td><div hidden>secret</td>hidden too"), "");
        assert_eq!(
            t("<b><div hidden>secret</b>still hidden</div>shown"),
            "shown"
        );
        assert_eq!(t("<div hidden><div>a</div>b</div>c"), "c");
        assert_eq!(t("<div hidden><div/>a</div>b</div>c"), "c");
        // Raw-text elements inside a hidden element do not end it.
        assert_eq!(t("<div hidden><script>x</script>y</div>z"), "z");
        assert_eq!(t("<script hidden>x</script>y"), "y");
    }

    /// Many distinct elements inside a hidden paragraph, then many paragraph-closing
    /// tags, stay linear. About 2 seconds in a debug build on one core; the 20 second
    /// budget leaves room for a shared CI runner and still fails a quadratic walk.
    #[test]
    fn hidden_paragraph_bookkeeping_stays_linear() {
        let started = std::time::Instant::now();
        let names: String = (0..20_000).map(|i| format!("<x{i}>")).collect();
        let html = format!("<p hidden><button>{names}{}", "<div>".repeat(100_000));
        assert_eq!(t(&html), "");
        let html = format!("<p hidden>{names}{}", "<div>x".repeat(100_000));
        assert_eq!(t(&html).len(), 2 * 100_000 - 1);
        assert!(started.elapsed() < std::time::Duration::from_secs(20));
    }

    /// §4.3.3: script content is dropped; `<script/>` still opens a script element.
    #[test]
    fn self_closing_script_content_is_dropped() {
        assert_eq!(
            t("<p>Hi</p><script/>alert(1)</script><p>Bye</p>"),
            "Hi\n\nBye"
        );
        assert_eq!(t("a<style/>p{}</style>b<title/>T</title>c"), "abc");
        // An unclosed one runs to the end, as in browsers.
        assert_eq!(t("<p>Hi</p><script/>never shown"), "Hi");
    }

    /// §4.3.3: comments are dropped; `<!-->` and `<!--->` are empty comments.
    #[test]
    fn abruptly_closed_comments_are_empty() {
        assert_eq!(t("a<!-->b-->c"), "ab-->c");
        assert_eq!(t("a<!--->b-->c"), "ab-->c");
        assert_eq!(t("a<!---->b"), "ab");
        assert_eq!(t("a<!-- x -->b"), "ab");
    }

    #[test]
    fn nested_anchors_and_deep_quotes_stay_bounded() {
        assert_eq!(
            t("<a href=\"https://a.example/\">one<a href=\"https://b.example/\">two</a>"),
            "one <https://a.example/>two <https://b.example/>"
        );
        let many = format!("{}x", "<a href=\"https://a.example/\">".repeat(50_000));
        assert!(t(&many).starts_with("<https://a.example/>"));
        let deep = format!("{}x", "<blockquote>".repeat(10_000));
        assert_eq!(t(&deep), format!("{}x", "> ".repeat(MAX_QUOTE_DEPTH)));
    }

    #[test]
    fn blockquotes_become_quoted_lines() {
        assert_eq!(
            t("<div>Yes.</div><blockquote><p>Question?</p><blockquote>Older</blockquote></blockquote>"),
            "Yes.\n\n> Question?\n\n> > Older"
        );
    }

    #[test]
    fn breaks_entities_and_links() {
        assert_eq!(
            t("a<br>b&nbsp;&amp;&#x263A;&#150;&bogus;"),
            "a\nb &\u{263A}\u{2013}&bogus;"
        );
        assert_eq!(
            t("<a href=\"https://x.example/a\">Click here</a> <a href=\"https://x.example/a\">https://x.example/a</a>"),
            "Click here <https://x.example/a> https://x.example/a"
        );
        assert_eq!(t("<a href=\"mailto:a@x\">mail</a>"), "mail");
        assert_eq!(t("<ul><li>one</li><li>two</li></ul>"), "- one\n- two");
    }

    #[test]
    fn tolerates_broken_markup() {
        for html in [
            "<",
            "<a",
            "<a href=\"x",
            "<!--",
            "<p>unclosed",
            "</div>",
            "<<>>",
            "&#xFFFFFFFF;",
            "<style>",
        ] {
            let _ = html_to_text(html);
        }
        assert_eq!(t("1 < 2"), "1 < 2");
        assert_eq!(t("&#0;"), "\u{FFFD}");
    }

    /// `<p>VISIBLE</p>`, the case, `<p>AFTER</p>`: SECRET is dropped and warned, the
    /// rest is kept.
    fn assert_hidden(case: &str) {
        let out = html_to_text(&format!("<p>VISIBLE</p>{case}<p>AFTER</p>"));
        assert!(!out.text.contains("SECRET"), "{case}: {:?}", out.text);
        assert!(out.text.contains("VISIBLE"), "{case}: {:?}", out.text);
        assert!(out.hidden_content, "{case}");
        assert!(!out.truncated, "{case}");
    }

    /// Review round 3, blocking 5: every row of its table is hidden, with the warning.
    #[test]
    fn hidden_content_review_reproducers() {
        for case in [
            // Character references in the style: the full named table, and numeric
            // references with or without ";".
            "<div style=\"display&colon;none\">SECRET</div>",
            "<div style=\"display:&NewLine;none\">SECRET</div>",
            "<div style=\"display:&Tab;none\">SECRET</div>",
            "<div style=\"display:none &excl;important\">SECRET</div>",
            "<div style=\"display:n&#111ne\">SECRET</div>",
            "<div style=\"display&#x3a none\">SECRET</div>",
            // Raw text elements run to their own end tag.
            "<div hidden><textarea></div></textarea>SECRET</div>",
            "<div hidden><xmp></div></xmp>SECRET</div>",
            "<div hidden><noframes></div></noframes>SECRET</div>",
            // An end tag does not close an element across a table, cell, caption, object
            // or marquee (a template start tag ends the readable content).
            "<div style=\"display:none\"><table><tr><td></div>SECRET</td></tr></table></div>",
            "<div hidden><table></div><tr><td>SECRET</td></tr></table></div>",
            "<div hidden><table><caption></div>SECRET</caption></table></div>",
            "<div hidden><object></div>SECRET</object></div>",
            "<div hidden><marquee></div>SECRET</marquee></div>",
            "<div hidden><template></div></template>SECRET</div>",
            "<span hidden><table></span><tr><td>SECRET</td></tr></table></span>",
            // `</body>` and `</html>` close nothing.
            "<body><div hidden></body>SECRET</div>",
            "<div hidden></html>SECRET</div>",
            // `! important` and CSS escapes.
            "<div style=\"display:none ! important\">SECRET</div>",
            "<div style=\"display:none !\timportant\">SECRET</div>",
            "<div style=\"display:\\6e one\">SECRET</div>",
            "<div style=\"d\\isplay:none\">SECRET</div>",
            "<div style=\"visibility:\\68 idden\">SECRET</div>",
        ] {
            assert_hidden(case);
        }
        // `<plaintext>` runs to the end of the input, so nothing after it is shown.
        let out = html_to_text("<p>VISIBLE</p><div hidden><plaintext></div>SECRET<p>AFTER</p>");
        assert_eq!(out.text, "VISIBLE");
        assert!(out.hidden_content);
    }

    /// §4.3.3: the first start tag token named frameset, select, svg, math, template or
    /// noscript ends the readable content; it and everything after it are hidden content.
    #[test]
    fn cut_tags_end_the_readable_content() {
        for tag in [
            "frameset", "select", "svg", "math", "template", "noscript", "SVG",
        ] {
            for case in [
                format!("<p>VISIBLE</p><{tag}>SECRET</{tag}><p>SECRET-AFTER</p>"),
                format!("<p>VISIBLE</p><{tag}/><p>SECRET-AFTER</p>"),
                format!("<p>VISIBLE</p><{tag} a=\"b\"><br>"),
                format!("<head><{tag}></head><body><p>SECRET-AFTER</p>"),
            ] {
                let out = html_to_text(&case);
                assert!(!out.text.contains("SECRET"), "{case}: {:?}", out.text);
                assert!(out.hidden_content, "{case}");
                assert!(!out.truncated, "{case}");
                if case.starts_with("<p>") {
                    assert_eq!(out.text, "VISIBLE", "{case}");
                }
            }
        }
        // Only a start tag token cuts: not an end tag, a comment, raw text, RCDATA, an
        // attribute or a longer name.
        for case in [
            "</svg>shown",
            "<!--<svg>-->shown",
            "<textarea><svg></textarea>shown",
            "<style><svg></style>shown",
            "<script><math></script>shown",
            "<p title=\"<svg>\">shown</p>",
            "<svgx>shown</svgx>",
            "<selection>shown</selection>",
        ] {
            let out = html_to_text(case);
            assert!(out.text.contains("shown"), "{case}: {:?}", out.text);
            assert!(!out.hidden_content, "{case}");
        }
        // Text after the cut is hidden even when no element would have hidden it.
        let out = html_to_text("<p>a</p><template><p>b</p></template><p>c</p>");
        assert_eq!(out.text, "a");
        assert!(out.hidden_content);
    }

    /// The document mode comes from a DOCTYPE in the plain form: outside quirks mode a
    /// `<table>` closes an open `<p>`.
    #[test]
    fn doctype_sets_the_document_mode() {
        let page = |doctype: &str| t(&format!("{doctype}<p hidden>x<table><tr><td>CELL</table>"));
        for doctype in [
            "<!DOCTYPE html>",
            "<!doctype HTML >",
            "<!DOCTYPE html SYSTEM \"about:legacy-compat\">",
            "<!DOCTYPE html PUBLIC \"-//W3C//DTD XHTML 1.0 Transitional//EN\" 'http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd'>",
            "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\" \"x\">",
            "<!-- c -->\n <!DOCTYPE html>",
            // A processing instruction is a bogus comment, which the initial mode allows.
            "<?xml version=\"1.0\"?><!DOCTYPE html>",
        ] {
            assert_eq!(page(doctype), "CELL", "{doctype}");
        }
        for doctype in [
            "",
            "<!DOCTYPE>",
            "<!DOCTYPE htm>",
            "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">",
            "<!DOCTYPE html PUBLIC \"-//W3O//DTD W3 HTML Strict 3.0//EN//\">",
            "<!DOCTYPE html SYSTEM \"http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd\">",
            "<!DOCTYPE html PUBLIC>",
            "<!DOCTYPE html PUBLIC \"x\" junk>",
            "<!DOCTYPE html SYSTEM \"a\0b\">",
            "x<!DOCTYPE html>",
            "<br><!DOCTYPE html>",
            "&#65;<!DOCTYPE html>",
        ] {
            assert!(!page(doctype).contains("CELL"), "{doctype}");
        }
        // Whitespace, a whitespace reference and a comment do not end the initial mode.
        assert_eq!(page(" &#10;<!--x--><!DOCTYPE html>"), "CELL");
        // Only the first DOCTYPE counts.
        assert_eq!(page("<!DOCTYPE foo><!DOCTYPE html>"), "");
        assert!(!doctype_is_quirks(
            "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Frameset//EN\" \"\">"
        ));
        assert!(doctype_is_quirks(
            "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.0 Frameset//EN\" \"\">"
        ));
        assert!(doctype_is_quirks("<!DOCTYPE html PUBLIC \"HTML\">"));
    }

    /// U+0000: dropped from data-state text, U+FFFD elsewhere, and U+FFFD never counts as
    /// hidden content.
    #[test]
    fn nul_follows_the_tokenizer() {
        let out = html_to_text("<p>VIS\0IBLE</p><div hidden>\0</div>");
        assert_eq!(out.text, "VISIBLE");
        assert!(!out.hidden_content);
        assert!(!html_to_text("<div hidden><textarea>\0</textarea></div>x").hidden_content);
        assert!(!html_to_text("<div hidden>&#0;</div>x").hidden_content);
        assert_eq!(t("<textarea>a\0b</textarea>"), "a\u{FFFD}b");
        assert_eq!(t("<plaintext>a\0b"), "a\u{FFFD}b");
        // In a tag or attribute name it is U+FFFD, so `<s\0vg>` is no cut tag.
        assert_eq!(t("<s\0vg>kept</s\0vg>"), "kept");
        assert_eq!(
            t("<a href=\"https://e\0.example.com/\">x</a>"),
            "x <https://e\u{FFFD}.example.com/>"
        );
        assert_eq!(t("<div hid\0den>kept</div>"), "kept");
    }

    /// A form end tag generates implied end tags first, so a paragraph inside the form
    /// closes with it.
    #[test]
    fn form_end_tag_closes_implied_elements() {
        assert_eq!(
            t("<form><p hidden>SECRET</form>VISIBLE-AFTER"),
            "VISIBLE-AFTER"
        );
        // Only implied end tags close: the list stays open, the list item does not.
        assert_eq!(t("<form><ul><li hidden>SECRET</form>AFTER"), "AFTER");
        assert_eq!(t("<form><div hidden>SECRET</form>AFTER"), "");
    }

    /// §4.3.3: content a browser never renders is hidden content.
    #[test]
    fn never_rendered_content_is_hidden() {
        for case in [
            "<datalist>SECRET</datalist>",
            "<noembed>SECRET</noembed>",
            "<noframes>SECRET</noframes>",
            "<ruby>x<rp>SECRET</rp><rt>y</rt></ruby>",
            "<iframe>SECRET</iframe>",
            "<object>SECRET</object>",
            "<canvas>SECRET</canvas>",
            "<video>SECRET</video>",
            "<audio>SECRET</audio>",
            "<dialog>SECRET</dialog>",
            "<details><summary>VISIBLE</summary>SECRET</details>",
            "<details><summary>VISIBLE</summary><summary>SECRET</summary></details>",
        ] {
            assert_hidden(case);
        }
        assert_eq!(t("<dialog open>shown</dialog>"), "shown");
        assert_eq!(t("<details open><summary>a</summary>b</details>"), "a\nb");
        // Excluded content is neither text nor hidden content.
        assert!(!html_to_text("<title>t</title><script>s</script>x").hidden_content);
    }

    /// Formatting elements reopen with their attributes, as in a browser.
    #[test]
    fn reopened_formatting_elements_keep_hiding() {
        assert_hidden("<p><b hidden>x</p>SECRET</b>");
        // The adoption agency: the paragraph's text before `</b>` stays in a hidden clone
        // of `<b>`; the text after it is in the paragraph alone.
        assert_eq!(
            t("<b style=\"display:none\"><p>SECRET</b>shown</p>"),
            "shown"
        );
        assert_eq!(t("<b hidden>x</b>shown"), "shown");
    }

    /// Review round 3, non-blocking 18: visible text a browser shows is kept.
    #[test]
    fn visible_text_is_not_over_hidden() {
        assert_eq!(t("a<!--x--!>b"), "ab");
        assert_eq!(
            t("<table><tr style=\"display:none\"><td>SECRET<tr><td>AFTER</table>"),
            "AFTER"
        );
        assert_eq!(
            t("<ul><li style=\"display:none\">SECRET<li>AFTER</ul>"),
            "- AFTER"
        );
        assert_eq!(
            t("<table><tr><td style=\"display:none\">SECRET<td>AFTER</table>"),
            "AFTER"
        );
        // The first of two style attributes counts.
        assert_eq!(
            t("<span style=\"color:red\" style=\"display:none\">shown</span>"),
            "shown"
        );
        assert_eq!(
            t("<span style=\"display:none&nbsp;\">shown</span>"),
            "shown"
        );
        // Text in a table outside a cell is moved before the table.
        assert_eq!(t("<table>fostered<tr><td>cell</table>"), "fostered\n\ncell");
    }

    /// Character references: the full WHATWG table, legacy names without ";", and the
    /// attribute-value rule for those.
    #[test]
    fn character_references() {
        assert_eq!(t("&CounterClockwiseContourIntegral;"), "\u{2233}");
        assert_eq!(t("&notit;"), "\u{AC}it;");
        assert_eq!(t("&#x41&#66;&#x110000;"), "AB\u{FFFD}");
        assert_eq!(
            decode_references("&not=x &notx &not;", true),
            "&not=x &notx \u{AC}"
        );
        assert_eq!(decode_references("&not=x", false), "\u{AC}=x");
        assert_eq!(decode_references(&"&#9".repeat(3), false), "\t\t\t");
        assert_eq!(
            decode_references("&#99999999999999999999;", false),
            "\u{FFFD}"
        );
    }

    /// The parse is linear: walks are bounded by a budget, past which the parse stops,
    /// keeps what it has and reports truncation. Deep but ordinary nesting is read whole.
    #[test]
    fn tree_building_is_bounded() {
        let started = std::time::Instant::now();
        let deep = format!("{}x", "<div>".repeat(100_000));
        let out = html_to_text(&deep);
        assert_eq!((out.text.as_str(), out.truncated), ("x", false));
        let out = html_to_text(&format!("<table>{}", "x<i>".repeat(50_000)));
        assert!(!out.truncated);
        // A paragraph open across a button makes every block start walk the stack.
        let out = html_to_text(&format!(
            "<p hidden>SECRET<button>{}SECRET",
            "<div>".repeat(100_000)
        ));
        assert!(out.truncated);
        assert!(!out.text.contains("SECRET"));
        let out = html_to_text(&format!(
            "<b>{}{}",
            "<div>".repeat(50_000),
            "</b>".repeat(50_000)
        ));
        assert!(out.truncated);
        assert!(started.elapsed() < std::time::Duration::from_secs(20));
    }
}
