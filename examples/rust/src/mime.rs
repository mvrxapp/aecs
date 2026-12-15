//! A minimal, tolerant MIME reader for AECS-1 §4.2 and §4.3.2: header fields, encoded
//! words, parameters, transfer and charset decoding, and body selection. It never
//! panics and never fails: problems become warnings.

use std::collections::{HashMap, HashSet};

use base64::alphabet;
use base64::engine::general_purpose::{GeneralPurpose, GeneralPurposeConfig};
use base64::engine::DecodePaddingMode;
use base64::Engine as _;

use crate::content::to_lf;
use crate::html::html_to_text;
use crate::threading::strip_id;

/// Deepest MIME nesting followed; a deeper multipart becomes one attachment.
pub const MAX_DEPTH: usize = 32;
/// Most MIME parts read from one message; the rest are dropped.
pub const MAX_PARTS: usize = 4096;
/// Most octets of header fields (field and continuation lines) read from one header
/// section, the message's or a part's (§4.3.2).
pub const MAX_HEADER_BYTES: usize = 256 * 1024;
/// Most header fields read from one header section (§4.3.2).
pub const MAX_HEADER_FIELDS: usize = 2000;

/// Headers RFC 5322 or MIME allows only once in a message or part header (§4.2).
pub const SINGLE_INSTANCE: &[&str] = &[
    "from",
    "sender",
    "reply-to",
    "to",
    "cc",
    "bcc",
    "subject",
    "date",
    "message-id",
    "in-reply-to",
    "references",
    "mime-version",
    "content-type",
    "content-transfer-encoding",
    "content-disposition",
];

/// Whether a single-instance header occurs more than once in `headers` (§4.2).
pub fn has_duplicate(headers: &[Header]) -> bool {
    SINGLE_INSTANCE
        .iter()
        .any(|name| headers.iter().filter(|h| h.name == *name).count() > 1)
}

/// Problems found while reading, in the order first seen.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Problems {
    pub charset_fallback: bool,
    pub malformed_mime: bool,
    pub duplicate_header: bool,
    pub body_truncated: bool,
    pub hidden_content: bool,
    pub alternative_mismatch: bool,
}

/// One header field: its lowercased name and its unfolded, trimmed value.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Header {
    pub name: String,
    pub value: String,
}

/// Lines of `bytes`, each without its line ending, with the byte offset where it starts.
fn lines(bytes: &[u8]) -> impl Iterator<Item = (usize, &[u8])> {
    let mut start = 0;
    std::iter::from_fn(move || {
        if start > bytes.len() || (start == bytes.len() && start > 0 && bytes[start - 1] == b'\n') {
            return None;
        }
        let begin = start;
        let end = bytes[begin..]
            .iter()
            .position(|&b| b == b'\n')
            .map_or(bytes.len(), |p| begin + p);
        start = end + 1;
        let mut line = &bytes[begin..end];
        if line.last() == Some(&b'\r') {
            line = &line[..line.len() - 1];
        }
        Some((begin, line))
    })
}

/// Split a part into its header section and body at the first empty line.
pub fn split_header_body(bytes: &[u8]) -> (&[u8], &[u8]) {
    for (start, line) in lines(bytes) {
        if line.is_empty() {
            let after = bytes[start..]
                .iter()
                .position(|&b| b == b'\n')
                .map_or(bytes.len(), |p| start + p + 1);
            return (&bytes[..start], &bytes[after..]);
        }
    }
    (bytes, &[])
}

/// Decode header octets: UTF-8 when valid (RFC 6532), else windows-1252.
fn header_text(bytes: &[u8], problems: &mut Problems) -> String {
    match std::str::from_utf8(bytes) {
        Ok(text) => text.to_string(),
        Err(_) => {
            problems.charset_fallback = true;
            encoding_rs::WINDOWS_1252
                .decode_without_bom_handling(bytes)
                .0
                .into_owned()
        }
    }
}

/// A parsed header section.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct HeaderSection {
    pub headers: Vec<Header>,
    /// True when reading stopped at [`MAX_HEADER_BYTES`] or [`MAX_HEADER_FIELDS`], so
    /// `headers` is incomplete.
    pub truncated: bool,
}

/// Parse a header section into fields, in order. Folded lines are unfolded. A line that
/// is neither a field nor a continuation is skipped. Reading stops at the header-size
/// bound, and the section is then marked truncated.
pub fn parse_headers(section: &[u8], problems: &mut Problems) -> HeaderSection {
    let mut raw: Vec<(String, Vec<u8>)> = Vec::new();
    let mut octets = 0usize;
    let mut truncated = false;
    for (_, line) in lines(section) {
        if line.is_empty() {
            continue;
        }
        if matches!(line[0], b' ' | b'\t') {
            if let Some((_, value)) = raw.last_mut() {
                octets += line.len() + 1;
                if octets > MAX_HEADER_BYTES {
                    truncated = true;
                    break;
                }
                value.extend_from_slice(line);
            }
            continue;
        }
        let Some(colon) = line.iter().position(|&b| b == b':') else {
            continue;
        };
        let name = &line[..colon];
        let name_trimmed = trim_bytes(name);
        if name_trimmed.is_empty() || name_trimmed.iter().any(|&b| b <= b' ' || b >= 0x7f) {
            continue;
        }
        octets += line.len() + 1;
        if octets > MAX_HEADER_BYTES || raw.len() == MAX_HEADER_FIELDS {
            truncated = true;
            break;
        }
        let name = String::from_utf8_lossy(name_trimmed).to_ascii_lowercase();
        raw.push((name, line[colon + 1..].to_vec()));
    }
    let headers = raw
        .into_iter()
        .map(|(name, value)| Header {
            name,
            value: header_text(&value, problems).trim().to_string(),
        })
        .collect();
    HeaderSection { headers, truncated }
}

fn trim_bytes(bytes: &[u8]) -> &[u8] {
    let start = bytes
        .iter()
        .position(|b| !b.is_ascii_whitespace())
        .unwrap_or(bytes.len());
    let end = bytes
        .iter()
        .rposition(|b| !b.is_ascii_whitespace())
        .map_or(start, |p| p + 1);
    &bytes[start..end]
}

/// The first value of a header, by lowercased name.
pub fn first<'a>(headers: &'a [Header], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|h| h.name == name)
        .map(|h| h.value.as_str())
}

// ---------------------------------------------------------------------------------------
// Charsets and transfer encodings.

/// Decode text octets per §4.3.2: the WHATWG label when known; with no label, or an
/// unknown one, UTF-8 when valid and windows-1252 otherwise. The flag is true when a
/// fallback or a replacement character was used.
pub fn decode_charset(bytes: &[u8], label: Option<&str>) -> (String, bool) {
    let label = label.map(str::trim).filter(|l| !l.is_empty());
    if let Some(encoding) = label.and_then(|l| encoding_rs::Encoding::for_label(l.as_bytes())) {
        let (text, had_errors) = encoding.decode_without_bom_handling(bytes);
        return (text.into_owned(), had_errors);
    }
    match std::str::from_utf8(bytes) {
        Ok(text) => (text.to_string(), label.is_some()),
        Err(_) => (
            encoding_rs::WINDOWS_1252
                .decode_without_bom_handling(bytes)
                .0
                .into_owned(),
            true,
        ),
    }
}

const LENIENT_BASE64: GeneralPurpose = GeneralPurpose::new(
    &alphabet::STANDARD,
    GeneralPurposeConfig::new()
        .with_encode_padding(false)
        .with_decode_padding_mode(DecodePaddingMode::Indifferent)
        .with_decode_allow_trailing_bits(true),
);

/// Decode base64 leniently: whitespace and stray characters are ignored. The flag is
/// true when the input was not clean base64.
pub fn decode_base64(input: &[u8]) -> (Vec<u8>, bool) {
    let mut clean = Vec::with_capacity(input.len());
    let mut malformed = false;
    let mut padding_seen = false;
    for &b in input {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'+' | b'/' => {
                if padding_seen {
                    malformed = true;
                }
                clean.push(b);
            }
            b'=' => padding_seen = true,
            b' ' | b'\t' | b'\r' | b'\n' => {}
            _ => malformed = true,
        }
    }
    if clean.len() % 4 == 1 {
        clean.pop();
        malformed = true;
    }
    match LENIENT_BASE64.decode(&clean) {
        Ok(bytes) => (bytes, malformed),
        Err(_) => (Vec::new(), true),
    }
}

fn hex_value(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

/// Decode quoted-printable. An `=` that starts no valid escape is kept as written.
pub fn decode_quoted_printable(input: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(input.len());
    let mut i = 0;
    while i < input.len() {
        if input[i] != b'=' {
            out.push(input[i]);
            i += 1;
            continue;
        }
        // Soft line break, allowing trailing whitespace after the `=`.
        let mut j = i + 1;
        while j < input.len() && matches!(input[j], b' ' | b'\t') {
            j += 1;
        }
        if input.get(j) == Some(&b'\n') {
            i = j + 1;
            continue;
        }
        if input.get(j) == Some(&b'\r') && input.get(j + 1) == Some(&b'\n') {
            i = j + 2;
            continue;
        }
        if j == input.len() {
            break;
        }
        match (
            input.get(i + 1).and_then(|&b| hex_value(b)),
            input.get(i + 2).and_then(|&b| hex_value(b)),
        ) {
            (Some(hi), Some(lo)) => {
                out.push(hi * 16 + lo);
                i += 3;
            }
            _ => {
                out.push(b'=');
                i += 1;
            }
        }
    }
    out
}

/// Decode RFC 2047 encoded words. Adjacent words separated only by whitespace are joined,
/// and consecutive words in one charset are decoded together so a character split across
/// words survives. A word in an unknown charset is kept as written.
pub fn decode_words(input: &str) -> (String, bool) {
    let mut out = String::with_capacity(input.len());
    let mut fallback = false;
    let mut pending: Option<(String, Vec<u8>)> = None;
    let mut rest = input;

    let flush = |pending: &mut Option<(String, Vec<u8>)>, out: &mut String, fallback: &mut bool| {
        if let Some((charset, bytes)) = pending.take() {
            let (text, fell_back) = decode_charset(&bytes, Some(&charset));
            *fallback |= fell_back;
            out.push_str(&text);
        }
    };

    while let Some(start) = rest.find("=?") {
        let (charset, bytes, len) = match parse_encoded_word(&rest[start..]) {
            Parsed::Word(charset, bytes, len) => (charset, bytes, len),
            Parsed::Skip(skip) => {
                flush(&mut pending, &mut out, &mut fallback);
                out.push_str(&rest[..start + skip]);
                rest = &rest[start + skip..];
                continue;
            }
        };
        let before = &rest[..start];
        let adjacent = pending.is_some() && before.chars().all(char::is_whitespace);
        if !adjacent {
            flush(&mut pending, &mut out, &mut fallback);
            out.push_str(before);
        }
        match &mut pending {
            Some((current, buffer)) if current.eq_ignore_ascii_case(&charset) => {
                buffer.extend(bytes)
            }
            _ => {
                flush(&mut pending, &mut out, &mut fallback);
                pending = Some((charset, bytes));
            }
        }
        rest = &rest[start + len..];
    }
    flush(&mut pending, &mut out, &mut fallback);
    out.push_str(rest);
    (out, fallback)
}

/// The result of reading one encoded word.
enum Parsed {
    /// (charset, octets, length in bytes).
    Word(String, Vec<u8>, usize),
    /// Not an encoded word: this many bytes of `s` cannot start one and are literal.
    Skip(usize),
}

/// Parse one `=?charset?enc?text?=` at the start of `s`. No part of an encoded word holds
/// whitespace, so the search for its end stops at the first whitespace, and a failed
/// search says how far no later word can start either. That keeps a header full of
/// `=?` linear rather than quadratic.
fn parse_encoded_word(s: &str) -> Parsed {
    let not_a_word = Parsed::Skip(2);
    let Some(body) = s.strip_prefix("=?") else {
        return not_a_word;
    };
    // Every later word needs a `?` after its own `=?`, so with no `?` left none can start.
    let Some(q1) = body.find('?') else {
        return Parsed::Skip(s.len());
    };
    let charset = body[..q1].split('*').next().unwrap_or("");
    if charset.is_empty()
        || charset.contains(char::is_whitespace)
        || encoding_rs::Encoding::for_label(charset.as_bytes()).is_none()
    {
        return not_a_word;
    }
    let after = &body[q1 + 1..];
    let Some(q2) = after.find('?') else {
        return Parsed::Skip(s.len());
    };
    let encoding = &after[..q2];
    if !encoding.eq_ignore_ascii_case("b") && !encoding.eq_ignore_ascii_case("q") {
        return not_a_word;
    }
    let text_start = &after[q2 + 1..];
    let text_offset = 2 + q1 + 1 + q2 + 1;
    let mut end = None;
    for (i, c) in text_start.char_indices() {
        if c.is_whitespace() {
            // A later word starting before this whitespace has its text after ours and
            // would reach the same whitespace without an end: none can start before it.
            return Parsed::Skip(text_offset + i);
        }
        if c == '?' && text_start.as_bytes().get(i + 1) == Some(&b'=') {
            end = Some(i);
            break;
        }
    }
    let Some(end) = end else {
        return Parsed::Skip(s.len());
    };
    let text = &text_start[..end];
    let bytes = if encoding.eq_ignore_ascii_case("b") {
        decode_base64(text.as_bytes()).0
    } else {
        let underscores: Vec<u8> = text
            .bytes()
            .map(|b| if b == b'_' { b' ' } else { b })
            .collect();
        decode_quoted_printable(&underscores)
    };
    Parsed::Word(charset.to_string(), bytes, text_offset + end + 2)
}

// ---------------------------------------------------------------------------------------
// Parameters (RFC 2045, RFC 2231).

/// A `type/subtype` and its parameters, names lowercased, values decoded.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Structured {
    pub value: String,
    pub params: Vec<(String, String)>,
}

impl Structured {
    pub fn param(&self, name: &str) -> Option<&str> {
        self.params
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, v)| v.as_str())
    }
}

/// Split on `;` outside quoted strings.
fn split_params(value: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut in_quote = false;
    let mut escaped = false;
    let mut start = 0;
    for (i, c) in value.char_indices() {
        if escaped {
            escaped = false;
            continue;
        }
        match c {
            '\\' if in_quote => escaped = true,
            '"' => in_quote = !in_quote,
            ';' if !in_quote => {
                out.push(&value[start..i]);
                start = i + 1;
            }
            _ => {}
        }
    }
    out.push(&value[start..]);
    out
}

fn unquote(value: &str) -> String {
    let value = value.trim();
    let Some(inner) = value.strip_prefix('"') else {
        return value.to_string();
    };
    let mut out = String::new();
    let mut escaped = false;
    for c in inner.chars() {
        if escaped {
            out.push(c);
            escaped = false;
        } else if c == '\\' {
            escaped = true;
        } else if c == '"' {
            break;
        } else {
            out.push(c);
        }
    }
    out
}

fn percent_decode(value: &str) -> Vec<u8> {
    let bytes = value.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if let (Some(hi), Some(lo)) = (
                bytes.get(i + 1).and_then(|&b| hex_value(b)),
                bytes.get(i + 2).and_then(|&b| hex_value(b)),
            ) {
                out.push(hi * 16 + lo);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    out
}

/// One RFC 2231 section of a parameter: index, whether percent-encoded, raw value.
type Section = (usize, bool, String);

/// Parse a structured value such as `Content-Type` or `Content-Disposition`.
pub fn parse_structured(value: &str, problems: &mut Problems) -> Structured {
    let parts = split_params(value);
    let main = crate::threading::remove_comments(parts[0])
        .trim()
        .to_ascii_lowercase();
    let mut simple: Vec<(String, String)> = Vec::new();
    let mut sections: Vec<(String, Vec<Section>)> = Vec::new();
    let mut section_index: HashMap<String, usize> = HashMap::new();
    for part in &parts[1..] {
        let Some((name, raw)) = part.split_once('=') else {
            continue;
        };
        let name = name.trim().to_ascii_lowercase();
        if name.is_empty() {
            continue;
        }
        let raw = unquote(raw);
        let (base, index, extended) = match name.split_once('*') {
            None => (name.clone(), None, false),
            Some((base, rest)) => {
                let extended = rest.ends_with('*') || rest.is_empty();
                let index = rest.trim_end_matches('*');
                let index = if index.is_empty() {
                    Some(0)
                } else {
                    index.parse::<usize>().ok()
                };
                (base.to_string(), index, extended)
            }
        };
        match index {
            None if !name.contains('*') => simple.push((base, raw)),
            None => {}
            // Indexed by name, so that many parameters stay linear.
            Some(index) => match section_index.get(&base) {
                Some(&at) => sections[at].1.push((index, extended, raw)),
                None => {
                    section_index.insert(base.clone(), sections.len());
                    sections.push((base, vec![(index, extended, raw)]));
                }
            },
        }
    }
    let mut params: Vec<(String, String)> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for (name, mut list) in sections {
        list.sort_by_key(|(index, _, _)| *index);
        let mut charset: Option<String> = None;
        let mut bytes = Vec::new();
        for (position, (_, extended, raw)) in list.into_iter().enumerate() {
            if extended {
                let mut text = raw.as_str();
                if position == 0 {
                    let mut pieces = text.splitn(3, '\'');
                    if let (Some(cs), Some(_lang), Some(rest)) =
                        (pieces.next(), pieces.next(), pieces.next())
                    {
                        charset = Some(cs.to_string()).filter(|c| !c.is_empty());
                        text = rest;
                    }
                }
                bytes.extend(percent_decode(text));
            } else {
                bytes.extend(raw.as_bytes());
            }
        }
        let (text, fell_back) = decode_charset(&bytes, charset.as_deref());
        problems.charset_fallback |= fell_back;
        seen.insert(name.clone());
        params.push((name, text));
    }
    for (name, raw) in simple {
        if !seen.insert(name.clone()) {
            continue;
        }
        let (text, fell_back) = decode_words(&raw);
        problems.charset_fallback |= fell_back;
        params.push((name, text));
    }
    Structured {
        value: main,
        params,
    }
}

// ---------------------------------------------------------------------------------------
// The MIME tree.

struct Node<'a> {
    headers: Vec<Header>,
    content_type: Structured,
    body: &'a [u8],
    children: Vec<Node<'a>>,
    multipart: bool,
}

impl Node<'_> {
    fn subtype(&self) -> &str {
        self.content_type
            .value
            .split_once('/')
            .map_or("", |(_, s)| s)
    }

    fn disposition(&self, problems: &mut Problems) -> Structured {
        first(&self.headers, "content-disposition")
            .map(|v| parse_structured(v, problems))
            .unwrap_or_default()
    }

    fn filename(&self, problems: &mut Problems) -> Option<String> {
        let disposition = self.disposition(problems);
        disposition
            .param("filename")
            .map(str::to_string)
            .or_else(|| self.content_type.param("name").map(str::to_string))
            .filter(|f| !f.is_empty())
    }

    /// A `text/plain` or `text/html` part that is not an attachment and has no filename.
    fn is_text_leaf(&self, problems: &mut Problems) -> bool {
        !self.multipart
            && matches!(self.content_type.value.as_str(), "text/plain" | "text/html")
            && self.disposition(problems).value != "attachment"
            && self.filename(problems).is_none()
    }

    fn decoded(&self, problems: &mut Problems) -> Vec<u8> {
        let encoding = first(&self.headers, "content-transfer-encoding")
            .map(|v| v.trim().to_ascii_lowercase())
            .unwrap_or_default();
        match encoding.as_str() {
            "base64" => {
                let (bytes, malformed) = decode_base64(self.body);
                problems.malformed_mime |= malformed;
                bytes
            }
            "quoted-printable" => decode_quoted_printable(self.body),
            _ => self.body.to_vec(),
        }
    }

    fn decoded_text(&self, problems: &mut Problems) -> String {
        let bytes = self.decoded(problems);
        let (text, fell_back) = decode_charset(&bytes, self.content_type.param("charset"));
        problems.charset_fallback |= fell_back;
        let text = to_lf(&text);
        if self.content_type.value == "text/plain"
            && self
                .content_type
                .param("format")
                .is_some_and(|f| f.eq_ignore_ascii_case("flowed"))
        {
            let delsp = self
                .content_type
                .param("delsp")
                .is_some_and(|d| d.eq_ignore_ascii_case("yes"));
            return unflow(&text, delsp);
        }
        text
    }
}

/// Unflow RFC 3676 `format=flowed` text.
pub fn unflow(text: &str, delsp: bool) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut open: Option<(usize, String)> = None;
    for line in text.split('\n') {
        let depth = line.chars().take_while(|&c| c == '>').count();
        let mut content = &line[depth..];
        if let Some(stripped) = content.strip_prefix(' ') {
            content = stripped;
        }
        let flowed = content.ends_with(' ') && content != "-- ";
        let piece = if flowed && delsp {
            &content[..content.len() - 1]
        } else {
            content
        };
        match &mut open {
            Some((d, buffer)) if *d == depth => buffer.push_str(piece),
            _ => {
                if let Some((d, buffer)) = open.take() {
                    out.push(quote_prefix(d, &buffer));
                }
                open = Some((depth, piece.to_string()));
            }
        }
        if !flowed {
            if let Some((d, buffer)) = open.take() {
                out.push(quote_prefix(d, &buffer));
            }
        }
    }
    if let Some((d, buffer)) = open.take() {
        out.push(quote_prefix(d, &buffer));
    }
    out.join("\n")
}

fn quote_prefix(depth: usize, text: &str) -> String {
    if depth == 0 {
        text.to_string()
    } else {
        format!("{} {text}", ">".repeat(depth))
    }
}

/// Split a multipart body at its boundary. `None` when no delimiter line was found.
fn split_multipart<'a>(
    body: &'a [u8],
    boundary: &str,
    problems: &mut Problems,
) -> Option<Vec<&'a [u8]>> {
    let delimiter = format!("--{boundary}");
    let delimiter = delimiter.as_bytes();
    let mut parts = Vec::new();
    let mut part_start: Option<usize> = None;
    let mut closed = false;
    for (start, line) in lines(body) {
        if !line.starts_with(delimiter) {
            continue;
        }
        let rest = &line[delimiter.len()..];
        let close = rest.starts_with(b"--");
        let tail = if close { &rest[2..] } else { rest };
        if !tail.iter().all(|b| matches!(b, b' ' | b'\t')) {
            continue;
        }
        if let Some(begin) = part_start {
            // The line break before a delimiter belongs to the delimiter.
            let mut end = start;
            if end > begin && body[end - 1] == b'\n' {
                end -= 1;
                if end > begin && body[end - 1] == b'\r' {
                    end -= 1;
                }
            }
            parts.push(&body[begin..end.max(begin)]);
        }
        if close {
            closed = true;
            part_start = None;
            break;
        }
        let next = body[start..]
            .iter()
            .position(|&b| b == b'\n')
            .map_or(body.len(), |p| start + p + 1);
        part_start = Some(next);
    }
    if let Some(begin) = part_start {
        parts.push(&body[begin.min(body.len())..]);
    }
    if parts.is_empty() && !closed {
        return None;
    }
    if !closed {
        problems.malformed_mime = true;
    }
    Some(parts)
}

fn build<'a>(
    bytes: &'a [u8],
    default_type: &str,
    depth: usize,
    count: &mut usize,
    problems: &mut Problems,
) -> Node<'a> {
    let (section, body) = split_header_body(bytes);
    let section = parse_headers(section, problems);
    // A part header cut at the bound loses fields, which is body content dropped.
    problems.body_truncated |= section.truncated;
    build_from(section.headers, body, default_type, depth, count, problems)
}

fn build_from<'a>(
    headers: Vec<Header>,
    body: &'a [u8],
    default_type: &str,
    depth: usize,
    count: &mut usize,
    problems: &mut Problems,
) -> Node<'a> {
    *count += 1;
    problems.duplicate_header |= has_duplicate(&headers);
    let mut content_type = match first(&headers, "content-type") {
        Some(value) => parse_structured(value, problems),
        None => Structured {
            value: default_type.to_string(),
            params: Vec::new(),
        },
    };
    let well_formed = content_type
        .value
        .split_once('/')
        .is_some_and(|(t, s)| !t.is_empty() && !s.is_empty() && !t.contains(char::is_whitespace));
    if !well_formed {
        problems.malformed_mime = true;
        content_type = Structured {
            value: "text/plain".into(),
            params: content_type.params,
        };
    }
    let mut node = Node {
        headers,
        content_type,
        body,
        children: Vec::new(),
        multipart: false,
    };
    if !node.content_type.value.starts_with("multipart/") || node.subtype() == "encrypted" {
        return node;
    }
    if depth >= MAX_DEPTH || *count >= MAX_PARTS {
        // A limit, not malformed structure: what lies below is not read (§4.3.2).
        problems.body_truncated = true;
        node.content_type.value = "application/octet-stream".into();
        return node;
    }
    let boundary = node
        .content_type
        .param("boundary")
        .map(str::to_string)
        .unwrap_or_default();
    let parts = if boundary.is_empty() {
        None
    } else {
        split_multipart(body, &boundary, problems)
    };
    let Some(parts) = parts else {
        // RFC 2045 §5.2: an unusable Content-Type is read as text/plain.
        problems.malformed_mime = true;
        node.content_type = Structured {
            value: "text/plain".into(),
            params: Vec::new(),
        };
        return node;
    };
    let child_default = if node.subtype() == "digest" {
        "message/rfc822"
    } else {
        "text/plain"
    };
    node.multipart = true;
    for part in parts {
        if *count >= MAX_PARTS {
            problems.body_truncated = true;
            break;
        }
        node.children
            .push(build(part, child_default, depth + 1, count, problems));
    }
    node
}

// ---------------------------------------------------------------------------------------
// Body selection (§4.3.2).

/// One attachment: decoded filename ("" when none), MIME type, decoded size, Content-ID.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AttachmentInfo {
    pub filename: String,
    pub content_type: String,
    pub size: usize,
    pub cid: Option<String>,
}

/// The selected body and the attachments of a message.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Body {
    /// `content.text`, or `None` when no text leaf was selected.
    pub text: Option<String>,
    /// `content.html`.
    pub html: Option<String>,
    /// True when a selected leaf was HTML.
    pub from_html: bool,
    pub attachments: Vec<AttachmentInfo>,
}

struct Selection {
    leaves: Vec<(bool, String)>,
    html: Option<String>,
    attachments: Vec<AttachmentInfo>,
}

fn attachment(node: &Node<'_>, problems: &mut Problems) -> AttachmentInfo {
    let size = if node.multipart {
        node.body.len()
    } else {
        node.decoded(problems).len()
    };
    let cid = first(&node.headers, "content-id")
        .map(|v| strip_id(v).trim().to_string())
        .filter(|v| !v.is_empty());
    AttachmentInfo {
        filename: node.filename(problems).unwrap_or_default(),
        content_type: node.content_type.value.clone(),
        size,
        cid,
    }
}

/// True when `node` holds a text leaf of `mime`; for text/plain, a non-empty one.
fn contains_leaf(node: &Node<'_>, mime: &str, problems: &mut Problems) -> bool {
    if node.multipart {
        return node
            .children
            .iter()
            .any(|c| contains_leaf(c, mime, problems));
    }
    if node.content_type.value != mime || !node.is_text_leaf(problems) {
        return false;
    }
    mime != "text/plain"
        || !node
            .decoded_text(&mut Problems::default())
            .trim()
            .is_empty()
}

/// The first text/html text leaf under `node`, decoded.
fn first_html(node: &Node<'_>, problems: &mut Problems) -> Option<String> {
    if node.multipart {
        return node.children.iter().find_map(|c| first_html(c, problems));
    }
    (node.content_type.value == "text/html" && node.is_text_leaf(problems))
        .then(|| node.decoded_text(problems))
}

/// Attachments of an unselected alternative: every leaf except text/plain and text/html.
fn unselected(node: &Node<'_>, out: &mut Selection, problems: &mut Problems) {
    if node.multipart {
        let children: &[Node<'_>] = if node.subtype() == "signed" {
            &node.children[..node.children.len().min(1)]
        } else {
            &node.children
        };
        for child in children {
            unselected(child, out, problems);
        }
    } else if !matches!(node.content_type.value.as_str(), "text/plain" | "text/html")
        || !node.is_text_leaf(problems)
    {
        out.attachments.push(attachment(node, problems));
    }
}

fn select(node: &Node<'_>, out: &mut Selection, problems: &mut Problems) {
    if !node.multipart {
        if node.is_text_leaf(problems) {
            let is_html = node.content_type.value == "text/html";
            let text = node.decoded_text(problems);
            if is_html && out.html.is_none() {
                out.html = Some(text.clone());
            }
            out.leaves.push((is_html, text));
        } else {
            out.attachments.push(attachment(node, problems));
        }
        return;
    }
    match node.subtype() {
        "alternative" => {
            let chosen = node
                .children
                .iter()
                .position(|c| contains_leaf(c, "text/plain", problems))
                .map(|i| (i, true))
                .or_else(|| {
                    node.children
                        .iter()
                        .position(|c| contains_leaf(c, "text/html", problems))
                        .map(|i| (i, false))
                });
            for (i, child) in node.children.iter().enumerate() {
                if chosen.is_some_and(|(c, _)| c == i) {
                    select(child, out, problems);
                } else {
                    unselected(child, out, problems);
                }
            }
            if let Some((index, true)) = chosen {
                let alternative = node
                    .children
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| *i != index)
                    .find_map(|(_, c)| first_html(c, problems));
                if let Some(html) = alternative {
                    let plain = collect_plain(&node.children[index], problems);
                    if materially_different(&plain, &html_to_text(&html).text) {
                        problems.alternative_mismatch = true;
                    }
                    if out.html.is_none() {
                        out.html = Some(html);
                    }
                }
            }
        }
        "signed" => {
            if let Some(child) = node.children.first() {
                select(child, out, problems);
            }
        }
        _ => {
            for child in &node.children {
                select(child, out, problems);
            }
        }
    }
}

fn collect_plain(node: &Node<'_>, problems: &mut Problems) -> String {
    if node.multipart {
        return node
            .children
            .iter()
            .map(|c| collect_plain(c, problems))
            .collect::<Vec<_>>()
            .join("\n");
    }
    if node.content_type.value == "text/plain" && node.is_text_leaf(problems) {
        node.decoded_text(&mut Problems::default())
    } else {
        String::new()
    }
}

/// Distinct lowercase words of four or more letters or digits, links left out.
fn words(text: &str) -> std::collections::BTreeSet<String> {
    text.split_whitespace()
        .filter(|w| !w.contains("://") && !w.contains('@') && !w.starts_with('<'))
        .flat_map(|w| w.split(|c: char| !c.is_alphanumeric()))
        .filter(|w| w.chars().count() >= 4)
        .map(str::to_lowercase)
        .collect()
}

/// A conservative heuristic for "differ materially" (§7.1): at least five distinct words
/// and over a quarter of all distinct words appear in only one alternative.
fn materially_different(plain: &str, html_text: &str) -> bool {
    let a = words(plain);
    let b = words(html_text);
    let only = a.symmetric_difference(&b).count();
    let all = a.union(&b).count();
    only >= 5 && only * 4 > all
}

/// Read a message's body and attachments per §4.3.2.
pub fn read_body(headers: Vec<Header>, body: &[u8], problems: &mut Problems) -> Body {
    let mut count = 0;
    let root = build_from(headers, body, "text/plain", 0, &mut count, problems);
    let mut selection = Selection {
        leaves: Vec::new(),
        html: None,
        attachments: Vec::new(),
    };
    select(&root, &mut selection, problems);
    let from_html = selection.leaves.iter().any(|(is_html, _)| *is_html);
    let text = if selection.leaves.is_empty() {
        None
    } else {
        let rendered: Vec<String> = selection
            .leaves
            .iter()
            .map(|(is_html, text)| {
                if *is_html {
                    let rendered = html_to_text(text);
                    problems.hidden_content |= rendered.hidden_content;
                    rendered.text
                } else {
                    text.trim_end_matches('\n').to_string()
                }
            })
            .collect();
        let non_blank: Vec<&str> = rendered
            .iter()
            .map(String::as_str)
            .filter(|t| !t.trim().is_empty())
            .collect();
        Some(if non_blank.is_empty() {
            rendered.join("\n\n")
        } else {
            non_blank.join("\n\n")
        })
    };
    Body {
        text,
        html: selection.html,
        from_html,
        attachments: selection.attachments,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn body(raw: &[u8]) -> (Body, Problems) {
        let mut problems = Problems::default();
        let (section, rest) = split_header_body(raw);
        let headers = parse_headers(section, &mut problems).headers;
        (read_body(headers, rest, &mut problems), problems)
    }

    #[test]
    fn headers_unfold_and_skip_junk() {
        let mut p = Problems::default();
        let h = parse_headers(b"Subject: a\r\n b\r\nnot a header\r\nX-Y:  z  \r\n", &mut p).headers;
        assert_eq!(
            h,
            vec![
                Header {
                    name: "subject".into(),
                    value: "a b".into()
                },
                Header {
                    name: "x-y".into(),
                    value: "z".into()
                },
            ]
        );
    }

    #[test]
    fn encoded_words() {
        assert_eq!(
            decode_words("=?UTF-8?Q?Caf=C3=A9_booking?=").0,
            "Caf\u{e9} booking"
        );
        assert_eq!(
            decode_words("=?utf-8?B?w6k=?= =?utf-8?B?w6k=?=").0,
            "\u{e9}\u{e9}"
        );
        // A character split across two words.
        assert_eq!(
            decode_words("=?utf-8?B?ww==?= =?utf-8?B?qQ==?=").0,
            "\u{e9}"
        );
        assert_eq!(
            decode_words("a =?iso-8859-1?q?caf=E9?= b").0,
            "a caf\u{e9} b"
        );
        assert_eq!(decode_words("=?x-unknown?q?a?=").0, "=?x-unknown?q?a?=");
        assert_eq!(decode_words("=?broken").0, "=?broken");
        assert_eq!(
            decode_words("=?utf-8?q?a b?= =?utf-8?q?ok?=").0,
            "=?utf-8?q?a b?= ok"
        );
        assert_eq!(decode_words("=?utf-8?x?a?= z").0, "=?utf-8?x?a?= z");
    }

    /// Hostile headers full of `=?` or parameters must stay linear, not quadratic.
    #[test]
    fn hostile_header_values_stay_linear() {
        let started = std::time::Instant::now();
        let words = "=?utf-8?q?c d".repeat(20_000) + "?=";
        assert_eq!(decode_words(&words).0, words);
        let words = "=?utf-8?q?c".repeat(20_000);
        assert_eq!(decode_words(&words).0, words);
        let mut p = Problems::default();
        let params: String = (0..20_000).map(|i| format!("; p{i}*=x; q{i}=y")).collect();
        let s = parse_structured(&format!("text/plain{params}"), &mut p);
        assert_eq!(s.params.len(), 40_000);
        assert!(started.elapsed() < std::time::Duration::from_secs(20));
    }

    /// §4.3.2: the header-size bound applies to every header section.
    #[test]
    fn header_sections_are_bounded() {
        let mut p = Problems::default();
        let many: String = (0..=MAX_HEADER_FIELDS)
            .map(|i| format!("X-{i}: v\r\n"))
            .collect();
        let section = parse_headers(many.as_bytes(), &mut p);
        assert!(section.truncated);
        assert_eq!(section.headers.len(), MAX_HEADER_FIELDS);
        let big = format!("Subject: {}\r\n", "x".repeat(MAX_HEADER_BYTES));
        assert!(parse_headers(big.as_bytes(), &mut p).truncated);
        let folded = format!("Subject: a\r\n{}", " b\r\n".repeat(MAX_HEADER_BYTES / 2));
        assert!(parse_headers(folded.as_bytes(), &mut p).truncated);
        let fine = format!("Subject: {}\r\n", "x".repeat(MAX_HEADER_BYTES - 100));
        assert!(!parse_headers(fine.as_bytes(), &mut p).truncated);
        // A part header over the bound drops fields: body-truncated, not a failure.
        let raw = format!(
            "Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\n{many}\r\nhi\r\n--b--\r\n"
        );
        let (b, p) = body(raw.as_bytes());
        assert_eq!(b.text.as_deref(), Some("hi"));
        assert!(p.body_truncated && !p.malformed_mime);
    }

    /// §4.2: a duplicated single-instance header in a MIME part header is flagged too.
    #[test]
    fn duplicate_part_headers() {
        let raw = b"Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\nContent-Type: text/html\r\n\r\n<b>hi</b>\r\n--b--\r\n";
        let (b, p) = body(raw);
        assert_eq!(b.text.as_deref(), Some("<b>hi</b>"));
        assert!(p.duplicate_header);
        let raw = b"Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Disposition: inline\r\nContent-Disposition: attachment\r\n\r\nhi\r\n--b--\r\n";
        let (b, p) = body(raw);
        assert_eq!(b.text.as_deref(), Some("hi"));
        assert!(p.duplicate_header);
        let (_, p) = body(b"Content-Type: text/plain\r\nX-A: 1\r\nX-A: 2\r\n\r\nhi");
        assert!(!p.duplicate_header);
    }

    /// §4.3.2: a depth or part limit is body-truncated; malformed-mime is for structure.
    #[test]
    fn limits_are_body_truncated() {
        let mut deep = Vec::new();
        for i in 0..(MAX_DEPTH + 5) {
            deep.extend_from_slice(
                format!("Content-Type: multipart/mixed; boundary=q{i}\r\n\r\n--q{i}\r\n")
                    .as_bytes(),
            );
        }
        deep.extend_from_slice(b"Content-Type: text/plain\r\n\r\nleaf\r\n");
        for i in (0..(MAX_DEPTH + 5)).rev() {
            deep.extend_from_slice(format!("--q{i}--\r\n").as_bytes());
        }
        let (_, p) = body(&deep);
        assert!(p.body_truncated);
        assert!(!p.malformed_mime);
        let mut wide = b"Content-Type: multipart/mixed; boundary=w\r\n\r\n".to_vec();
        for _ in 0..(MAX_PARTS + 10) {
            wide.extend_from_slice(b"--w\r\n\r\nx\r\n");
        }
        wide.extend_from_slice(b"--w--\r\n");
        let (_, p) = body(&wide);
        assert!(p.body_truncated);
        assert!(!p.malformed_mime);
    }

    #[test]
    fn rfc2231_parameters() {
        let mut p = Problems::default();
        let s = parse_structured(
            "attachment; filename*0*=UTF-8''r%C3%A9sum; filename*1=\"e.pdf\"",
            &mut p,
        );
        assert_eq!(s.value, "attachment");
        assert_eq!(s.param("filename"), Some("r\u{e9}sume.pdf"));
        let s = parse_structured("text/plain; charset=\"utf-8\"; format=flowed", &mut p);
        assert_eq!(s.param("charset"), Some("utf-8"));
    }

    #[test]
    fn transfer_encodings() {
        assert_eq!(decode_quoted_printable(b"a=3Db=\r\nc=ZZ="), b"a=bc=ZZ");
        assert_eq!(decode_base64(b"aGVs\r\nbG8=").0, b"hello");
        assert!(decode_base64(b"aGVsbG8*").1);
    }

    #[test]
    fn alternative_prefers_plain_and_keeps_html() {
        let raw = b"Content-Type: multipart/alternative; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\nHello there\r\n--b\r\nContent-Type: text/html\r\n\r\n<p>Hello there</p>\r\n--b\r\nContent-Type: text/calendar\r\n\r\nBEGIN:VCALENDAR\r\n--b--\r\n";
        let (b, p) = body(raw);
        assert_eq!(b.text.as_deref(), Some("Hello there"));
        assert_eq!(b.html.as_deref(), Some("<p>Hello there</p>"));
        assert!(!b.from_html);
        assert_eq!(b.attachments.len(), 1);
        assert_eq!(b.attachments[0].content_type, "text/calendar");
        assert_eq!(p, Problems::default());
    }

    #[test]
    fn html_only_and_mixed_attachments() {
        let raw = b"Content-Type: multipart/mixed; boundary=\"x y\"\r\n\r\npreamble\r\n--x y\r\nContent-Type: text/html; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n\r\nPHA+SGk8L3A+\r\n--x y\r\nContent-Type: application/pdf; name=\"a.pdf\"\r\nContent-ID: <c1@x>\r\nContent-Transfer-Encoding: base64\r\n\r\nAAEC\r\n--x y\r\nContent-Type: message/rfc822\r\n\r\nSubject: inner\r\n\r\nhi\r\n--x y--\r\nepilogue";
        let (b, _) = body(raw);
        assert_eq!(b.text.as_deref(), Some("Hi"));
        assert!(b.from_html);
        assert_eq!(
            b.attachments,
            vec![
                AttachmentInfo {
                    filename: "a.pdf".into(),
                    content_type: "application/pdf".into(),
                    size: 3,
                    cid: Some("c1@x".into())
                },
                AttachmentInfo {
                    filename: "".into(),
                    content_type: "message/rfc822".into(),
                    size: 20,
                    cid: None
                },
            ]
        );
    }

    #[test]
    fn signed_and_encrypted() {
        let raw = b"Content-Type: multipart/signed; boundary=s\r\n\r\n--s\r\nContent-Type: text/plain\r\n\r\nSigned body\r\n--s\r\nContent-Type: application/pgp-signature\r\n\r\nSIG\r\n--s--\r\n";
        let (b, _) = body(raw);
        assert_eq!(b.text.as_deref(), Some("Signed body"));
        assert!(b.attachments.is_empty());
        let raw = b"Content-Type: multipart/encrypted; boundary=e\r\n\r\n--e\r\n\r\nx\r\n--e--\r\n";
        let (b, _) = body(raw);
        assert_eq!(b.text, None);
        assert_eq!(b.attachments[0].content_type, "multipart/encrypted");
    }

    #[test]
    fn malformed_structures() {
        let (b, p) = body(b"Content-Type: multipart/mixed\r\n\r\nno boundary");
        assert_eq!(b.text.as_deref(), Some("no boundary"));
        assert!(p.malformed_mime);
        let (b, p) = body(b"Content-Type: multipart/mixed; boundary=z\r\n\r\n--z\r\n\r\nopen part");
        assert_eq!(b.text.as_deref(), Some("open part"));
        assert!(p.malformed_mime);
        let mut deep = Vec::new();
        for _ in 0..100 {
            deep.extend_from_slice(b"Content-Type: multipart/mixed; boundary=q\r\n\r\n--q\r\n");
        }
        let (_, p) = body(&deep);
        assert!(p.malformed_mime);
    }

    #[test]
    fn charsets() {
        assert_eq!(
            decode_charset(b"caf\xe9", Some("iso-8859-1")),
            ("caf\u{e9}".into(), false)
        );
        assert_eq!(decode_charset(b"caf\xe9", None), ("caf\u{e9}".into(), true));
        assert_eq!(
            decode_charset("caf\u{e9}".as_bytes(), None),
            ("caf\u{e9}".into(), false)
        );
        assert_eq!(decode_charset(b"x", Some("x-bogus")), ("x".into(), true));
    }

    #[test]
    fn flowed_text() {
        assert_eq!(
            unflow("Hello \nworld\n> quoted \n> more\n-- \nsig", false),
            "Hello world\n> quoted more\n-- \nsig"
        );
        assert_eq!(unflow("ab \ncd", true), "abcd");
    }
}
