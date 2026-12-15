//! A minimal, tolerant MIME reader for AECS-1 §4.2 and §4.3.2: header fields, encoded
//! words, parameters, transfer and charset decoding, and body selection. It never
//! panics and never fails: problems become warnings.

use std::collections::{HashMap, HashSet};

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

/// One header field: its lowercased name and its unfolded value, trimmed of spaces and
/// tabs only. Each structured reader trims or rejects any other whitespace itself.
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

/// Decode a header field value's octets as a text leaf with no charset (§4.2): after the
/// byte order mark rule, UTF-8 when valid (RFC 6532), else windows-1252.
fn header_text(bytes: &[u8], problems: &mut Problems) -> String {
    let (text, fell_back) = decode_charset(bytes, None);
    problems.charset_fallback |= fell_back;
    text
}

/// A parsed header section.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct HeaderSection {
    pub headers: Vec<Header>,
    /// True when reading stopped at [`MAX_HEADER_BYTES`] or [`MAX_HEADER_FIELDS`], so
    /// `headers` is incomplete.
    pub truncated: bool,
}

/// Parse a header section into fields, in order (§4.2). A line that starts with a space or
/// tab continues the previous field; with no previous field it is read like any other
/// line. A line with a colon is a field whose name is the text before the first colon,
/// spaces and tabs trimmed. Any other line is skipped with `malformed-mime`. Every line,
/// skipped ones included, counts toward the header-size bound; reading stops there, and
/// the section is then marked truncated.
pub fn parse_headers(section: &[u8], problems: &mut Problems) -> HeaderSection {
    let mut raw: Vec<(String, Vec<u8>)> = Vec::new();
    let mut octets = 0usize;
    let mut truncated = false;
    for (_, line) in lines(section) {
        if line.is_empty() {
            continue;
        }
        octets += line.len() + 1;
        if octets > MAX_HEADER_BYTES {
            truncated = true;
            break;
        }
        if matches!(line[0], b' ' | b'\t') {
            if let Some((_, value)) = raw.last_mut() {
                value.extend_from_slice(line);
                continue;
            }
        }
        let Some(colon) = line.iter().position(|&b| b == b':') else {
            problems.malformed_mime = true;
            continue;
        };
        if raw.len() == MAX_HEADER_FIELDS {
            truncated = true;
            break;
        }
        let name = String::from_utf8_lossy(trim_space_tab(&line[..colon])).to_ascii_lowercase();
        raw.push((name, line[colon + 1..].to_vec()));
    }
    let headers = raw
        .into_iter()
        .map(|(name, value)| Header {
            name,
            value: header_text(&value, problems)
                .trim_matches([' ', '\t'])
                .to_string(),
        })
        .collect();
    HeaderSection { headers, truncated }
}

/// `bytes` without leading and trailing spaces and tabs.
fn trim_space_tab(bytes: &[u8]) -> &[u8] {
    let start = bytes
        .iter()
        .position(|b| !matches!(b, b' ' | b'\t'))
        .unwrap_or(bytes.len());
    let end = bytes
        .iter()
        .rposition(|b| !matches!(b, b' ' | b'\t'))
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

/// Resolve a charset label with the WHATWG label table (§4.3.2): trimmed of ASCII
/// whitespace and ASCII-lowercased, then looked up there and nowhere else. `replacement`,
/// `x-user-defined` and labels not in the table are unknown. Returns the encoding, or
/// `None`, and whether a non-empty label was ignored.
fn encoding_for_label(label: Option<&str>) -> (Option<&'static encoding_rs::Encoding>, bool) {
    let label = label
        .unwrap_or("")
        .trim_matches(|c: char| matches!(c, '\t' | '\n' | '\x0c' | '\r' | ' '));
    if label.is_empty() {
        return (None, false);
    }
    let encoding = encoding_rs::Encoding::for_label(label.as_bytes())
        .filter(|e| *e != encoding_rs::REPLACEMENT && *e != encoding_rs::X_USER_DEFINED);
    (encoding, encoding.is_none())
}

/// Decode text octets per §4.3.2 (WHATWG decode). A leading byte order mark selects
/// UTF-8, UTF-16BE or UTF-16LE and is removed; otherwise a known label decodes with its
/// encoding, and with no label, or an unknown one, the octets decode as UTF-8 when valid
/// and as windows-1252 otherwise. The flag is true when a label was ignored, windows-1252
/// was the fallback, or a replacement character was produced. Single-byte encodings
/// follow the WHATWG indexes, so an octet 0x80 to 0x9F they leave undefined is that C1
/// code point.
pub fn decode_charset(bytes: &[u8], label: Option<&str>) -> (String, bool) {
    let (encoding, ignored) = encoding_for_label(label);
    if let Some((bom_encoding, length)) = encoding_rs::Encoding::for_bom(bytes) {
        let (text, had_errors) = bom_encoding.decode_without_bom_handling(&bytes[length..]);
        return (text.into_owned(), ignored || had_errors);
    }
    if let Some(encoding) = encoding {
        let (text, had_errors) = encoding.decode_without_bom_handling(bytes);
        return (text.into_owned(), ignored || had_errors);
    }
    match std::str::from_utf8(bytes) {
        Ok(text) => (text.to_string(), ignored),
        Err(_) => (
            encoding_rs::WINDOWS_1252
                .decode_without_bom_handling(bytes)
                .0
                .into_owned(),
            true,
        ),
    }
}

/// Decode a `base64` body as §4.3.2 (RFC 2045 §6.8) describes: octets outside the
/// alphabet and `=` are skipped, and decoding stops at the first `=`. Each group of four
/// characters gives three octets; a final group of three or two gives two or one (unused
/// bits ignored), and a final single character gives none. The flag is true unless the
/// body, with CR, LF, space and tab removed, is complete groups of four with padding only
/// at the end of the last group.
pub fn decode_base64(input: &[u8]) -> (Vec<u8>, bool) {
    let mut out = Vec::with_capacity(input.len() / 4 * 3 + 3);
    let mut bits: u32 = 0;
    let mut count = 0;
    for &b in input {
        if b == b'=' {
            break;
        }
        let Some(value) = base64_value(b) else {
            continue;
        };
        bits = (bits << 6) | u32::from(value);
        count += 1;
        if count == 4 {
            out.extend_from_slice(&bits.to_be_bytes()[1..]);
            bits = 0;
            count = 0;
        }
    }
    match count {
        3 => out.extend_from_slice(&(bits >> 2).to_be_bytes()[2..]),
        2 => out.push((bits >> 4) as u8),
        _ => {}
    }
    (out, !is_padded_base64(input))
}

fn base64_value(b: u8) -> Option<u8> {
    match b {
        b'A'..=b'Z' => Some(b - b'A'),
        b'a'..=b'z' => Some(b - b'a' + 26),
        b'0'..=b'9' => Some(b - b'0' + 52),
        b'+' => Some(62),
        b'/' => Some(63),
        _ => None,
    }
}

/// True when `input`, with CR, LF, space and tab removed, is complete groups of four
/// base64 characters with `=` or `==` padding only at the end of the last group.
fn is_padded_base64(input: &[u8]) -> bool {
    let compact: Vec<u8> = input
        .iter()
        .copied()
        .filter(|b| !matches!(b, b'\r' | b'\n' | b' ' | b'\t'))
        .collect();
    if !compact.len().is_multiple_of(4) {
        return false;
    }
    let padding = compact.iter().rev().take_while(|&&b| b == b'=').count();
    padding <= 2
        && (padding == 0 || compact.len() >= 4)
        && compact[..compact.len() - padding]
            .iter()
            .all(|&b| base64_value(b).is_some())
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

/// Whitespace as a regular expression's `\s` reads it in the reference checker: Unicode
/// White_Space and the four information separators U+001C to U+001F. No part of an
/// encoded word holds one.
fn is_word_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// Decode RFC 2047 encoded words in an unstructured value (§4.2). Each word is decoded on
/// its own, in its own charset, so octets split across words never join into one
/// character. Whitespace between two decoded words is dropped. A word that is not
/// syntactically valid (a `Q` escape that is not two hex digits, base64 that is not
/// strictly valid, a non-ASCII payload) stays literal. A charset label that is unknown is
/// treated as no charset, and the flag reports it. The flag is true when any word ignored
/// a label, fell back to windows-1252 or used a replacement character.
pub fn decode_words(input: &str) -> (String, bool) {
    let mut out = String::with_capacity(input.len());
    let mut fallback = false;
    let mut last_was_word = false;
    // Bytes of `input` already copied to `out` or consumed by a word.
    let mut pos = 0;
    let mut search = 0;
    while let Some(offset) = input[search..].find("=?") {
        let start = search + offset;
        let Some((charset, encoding, payload, end)) = match_encoded_word(input, start) else {
            search = start + 1;
            continue;
        };
        let between = &input[pos..start];
        match decode_encoded_word(charset, encoding, payload) {
            Some((text, fell_back)) => {
                if !(last_was_word && between.chars().all(char::is_whitespace)) {
                    out.push_str(between);
                }
                out.push_str(&text);
                fallback |= fell_back;
                last_was_word = true;
            }
            None => {
                out.push_str(between);
                out.push_str(&input[start..end]);
                last_was_word = false;
            }
        }
        pos = end;
        search = end;
    }
    out.push_str(&input[pos..]);
    (out, fallback)
}

/// Match `=?charset?B|Q?payload?=` at byte `start` of `s`, where neither the charset nor
/// the payload holds `?` or whitespace and the charset is not empty. Returns the charset,
/// the encoding letter, the payload and the byte offset just past the word.
///
/// Each part is the longest run that can hold it, so the scan from one `=?` stops at the
/// third `?` after it: a header full of `=?` stays linear.
fn match_encoded_word(s: &str, start: usize) -> Option<(&str, u8, &str, usize)> {
    let part_end = |from: usize| {
        s[from..]
            .char_indices()
            .find(|&(_, c)| c == '?' || is_word_space(c))
            .map_or(s.len(), |(i, _)| from + i)
    };
    let charset_start = start + 2;
    let charset_end = part_end(charset_start);
    if charset_end == charset_start || s.as_bytes().get(charset_end) != Some(&b'?') {
        return None;
    }
    let encoding = *s.as_bytes().get(charset_end + 1)?;
    if !matches!(encoding, b'B' | b'b' | b'Q' | b'q')
        || s.as_bytes().get(charset_end + 2) != Some(&b'?')
    {
        return None;
    }
    let payload_start = charset_end + 3;
    let payload_end = part_end(payload_start);
    if !s[payload_end..].starts_with("?=") {
        return None;
    }
    Some((
        &s[charset_start..charset_end],
        encoding.to_ascii_uppercase(),
        &s[payload_start..payload_end],
        payload_end + 2,
    ))
}

/// Decode one encoded word's payload and charset, or `None` when it is not valid and so
/// stays literal. Any RFC 2231 language suffix (`*lang`) of the charset is dropped.
fn decode_encoded_word(charset: &str, encoding: u8, payload: &str) -> Option<(String, bool)> {
    if !payload.is_ascii() {
        return None;
    }
    let octets = if encoding == b'B' {
        decode_base64_strict(payload.as_bytes())?
    } else {
        decode_q(payload.as_bytes())?
    };
    let charset = charset.split('*').next().unwrap_or("");
    Some(decode_charset(&octets, Some(charset)))
}

/// Strict base64 (RFC 4648 §4): only the alphabet, then the padding that completes the
/// last group and nothing after it. An empty payload is valid. Unused trailing bits are
/// allowed.
fn decode_base64_strict(payload: &[u8]) -> Option<Vec<u8>> {
    let data_len = payload
        .iter()
        .position(|&b| b == b'=')
        .unwrap_or(payload.len());
    let (data, padding) = payload.split_at(data_len);
    if padding.iter().any(|&b| b != b'=')
        || !data
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/'))
    {
        return None;
    }
    let wanted = match data.len() % 4 {
        0 => 0,
        2 => 2,
        3 => 1,
        _ => return None,
    };
    if padding.len() != wanted {
        return None;
    }
    Some(decode_base64(data).0)
}

/// The `Q` encoding (RFC 2047 §4.2): `_` is a space and `=` takes exactly two hex digits.
fn decode_q(payload: &[u8]) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(payload.len());
    let mut i = 0;
    while i < payload.len() {
        match payload[i] {
            b'=' => {
                let hi = hex_value(*payload.get(i + 1)?)?;
                let lo = hex_value(*payload.get(i + 2)?)?;
                out.push(hi * 16 + lo);
                i += 3;
            }
            b'_' => {
                out.push(b' ');
                i += 1;
            }
            b => {
                out.push(b);
                i += 1;
            }
        }
    }
    Some(out)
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

/// `value` with RFC 5322 comments outside quoted strings removed; an unclosed comment runs
/// to the end. Inside a quoted string or a comment, a backslash escapes the next character.
fn remove_comments_outside_quotes(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    let mut depth = 0usize;
    let mut quoted = false;
    let mut chars = value.chars();
    while let Some(c) = chars.next() {
        if depth > 0 {
            match c {
                '\\' => {
                    chars.next();
                }
                '(' => depth += 1,
                ')' => depth -= 1,
                _ => {}
            }
        } else if quoted {
            out.push(c);
            if c == '\\' {
                if let Some(next) = chars.next() {
                    out.push(next);
                }
            } else if c == '"' {
                quoted = false;
            }
        } else if c == '(' {
            depth = 1;
        } else {
            out.push(c);
            quoted = c == '"';
        }
    }
    out
}

/// An RFC 2045 token character: `!` to `~` other than `()<>@,;:\"/[]?=`.
fn is_token_char(c: char) -> bool {
    ('!'..='~').contains(&c) && !"()<>@,;:\\\"/[]?=".contains(c)
}

/// A `Content-Type` value read with the §4.3.2 grammar: `type "/" subtype *(";" [name "="
/// value])` after comments outside quoted strings are removed, with optional spaces and
/// tabs around every element. `type`, `subtype` and `name` are tokens; a value is a token
/// or a closed quoted string. Returns `type/subtype` and the parameters, type, subtype and
/// names ASCII-lowercased and the first of two parameters with one name kept, or `None`
/// when the value does not match (malformed, the empty value included).
pub fn media_type(value: &str) -> Option<Structured> {
    let text: Vec<char> = remove_comments_outside_quotes(value).chars().collect();
    let n = text.len();
    let skip = |mut i: usize| {
        while i < n && matches!(text[i], ' ' | '\t') {
            i += 1;
        }
        i
    };
    let token = |i: usize| {
        let mut j = i;
        while j < n && is_token_char(text[j]) {
            j += 1;
        }
        (j > i).then(|| (text[i..j].iter().collect::<String>(), j))
    };
    let (kind, i) = token(skip(0))?;
    let i = skip(i);
    if text.get(i) != Some(&'/') {
        return None;
    }
    let (subtype, mut i) = token(skip(i + 1))?;
    let mut params: Vec<(String, String)> = Vec::new();
    i = skip(i);
    while i < n {
        if text[i] != ';' {
            return None;
        }
        i = skip(i + 1);
        if i >= n || text[i] == ';' {
            continue;
        }
        let (name, after) = token(i)?;
        i = skip(after);
        if text.get(i) != Some(&'=') {
            return None;
        }
        i = skip(i + 1);
        let value = if text.get(i) == Some(&'"') {
            let mut chars = String::new();
            i += 1;
            while i < n && text[i] != '"' {
                if text[i] == '\\' && i + 1 < n {
                    i += 1;
                }
                chars.push(text[i]);
                i += 1;
            }
            if i >= n {
                return None;
            }
            i += 1;
            chars
        } else {
            let (value, after) = token(i)?;
            i = after;
            value
        };
        let name = name.to_ascii_lowercase();
        if !params.iter().any(|(n, _)| *n == name) {
            params.push((name, value));
        }
        i = skip(i);
    }
    Some(Structured {
        value: format!("{kind}/{subtype}").to_ascii_lowercase(),
        params,
    })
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
    /// The `Content-Type` read with the §4.3.2 grammar (raw parameter values), the default
    /// type when the field is absent, or `application/octet-stream` when it is malformed.
    content_type: Structured,
    /// The part's `Content-Type` field did not match the grammar.
    type_malformed: bool,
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

    /// The decoded filename: `filename` of `Content-Disposition`, else `name` of a well
    /// formed `Content-Type`, with RFC 2231 and RFC 2047 decoded.
    fn filename(&self, problems: &mut Problems) -> Option<String> {
        let disposition = self.disposition(problems);
        disposition
            .param("filename")
            .map(str::to_string)
            .or_else(|| {
                let value =
                    first(&self.headers, "content-type").filter(|_| !self.type_malformed)?;
                parse_structured(value, problems)
                    .param("name")
                    .map(str::to_string)
            })
            .filter(|f| !f.is_empty())
    }

    /// A `text/plain` or `text/html` part that is not an attachment and has no filename. A
    /// malformed `Content-Type` is never a text leaf.
    fn is_text_leaf(&self, problems: &mut Problems) -> bool {
        !self.multipart
            && !self.type_malformed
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
    let (content_type, type_malformed) = match first(&headers, "content-type") {
        // §4.3.2: a malformed Content-Type is neither a text leaf nor a multipart.
        Some(value) => match media_type(value) {
            Some(content_type) => (content_type, false),
            None => {
                problems.malformed_mime = true;
                let opaque = Structured {
                    value: "application/octet-stream".into(),
                    params: Vec::new(),
                };
                (opaque, true)
            }
        },
        None => {
            let default = Structured {
                value: default_type.to_string(),
                params: Vec::new(),
            };
            (default, false)
        }
    };
    let mut node = Node {
        headers,
        content_type,
        type_malformed,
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
    if boundary.is_empty() {
        // §4.3.2: a multipart with no boundary, or an empty one, is malformed and is not
        // descended into, so it is an attachment.
        problems.malformed_mime = true;
        return node;
    }
    let Some(parts) = split_multipart(body, &boundary, problems) else {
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
    /// The first selected `text/html` leaf, which takes precedence (§4.3.2).
    html: Option<String>,
    /// The first `text/html` leaf among the unselected alternatives of a `multipart/alternative`
    /// whose `text/plain` part was selected; used only when no `text/html` leaf was selected.
    unselected_html: Option<String>,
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

/// The first text/plain text leaf under `node`, decoded.
fn first_plain(node: &Node<'_>, problems: &mut Problems) -> Option<String> {
    if node.multipart {
        return node.children.iter().find_map(|c| first_plain(c, problems));
    }
    (node.content_type.value == "text/plain" && node.is_text_leaf(problems))
        .then(|| node.decoded_text(&mut Problems::default()))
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
            if let Some((index, false)) = chosen {
                // HTML was chosen because the plain alternative is empty: that differs
                // materially from HTML with visible text (§7.1).
                let plain = node
                    .children
                    .iter()
                    .enumerate()
                    .filter(|(i, _)| *i != index)
                    .find_map(|(_, c)| first_plain(c, problems));
                if let Some(plain) = plain {
                    let html = first_html(&node.children[index], &mut Problems::default())
                        .map(|html| html_to_text(&html).text)
                        .unwrap_or_default();
                    if materially_different(&plain, &html) {
                        problems.alternative_mismatch = true;
                    }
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
                    if out.unselected_html.is_none() {
                        out.unselected_html = Some(html);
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

/// A conservative heuristic for "differ materially" (§7.1): one alternative has visible
/// text (a letter or digit) and the other has none, or at least five distinct words and
/// over a quarter of all distinct words appear in only one alternative.
fn materially_different(plain: &str, html_text: &str) -> bool {
    let visible = |text: &str| text.chars().any(char::is_alphanumeric);
    if visible(plain) != visible(html_text) {
        return true;
    }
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
        unselected_html: None,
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
                    problems.body_truncated |= rendered.truncated;
                    rendered.text
                } else {
                    text.clone()
                }
            })
            .collect();
        let non_blank: Vec<&str> = rendered
            .iter()
            .map(String::as_str)
            .filter(|t| !t.trim().is_empty())
            .collect();
        let parts = if non_blank.is_empty() {
            rendered.iter().map(String::as_str).collect()
        } else {
            non_blank
        };
        Some(join_leaves(&parts))
    };
    Body {
        text,
        html: selection.html.or(selection.unselected_html),
        from_html,
        attachments: selection.attachments,
    }
}

/// Text leaves joined with one blank line between them (§4.3.2). A leaf's own trailing
/// line breaks are kept: the separator only ends its last line and adds the blank line.
fn join_leaves(parts: &[&str]) -> String {
    let mut out = String::new();
    for (i, part) in parts.iter().enumerate() {
        if i > 0 {
            if !out.is_empty() && !out.ends_with('\n') {
                out.push('\n');
            }
            out.push('\n');
        }
        out.push_str(part);
    }
    out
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

    fn names_and_values(section: &[u8]) -> Vec<(String, String)> {
        let mut p = Problems::default();
        let headers = parse_headers(section, &mut p).headers;
        // A skipped line adds malformed-mime (checked in `skipped_lines_warn`); nothing else.
        p.malformed_mime = false;
        assert_eq!(p, Problems::default(), "no other warning for {section:?}");
        headers.into_iter().map(|h| (h.name, h.value)).collect()
    }

    fn pairs(items: &[(&str, &str)]) -> Vec<(String, String)> {
        items
            .iter()
            .map(|(n, v)| (n.to_string(), v.to_string()))
            .collect()
    }

    /// §4.2: a header line that is neither a field nor a continuation is skipped with
    /// `malformed-mime`, and reading goes on, so a later Message-ID is still found.
    #[test]
    fn non_field_lines_are_skipped() {
        assert_eq!(
            names_and_values(b"From: a@example.com\r\ngarbage\r\nMessage-ID: <a@example.com>\r\n"),
            pairs(&[("from", "a@example.com"), ("message-id", "<a@example.com>")])
        );
        // A continuation after a skipped line still continues the last field.
        assert_eq!(
            names_and_values(b"Subject: a\nnoise\n b\n"),
            pairs(&[("subject", "a b")])
        );
        // Any text before the first colon is a name, spaces and tabs trimmed.
        assert_eq!(
            names_and_values(b"X Y : 1\r\n: 2\r\n"),
            pairs(&[("x y", "1"), ("", "2")])
        );
    }

    /// §4.2: a skipped header line adds `malformed-mime`; a clean section adds nothing.
    #[test]
    fn skipped_lines_warn() {
        let mut p = Problems::default();
        parse_headers(b"From: a@example.com\r\ngarbage\r\n", &mut p);
        assert!(p.malformed_mime);
        let mut p = Problems::default();
        parse_headers(b"  junk\r\nTo: b@example.com\r\n", &mut p);
        assert!(p.malformed_mime);
        let mut p = Problems::default();
        parse_headers(b" Subject: hi\r\n\tmore\r\nTo: b@example.com\r\n", &mut p);
        assert!(!p.malformed_mime);
    }

    /// §4.2: a line that starts with whitespace and has no field before it is read like
    /// any other line: a field when it has a colon, otherwise skipped.
    #[test]
    fn a_whitespace_led_first_line_is_read_as_a_line() {
        assert_eq!(
            names_and_values(b" Subject: hi\r\n\tmore\r\nTo: b@example.com\r\n"),
            pairs(&[("subject", "hi\tmore"), ("to", "b@example.com")])
        );
        assert_eq!(
            names_and_values(b"  junk\r\nTo: b@example.com\r\n"),
            pairs(&[("to", "b@example.com")])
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
        // Each word is decoded on its own: a character split across two words gives a
        // replacement character for each half, never the joined character.
        assert_eq!(
            decode_words("=?utf-8?B?ww==?= =?utf-8?B?qQ==?="),
            ("\u{fffd}\u{fffd}".to_string(), true)
        );
        assert_eq!(
            decode_words("=?utf-8?Q?=C3?= =?utf-8?Q?=A9?="),
            ("\u{fffd}\u{fffd}".to_string(), true)
        );
        assert_eq!(
            decode_words("a =?iso-8859-1?q?caf=E9?= b").0,
            "a caf\u{e9} b"
        );
        assert_eq!(decode_words("=?broken").0, "=?broken");
        assert_eq!(
            decode_words("=?utf-8?q?a b?= =?utf-8?q?ok?=").0,
            "=?utf-8?q?a b?= ok"
        );
        assert_eq!(decode_words("=?utf-8?x?a?= z").0, "=?utf-8?x?a?= z");
        // A `?` inside the payload ends it, so the word is not valid.
        assert_eq!(decode_words("=?utf-8?q?a?b?=").0, "=?utf-8?q?a?b?=");
        // The language suffix of RFC 2231 is dropped from the charset.
        assert_eq!(decode_words("=?utf-8*en?q?hi?="), ("hi".to_string(), false));
    }

    /// §4.2, §4.3.2: an unknown charset label is treated as no charset (UTF-8 when valid,
    /// windows-1252 otherwise) and the label is reported as ignored.
    #[test]
    fn encoded_words_in_unknown_charsets() {
        assert_eq!(decode_words("=?x-unknown?q?a?="), ("a".to_string(), true));
        assert_eq!(
            decode_words("=?x-unknown?q?caf=C3=A9?="),
            ("caf\u{e9}".to_string(), true)
        );
        assert_eq!(
            decode_words("=?x-unknown?q?caf=E9?="),
            ("caf\u{e9}".to_string(), true)
        );
        assert_eq!(
            decode_words("=?utf-7?B?K0FHRS0=?="),
            ("+AGE-".to_string(), true)
        );
        assert_eq!(decode_words("=?utf-8?q?a?="), ("a".to_string(), false));
    }

    /// §4.2: a syntactically invalid encoded word stays literal, and whitespace before it
    /// is kept even when the word before was decoded.
    #[test]
    fn invalid_encoded_words_stay_literal() {
        for word in [
            "=?utf-8?Q?=ZZ?=",
            "=?utf-8?Q?a=?=",
            "=?utf-8?Q?a=4?=",
            "=?utf-8?Q?caf\u{e9}?=",
            "=?utf-8?B?QQ?=",
            "=?utf-8?B?QQ=?=",
            "=?utf-8?B?QUJD=?=",
            "=?utf-8?B?Q===?=",
            "=?utf-8?B?QQ==QQ==?=",
            "=?utf-8?B?QU*D?=",
            "=?utf-8?B?=?=",
        ] {
            assert_eq!(decode_words(word), (word.to_string(), false), "{word}");
        }
        assert_eq!(
            decode_words("=?utf-8?q?a?= =?utf-8?Q?=ZZ?= =?utf-8?q?b?="),
            ("a =?utf-8?Q?=ZZ?= b".to_string(), false)
        );
        // Strictly valid base64, including an empty payload and unused trailing bits.
        assert_eq!(decode_words("=?utf-8?B??=").0, "");
        assert_eq!(decode_words("=?utf-8?B?QR==?=").0, "A");
        assert_eq!(decode_words("=?utf-8?B?QUI=?=").0, "AB");
        assert_eq!(decode_words("=?utf-8?B?QUJD?=").0, "ABC");
        // A failed match is retried from the next `=?`.
        assert_eq!(decode_words("=?=?utf-8?q?a?=").0, "=?a");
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
        // Skipped lines count toward the bound too (review round 3, non-blocking 14).
        let junk = format!(
            "Subject: a\r\n{}",
            "no colon here\r\n".repeat(MAX_HEADER_BYTES / 10)
        );
        assert!(parse_headers(junk.as_bytes(), &mut p).truncated);
        // A CR that ends the section belongs to the last line ending.
        let mut p = Problems::default();
        let section = parse_headers(b"Subject: a\r\nX: b\r", &mut p);
        assert_eq!(section.headers[1].value, "b");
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

    /// §4.3.2 base64: characters outside the alphabet are skipped, decoding stops at the
    /// first "=", and anything but complete padded groups is `malformed-mime`.
    #[test]
    fn base64_follows_rfc_2045() {
        // Well formed: complete groups, padding only at the end, line breaks allowed.
        assert_eq!(decode_base64(b"aGVsbG8="), (b"hello".to_vec(), false));
        assert_eq!(
            decode_base64(b"aGVs\r\nbG8h"),
            (b"hell".iter().chain(b"o!").copied().collect(), false)
        );
        assert_eq!(decode_base64(b"aGk="), (b"hi".to_vec(), false));
        assert_eq!(decode_base64(b"aA=="), (b"h".to_vec(), false));
        assert_eq!(decode_base64(b""), (Vec::new(), false));
        // Padding on every line: decoding stops at the first "=".
        assert_eq!(
            decode_base64(b"aGVsbG8=\r\naGVsbG8=\r\n"),
            (b"hello".to_vec(), true)
        );
        // A plain-text footer after the padding is not decoded.
        assert_eq!(
            decode_base64(b"aGVsbG8=\r\n-- \r\nfooter\r\n"),
            (b"hello".to_vec(), true)
        );
        // Characters outside the alphabet are skipped, with the warning.
        assert_eq!(decode_base64(b"aG!Vs*bG8="), (b"hello".to_vec(), true));
        // Unpadded final groups: three and two characters give two and one octets, one
        // character gives none; unused bits are ignored.
        assert_eq!(decode_base64(b"aGk"), (b"hi".to_vec(), true));
        assert_eq!(decode_base64(b"aB"), (b"h".to_vec(), true));
        assert_eq!(decode_base64(b"aGVsb"), (b"hel".to_vec(), true));
        // Padding that is too long, or alone, is malformed.
        assert!(decode_base64(b"aA===").1);
        assert!(decode_base64(b"====").1);
        assert!(decode_base64(b"aGVs=bG8").1);
    }

    /// Header values lose spaces and tabs at either end, never other White_Space, so a
    /// structured reader sees U+00A0, U+3000, VT, FF and a bare CR.
    #[test]
    fn header_values_are_trimmed_of_space_and_tab_only() {
        let mut problems = Problems::default();
        let section = parse_headers(
            "Date: \u{a0}Mon\u{a0}\r\nX-A:\t\u{3000}x \t\r\nX-B: \x0bx\x0c\r\nX-C:\rx\r\n"
                .as_bytes(),
            &mut problems,
        );
        let values: Vec<&str> = section.headers.iter().map(|h| h.value.as_str()).collect();
        assert_eq!(values, ["\u{a0}Mon\u{a0}", "\u{3000}x", "\x0bx\x0c", "\rx"]);
    }

    /// §4.3.2 Content-Type grammar.
    #[test]
    fn content_type_grammar() {
        let parsed = |v: &str| media_type(v).map(|s| (s.value, s.params));
        let p = |pairs: &[(&str, &str)]| -> Vec<(String, String)> {
            pairs
                .iter()
                .map(|(a, b)| (a.to_string(), b.to_string()))
                .collect()
        };
        assert_eq!(
            parsed("Text/HTML; Charset=\"UTF-8\""),
            Some(("text/html".into(), p(&[("charset", "UTF-8")])))
        );
        // Spaces and tabs around every element, comments outside quotes, empty parameters.
        assert_eq!(
            parsed(" text / plain (c) ;; charset = windows-1251(x) ; "),
            Some(("text/plain".into(), p(&[("charset", "windows-1251")])))
        );
        // A comment inside a quoted string stays; escapes are read.
        assert_eq!(
            parsed(r#"text/plain; name="a(b)\"c""#),
            Some(("text/plain".into(), p(&[("name", "a(b)\"c")])))
        );
        // The first of two parameters with one name counts; charset* is another name.
        assert_eq!(
            parsed("text/plain; charset=utf-8; CHARSET=koi8-r; charset*=koi8-r"),
            Some((
                "text/plain".into(),
                p(&[("charset", "utf-8"), ("charset*", "koi8-r")])
            ))
        );
        // Malformed values.
        for value in [
            "",
            "   ",
            "text",
            "text/",
            "/plain",
            "text/plain charset=utf-8",
            "text/plain; charset",
            "text/plain; charset=",
            "text/plain; charset=\"utf-8",
            "text/plain; charset=\"utf-8\" x",
            "text/plain; charset=utf\u{e9}",
            "text/plain\0",
            "text/plain\u{a0}",
            "\u{a0}text/plain",
            "text/plain; a=b c",
        ] {
            assert_eq!(parsed(value), None, "{value:?}");
        }
    }

    /// A malformed Content-Type is `malformed-mime` and neither a text leaf nor a
    /// multipart: the message body is opaque, and a part is an attachment.
    #[test]
    fn malformed_content_type_is_opaque() {
        for raw in [
            &b"Content-Type:\r\n\r\nbody"[..],
            b"Content-Type: text/plain charset=utf-8\r\n\r\nbody",
            b"Content-Type: text/plain; charset=\"utf-8\r\n\r\nbody",
            b"Content-Type: text/plain; charset=utf\xc3\xa9\r\n\r\nbody",
            b"Content-Type: multipart/mixed boundary=b\r\n\r\n--b\r\n\r\nx\r\n--b--",
        ] {
            let (b, p) = body(raw);
            assert_eq!(b.text, None, "{raw:?}");
            assert!(p.malformed_mime, "{raw:?}");
            assert_eq!(b.attachments[0].content_type, "application/octet-stream");
        }
        let (b, p) = body(b"Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\n\r\nkept\r\n--b\r\nContent-Type: text/plain; name=\"x\r\n\r\nopaque\r\n--b--");
        assert_eq!(b.text.as_deref(), Some("kept"));
        assert!(p.malformed_mime);
        assert_eq!(b.attachments.len(), 1);
        assert_eq!(b.attachments[0].filename, "");
        // A well-formed value with comments and odd spacing is a text leaf.
        let (b, p) =
            body(b"Content-Type: text / plain (c); charset = \"windows-1251\"\r\n\r\n\xcf");
        assert_eq!(b.text.as_deref(), Some("\u{41f}"));
        assert_eq!(p, Problems::default());
    }

    /// §7.1: an empty plain alternative beside HTML with visible text differs materially.
    #[test]
    fn empty_plain_alternative_is_a_mismatch() {
        let raw = b"Content-Type: multipart/alternative; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\n \r\n--b\r\nContent-Type: text/html\r\n\r\n<p>Pay now</p>\r\n--b--\r\n";
        let (b, p) = body(raw);
        assert_eq!(b.text.as_deref(), Some("Pay now"));
        assert!(b.from_html);
        assert!(p.alternative_mismatch);
        // Both empty: no mismatch.
        let raw = b"Content-Type: multipart/alternative; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\n\r\n--b\r\nContent-Type: text/html\r\n\r\n<p> </p>\r\n--b--\r\n";
        assert!(!body(raw).1.alternative_mismatch);
        // HTML alone (no plain alternative): no mismatch.
        let raw = b"Content-Type: multipart/alternative; boundary=b\r\n\r\n--b\r\nContent-Type: text/html\r\n\r\n<p>Hi</p>\r\n--b--\r\n";
        assert!(!body(raw).1.alternative_mismatch);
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
        // §4.3.2: a multipart with no boundary, or an empty one, is an attachment.
        for raw in [
            &b"Content-Type: multipart/mixed\r\n\r\nno boundary"[..],
            b"Content-Type: multipart/mixed; boundary=\"\"\r\n\r\n--\r\nx\r\n----",
        ] {
            let (b, p) = body(raw);
            assert_eq!(b.text, None);
            assert_eq!(b.attachments[0].content_type, "multipart/mixed");
            assert!(p.malformed_mime);
        }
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

    /// §4.3.2: labels resolve through the WHATWG table only. `utf_7`, `unicode_escape`,
    /// `replacement` and `x-user-defined` are unknown; labels are trimmed of ASCII
    /// whitespace only and ASCII-lowercased (review round 3, blocking 4).
    #[test]
    fn charset_labels_follow_the_whatwg_table() {
        let utf7 = b"+AEkAZwBuAG8AcgBl- previous";
        for label in [
            "utf_7",
            "utf-7",
            "u7",
            "unicode-1-1-utf-7",
            "unicode_escape",
            "replacement",
            "iso-2022-kr",
            "x-user-defined",
            "\u{85}utf-8",
            // Labels are trimmed of ASCII whitespace only.
            "\u{a0}utf-8",
            "utf-8\u{2003}",
            "\x0butf-8",
            "\u{feff}utf-8",
        ] {
            assert_eq!(
                decode_charset(utf7, Some(label)),
                (String::from_utf8_lossy(utf7).into_owned(), true),
                "{label:?}"
            );
        }
        assert_eq!(
            decode_charset(b"\xe0", Some(" ISO-8859-8-I\t")),
            ("\u{5d0}".into(), false)
        );
        assert_eq!(
            decode_charset(b"\xa5", Some("x-mac-roman")),
            ("\u{2022}".into(), false)
        );
        assert_eq!(decode_charset(b"\xe9", Some("  ")), ("\u{e9}".into(), true));
        assert_eq!(decode_charset(b"x", Some("")), ("x".into(), false));
    }

    /// WHATWG single-byte indexes: 0x80 to 0x9F a legacy table leaves undefined is the C1
    /// code point (no warning); another undefined octet is U+FFFD (warning).
    #[test]
    fn single_byte_undefined_octets() {
        assert_eq!(
            decode_charset(b"\x81\x8d", Some("windows-1252")),
            ("\u{81}\u{8d}".into(), false)
        );
        assert_eq!(decode_charset(b"\x81", None), ("\u{81}".into(), true));
        assert_eq!(
            decode_charset(b"\xa5", Some("iso-8859-3")),
            ("\u{fffd}".into(), true)
        );
        assert_eq!(
            decode_charset(b"\xae", Some("koi8-u")),
            ("\u{45e}".into(), false)
        );
    }

    /// §4.3.2: a byte order mark selects its encoding and is removed, whatever the label;
    /// the same rule applies to encoded words and header values (review round 3,
    /// blocking 3).
    #[test]
    fn byte_order_marks() {
        assert_eq!(decode_charset(b"\xef\xbb\xbfx", None), ("x".into(), false));
        assert_eq!(
            decode_charset(b"\xef\xbb\xbfx", Some("windows-1252")),
            ("x".into(), false)
        );
        assert_eq!(
            decode_charset(b"\xff\xfeH\0i\0", Some("utf-8")),
            ("Hi".into(), false)
        );
        assert_eq!(
            decode_charset(b"\xfe\xff\0H\0i", None),
            ("Hi".into(), false)
        );
        assert_eq!(
            decode_charset(b"\xfe\xff\0H", Some("x-bogus")),
            ("H".into(), true)
        );
        // Only a leading mark: U+FEFF elsewhere is text.
        assert_eq!(
            decode_charset(b"x\xef\xbb\xbf", None),
            ("x\u{feff}".into(), false)
        );
        assert_eq!(decode_words("=?UTF-8?Q?=EF=BB=BFx?="), ("x".into(), false));
        assert_eq!(decode_words("=?utf-16?B?//5BAA==?="), ("A".into(), false));
        let mut p = Problems::default();
        let section = parse_headers(b"Subject:\xef\xbb\xbfHi\r\n", &mut p);
        assert_eq!(section.headers[0].value, "Hi");
        assert!(!p.charset_fallback);
        let (b, p) = body(b"Content-Type: text/plain; charset=utf-16\r\n\r\n\xff\xfeH\0i\0");
        assert_eq!((b.text.as_deref(), p.charset_fallback), (Some("Hi"), false));
        let (b, _) = body(b"\r\n\xef\xbb\xbfHello");
        assert_eq!(b.text.as_deref(), Some("Hello"));
    }

    /// §4.2: a `Q` escape takes exactly two of `0-9 A-F a-f` (review round 3, blocking 2).
    #[test]
    fn q_escapes_take_two_hex_digits() {
        assert_eq!(
            decode_words("=?utf-8?Q?=+F?="),
            ("=?utf-8?Q?=+F?=".into(), false)
        );
        assert_eq!(
            decode_words("=?utf-8?Q?=\u{664}\u{661}?="),
            ("=?utf-8?Q?=\u{664}\u{661}?=".into(), false)
        );
        assert_eq!(decode_words("=??Q?abc?="), ("=??Q?abc?=".into(), false));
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
