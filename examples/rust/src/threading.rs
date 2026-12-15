//! Threading (AECS-1 §5): Message-ID validity, extraction from `References` and
//! `In-Reply-To`, and the four-rule `threadId` algorithm with its source.

use serde::Serialize;
use unicode_normalization::UnicodeNormalization;

use crate::hex::sha256_hex;

/// Which rule of §5.3 produced a `threadId`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum ThreadIdSource {
    References,
    InReplyTo,
    MessageId,
    Fallback,
}

impl ThreadIdSource {
    pub fn as_str(self) -> &'static str {
        match self {
            ThreadIdSource::References => "references",
            ThreadIdSource::InReplyTo => "in-reply-to",
            ThreadIdSource::MessageId => "message-id",
            ThreadIdSource::Fallback => "fallback",
        }
    }
}

/// The header-derived inputs to §5.3. Every value is as found in the message, except
/// `references`, which holds the entries already extracted per §5.2.
#[derive(Clone, Debug, Default)]
pub struct ThreadInput<'a> {
    pub message_id: Option<&'a str>,
    pub in_reply_to: Option<&'a str>,
    pub references: &'a [String],
    /// The addr-spec of `metadata.from`, any case. Lowercased for the hash (§5.5).
    pub from_email: Option<&'a str>,
    /// The decoded subject.
    pub subject: Option<&'a str>,
    /// `metadata.date`: the §6 ISO 8601 UTC form, or `None`.
    pub date: Option<&'a str>,
}

/// Remove surrounding whitespace and one optional pair of enclosing angle brackets (§5.1).
pub fn strip_id(raw: &str) -> &str {
    let value = raw.trim();
    if value.len() >= 2 && value.starts_with('<') && value.ends_with('>') {
        &value[1..value.len() - 1]
    } else {
        value
    }
}

/// The normalised value when `raw` is a valid Message-ID under §5.1, else `None`.
///
/// Valid means: after trimming and stripping one pair of brackets, non-empty, no
/// whitespace and no control character, exactly one `@`, and at least one character on
/// each side. No stricter grammar is applied, because the §5.3 result must not depend on
/// one.
pub fn valid_message_id(raw: Option<&str>) -> Option<&str> {
    let value = strip_id(raw?);
    if value.chars().any(|c| c.is_whitespace() || c.is_control()) {
        return None;
    }
    let mut parts = value.split('@');
    let left = parts.next()?;
    let right = parts.next()?;
    if parts.next().is_some() || left.is_empty() || right.is_empty() {
        return None;
    }
    Some(value)
}

/// Unfold a header value: remove a line break that is followed by a space or tab.
pub fn unfold(value: &str) -> String {
    let bytes = value.as_bytes();
    let mut out = String::with_capacity(value.len());
    let mut i = 0;
    let mut last = 0;
    while i < bytes.len() {
        let skip = if bytes[i] == b'\r' && bytes.get(i + 1) == Some(&b'\n') {
            2
        } else if bytes[i] == b'\n' {
            1
        } else {
            0
        };
        if skip > 0 && matches!(bytes.get(i + skip), Some(b' ' | b'\t')) {
            out.push_str(&value[last..i]);
            i += skip;
            last = i;
        } else {
            i += 1;
        }
    }
    out.push_str(&value[last..]);
    out
}

/// Remove RFC 5322 comments: parenthesised, nestable, with backslash escapes.
pub fn remove_comments(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    let mut depth = 0usize;
    let mut escaped = false;
    for ch in value.chars() {
        if escaped {
            escaped = false;
            if depth == 0 {
                out.push(ch);
            }
            continue;
        }
        match ch {
            '\\' => {
                escaped = true;
                if depth == 0 {
                    out.push(ch);
                }
            }
            '(' => depth += 1,
            ')' if depth > 0 => depth -= 1,
            _ if depth == 0 => out.push(ch),
            _ => {}
        }
    }
    out
}

/// Extract Message-IDs from a `References` or `In-Reply-To` value (§5.2): every
/// `<...>` run without `<`, `>` or whitespace inside, or, when there is none, the
/// pieces between whitespace and commas that contain neither `<` nor `>`.
pub fn extract_ids(value: Option<&str>) -> Vec<String> {
    let Some(value) = value else {
        return Vec::new();
    };
    let text = remove_comments(&unfold(value));
    let mut found = Vec::new();
    let mut start: Option<usize> = None;
    for (i, ch) in text.char_indices() {
        match ch {
            '<' => start = Some(i + 1),
            '>' => {
                if let Some(s) = start.take() {
                    if i > s {
                        found.push(text[s..i].to_string());
                    }
                }
            }
            c if c.is_whitespace() => start = None,
            _ => {}
        }
    }
    if !found.is_empty() {
        return found;
    }
    text.split(|c: char| c.is_whitespace() || c == ',')
        .filter(|piece| !piece.is_empty() && !piece.contains(['<', '>']))
        .map(str::to_string)
        .collect()
}

/// `threadId` and its source per §5.3.
pub fn thread_id(input: &ThreadInput<'_>) -> (String, ThreadIdSource) {
    if let Some(id) = input
        .references
        .iter()
        .find_map(|reference| valid_message_id(Some(reference)))
    {
        return (id.to_string(), ThreadIdSource::References);
    }
    if let Some(id) = valid_message_id(input.in_reply_to) {
        return (id.to_string(), ThreadIdSource::InReplyTo);
    }
    if let Some(id) = valid_message_id(input.message_id) {
        return (id.to_string(), ThreadIdSource::MessageId);
    }
    (fallback_hash(input), ThreadIdSource::Fallback)
}

/// Rule 4: SHA-256 of `from_email:subject:date`, each part NFC-normalised (§5.5).
pub fn fallback_hash(input: &ThreadInput<'_>) -> String {
    let from: String = input
        .from_email
        .unwrap_or("")
        .to_lowercase()
        .nfc()
        .collect();
    let subject: String = input
        .subject
        .unwrap_or("")
        .to_lowercase()
        .trim()
        .nfc()
        .collect();
    let date: String = input.date.unwrap_or("").nfc().collect();
    sha256_hex(format!("{from}:{subject}:{date}").as_bytes())
}

/// A deterministic synthetic Message-ID over the original octets (§4.1.1).
pub fn synthetic_message_id(octets: &[u8]) -> String {
    let digest = sha256_hex(octets);
    format!("generated-{}@aecs.local", &digest[..32])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validity_follows_section_5_1() {
        assert_eq!(valid_message_id(Some("  <a@b>  ")), Some("a@b"));
        assert_eq!(valid_message_id(Some("< a@b >")), None);
        assert_eq!(valid_message_id(Some("<foo bar@b>")), None);
        assert_eq!(valid_message_id(Some("<a\u{1}@b>")), None);
        assert_eq!(valid_message_id(Some("<a\0b@c>")), None);
        assert_eq!(valid_message_id(Some("<p1@x> (comment)")), None);
        assert_eq!(valid_message_id(Some("no-at-sign")), None);
        assert_eq!(valid_message_id(Some("two@@ats.com")), None);
        assert_eq!(valid_message_id(Some("@b")), None);
        assert_eq!(valid_message_id(Some("a@")), None);
        assert_eq!(valid_message_id(Some("<>")), None);
        assert_eq!(valid_message_id(Some("")), None);
        assert_eq!(valid_message_id(None), None);
        // Two IDs in one value contain two @ signs: not valid as a whole.
        assert_eq!(valid_message_id(Some("<p1@x> <p2@x>")), None);
    }

    #[test]
    fn extraction_follows_section_5_2() {
        assert_eq!(extract_ids(Some("<a@x> (c) <b@x>")), vec!["a@x", "b@x"]);
        assert_eq!(extract_ids(Some("<a@x>\r\n\t<b@x>")), vec!["a@x", "b@x"]);
        assert_eq!(extract_ids(Some("a@x, b@x")), vec!["a@x", "b@x"]);
        assert_eq!(extract_ids(Some("garbage, <v@x>")), vec!["v@x"]);
        assert!(extract_ids(Some("<a b@x>")).is_empty());
        assert_eq!(extract_ids(Some("a@x (unclosed <b@x>")), vec!["a@x"]);
        assert_eq!(extract_ids(Some("<<a@x>")), vec!["a@x"]);
        assert!(extract_ids(Some("   ")).is_empty());
        assert!(extract_ids(None).is_empty());
    }

    #[test]
    fn fallback_lowercases_from_and_keeps_separators() {
        let refs = Vec::new();
        let input = ThreadInput {
            references: &refs,
            from_email: Some("Eve@Example.com"),
            subject: Some("test"),
            ..Default::default()
        };
        assert_eq!(
            thread_id(&input),
            (
                "1c87d1cf731b328c86feba53ee524b3ed7cc87a9a56518c4a5e0769d28259f1e".to_string(),
                ThreadIdSource::Fallback
            )
        );
    }

    #[test]
    fn synthetic_id_uses_first_32_hex() {
        let id = synthetic_message_id(b"");
        assert_eq!(id, "generated-e3b0c44298fc1c149afbf4c8996fb924@aecs.local");
    }
}
