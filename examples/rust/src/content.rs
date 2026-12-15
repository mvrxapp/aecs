//! Content levels (AECS-1 §4.3): `clean` under the preservation rules of §4.3.1,
//! `segments` per §4.3.5, and `forAI` per §4.3.4, including the invisible-character rule.

use serde::Serialize;

/// Quoted lines kept as context directly above each authored line (§4.3.1 rule 3).
const QUOTE_CONTEXT_LINES: usize = 3;
/// Largest trailing block, in non-empty lines, treated as a signature (§4.3.1 rule 5).
const MAX_SIGNATURE_LINES: usize = 10;
/// Largest trailing confidentiality disclaimer, in non-empty lines (§4.3.1 rule 5).
const MAX_DISCLAIMER_LINES: usize = 15;
/// Largest block after a mobile-client line that is still treated as a signature.
const MAX_MOBILE_LINES: usize = 3;

/// The in-band truncation marker (§4.3.4). Consumers rely on `forAITruncated`, not this.
pub const TRUNCATION_MARKER: &str = "[truncated]";
/// Default `forAI` limit in Unicode code points. AECS-1 sets none; this is our choice.
pub const DEFAULT_FOR_AI_MAX_CHARS: usize = 8_000;
/// Smallest limit accepted, so a marker and some text always fit.
pub const MIN_FOR_AI_MAX_CHARS: usize = 64;

/// The result of cleaning one plain-text body.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Cleaned {
    /// `content.clean`.
    pub clean: String,
    /// `processing.cleanFallback` (§4.3.1 rule 6).
    pub fallback: bool,
}

/// One element of `content.segments` (§4.3.5).
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Segment {
    pub id: String,
    pub kind: &'static str,
    pub text: String,
}

/// `forAI` and whether it was cut.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ForAI {
    pub for_ai: Option<String>,
    pub truncated: bool,
}

// ---------------------------------------------------------------------------------------
// Small line predicates. Patterns are ASCII and matched case-insensitively.

fn starts_with_ci(s: &str, prefix: &str) -> bool {
    s.len() >= prefix.len()
        && s.is_char_boundary(prefix.len())
        && s[..prefix.len()].eq_ignore_ascii_case(prefix)
}

fn ends_with_ci(s: &str, suffix: &str) -> bool {
    s.len() >= suffix.len()
        && s.is_char_boundary(s.len() - suffix.len())
        && s[s.len() - suffix.len()..].eq_ignore_ascii_case(suffix)
}

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// A line whose first non-whitespace character is `>`.
fn is_quoted(line: &str) -> bool {
    line.trim_start().starts_with('>')
}

/// `^On\b.+` on a trimmed line.
fn starts_with_on(line: &str) -> bool {
    starts_with_ci(line, "on") && line[2..].chars().next().is_some_and(|c| !is_word_char(c))
}

/// "On <date>, <name> wrote:" on one line, or wrapped onto a second line ending "wrote:".
fn is_attribution(lines: &[&str], index: usize) -> bool {
    let line = lines[index].trim();
    if !starts_with_on(line) {
        return false;
    }
    if ends_with_ci(line, "wrote:") && line.len() > "on".len() + "wrote:".len() {
        return true;
    }
    let Some(next) = lines.get(index + 1).map(|l| l.trim()) else {
        return false;
    };
    if !ends_with_ci(next, "wrote:") || next.chars().count() > 80 {
        return false;
    }
    let after = lines.get(index + 2).map(|l| l.trim()).unwrap_or("");
    after.is_empty() || after.starts_with('>')
}

/// A dash run, a phrase, a dash run: `^[-_]{2,}\s*<phrase>\s*[-_]{2,}$`.
fn is_banner(line: &str, phrase: &str, dash_chars: &[char]) -> bool {
    let line = line.trim();
    let lead = line.chars().take_while(|c| dash_chars.contains(c)).count();
    let trail = line
        .chars()
        .rev()
        .take_while(|c| dash_chars.contains(c))
        .count();
    if lead < 2 || trail < 2 || lead + trail >= line.chars().count() {
        return false;
    }
    let inner: String = line
        .chars()
        .skip(lead)
        .take(line.chars().count() - lead - trail)
        .collect();
    inner.trim().eq_ignore_ascii_case(phrase)
}

fn is_original_message(line: &str) -> bool {
    is_banner(line, "Original Message", &['-'])
}

/// A forwarded-message marker, for example `---------- Forwarded message ---------`.
pub fn is_forward_marker(line: &str) -> bool {
    is_banner(line, "Forwarded message", &['-', '_'])
        || line.trim().eq_ignore_ascii_case("Begin forwarded message:")
}

/// A line made only of divider characters (§4.3.1 rule 4), at least three of them.
fn is_divider(line: &str) -> bool {
    let line = line.trim();
    line.chars().count() >= 3
        && line
            .chars()
            .all(|c| matches!(c, '_' | '-' | '=' | '*' | '~'))
}

/// `Name:` followed by whitespace and at least one more character.
fn is_header_line(line: &str, names: &[&str]) -> bool {
    names.iter().any(|name| {
        let prefix = format!("{name}:");
        starts_with_ci(line, &prefix)
            && line[prefix.len()..].starts_with(|c: char| c.is_whitespace())
            && !line[prefix.len()..].trim().is_empty()
    })
}

/// A `From:` line followed within five lines by `Sent:`, `Date:`, `To:` or `Subject:`.
fn is_header_block(lines: &[&str], index: usize) -> bool {
    let Some(line) = lines.get(index) else {
        return false;
    };
    if !is_header_line(line.trim(), &["From"]) {
        return false;
    }
    lines
        .iter()
        .skip(index + 1)
        .take(5)
        .map(|l| l.trim())
        .filter(|l| !l.is_empty())
        .any(|l| is_header_line(l, &["Sent", "Date", "To", "Subject"]))
}

fn previous_non_empty(lines: &[&str], index: usize) -> Option<usize> {
    (0..index).rev().find(|&i| !lines[i].trim().is_empty())
}

fn next_non_empty(lines: &[&str], index: usize) -> Option<usize> {
    (index + 1..lines.len()).find(|&i| !lines[i].trim().is_empty())
}

/// A header block that is not directly under a forwarded-message marker.
fn is_history_header_block(lines: &[&str], index: usize) -> bool {
    is_header_block(lines, index)
        && !previous_non_empty(lines, index).is_some_and(|p| is_forward_marker(lines[p]))
}

/// Index where unprefixed history starts (§4.3.1), if any.
fn history_start(lines: &[&str]) -> Option<usize> {
    (0..lines.len()).find(|&i| {
        let line = lines[i];
        if is_original_message(line) {
            return true;
        }
        if is_divider(line) {
            // A divider directly above an `Original Message` separator line or a history
            // header block belongs to the history.
            return next_non_empty(lines, i).is_some_and(|n| {
                is_original_message(lines[n]) || is_history_header_block(lines, n)
            });
        }
        is_history_header_block(lines, i)
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Blank,
    Quoted,
    Attribution,
    Authored,
}

fn classify(lines: &[&str]) -> Vec<Kind> {
    (0..lines.len())
        .map(|i| {
            let line = lines[i].trim();
            if line.is_empty() {
                Kind::Blank
            } else if line.starts_with('>') {
                Kind::Quoted
            } else if is_attribution(lines, i)
                || (i > 0 && ends_with_ci(line, "wrote:") && is_attribution(lines, i - 1))
            {
                Kind::Attribution
            } else {
                Kind::Authored
            }
        })
        .collect()
}

// ---------------------------------------------------------------------------------------
// Whitespace.

/// LF line endings: CRLF and lone CR become LF.
pub fn to_lf(text: &str) -> String {
    text.replace("\r\n", "\n").replace('\r', "\n")
}

/// Trailing whitespace removed from each line, runs of blank lines collapsed to one, and
/// leading and trailing blank lines removed.
pub fn normalize_whitespace(text: &str) -> String {
    let mut out: Vec<&str> = Vec::new();
    for line in text.split('\n') {
        let line = line.trim_end();
        if line.is_empty() && out.last().is_none_or(|l| l.is_empty()) {
            continue;
        }
        out.push(line);
    }
    while out.last().is_some_and(|l| l.is_empty()) {
        out.pop();
    }
    out.join("\n")
}

// ---------------------------------------------------------------------------------------
// clean.

/// Remove quoted history while keeping every authored line (§4.3.1 rules 1 to 4).
pub fn strip_quoted(text: &str) -> String {
    let normalized = normalize_whitespace(&to_lf(text));
    let mut lines: Vec<&str> = normalized.split('\n').collect();
    if let Some(start) = history_start(&lines) {
        lines.truncate(start);
    }
    let kinds = classify(&lines);
    let Some(last_authored) = kinds.iter().rposition(|k| *k == Kind::Authored) else {
        return String::new();
    };
    // Everything from a forwarded-message marker on is authored content (§4.3.1), so it
    // is kept as written, quoted lines included.
    let forward_at = lines.iter().position(|l| is_forward_marker(l));

    let mut out: Vec<String> = Vec::new();
    let mut quoted: Vec<&str> = Vec::new();
    let flush = |quoted: &mut Vec<&str>, out: &mut Vec<String>| {
        let keep_from = quoted.len().saturating_sub(QUOTE_CONTEXT_LINES);
        if keep_from > 0 {
            let plural = if keep_from == 1 { "" } else { "s" };
            out.push(format!("> [{keep_from} quoted line{plural} omitted]"));
        }
        out.extend(quoted[keep_from..].iter().map(|l| l.to_string()));
        quoted.clear();
    };
    for (i, line) in lines.iter().enumerate() {
        if forward_at.is_some_and(|f| i >= f) {
            flush(&mut quoted, &mut out);
            out.extend(lines[i..].iter().map(|l| l.to_string()));
            break;
        }
        if i > last_authored {
            break;
        }
        match kinds[i] {
            Kind::Quoted => quoted.push(line),
            Kind::Authored => {
                flush(&mut quoted, &mut out);
                out.push(line.to_string());
            }
            Kind::Blank if quoted.is_empty() => out.push(String::new()),
            _ => {}
        }
    }
    normalize_whitespace(&out.join("\n"))
}

fn is_mobile_line(line: &str) -> bool {
    let line = line.trim();
    if line.chars().count() > 60 {
        return false;
    }
    [
        "sent from my ",
        "sent from outlook",
        "sent from mail for ",
        "sent from yahoo mail",
        "get outlook for ",
    ]
    .iter()
    .any(|p| starts_with_ci(line, p))
}

fn is_disclaimer_line(line: &str) -> bool {
    let lower = line.trim().to_lowercase();
    lower.starts_with("confidentiality notice")
        || lower.starts_with("confidential:")
        || lower.starts_with("the information contained in this email")
        || lower.starts_with("the information contained in this message")
        || ((lower.starts_with("this email") || lower.starts_with("this message"))
            && (lower.contains("confidential") || lower.contains("intended only")))
}

fn is_salutation(line: &str) -> bool {
    let word = line
        .trim()
        .trim_end_matches([',', '!', '.'])
        .trim()
        .to_lowercase();
    matches!(
        word.as_str(),
        "best"
            | "best regards"
            | "best wishes"
            | "regards"
            | "kind regards"
            | "warm regards"
            | "many thanks"
            | "thanks"
            | "thank you"
            | "cheers"
            | "sincerely"
            | "yours sincerely"
            | "all the best"
            | "ta"
    )
}

type LinePredicate<'a> = &'a dyn Fn(&str) -> bool;

/// Remove one short trailing signature block (§4.3.1 rule 5). A marker with more text
/// after it than the limit is a lookalike, and the text is kept.
pub fn strip_signature(text: &str) -> String {
    let normalized = normalize_whitespace(text);
    let lines: Vec<&str> = normalized.split('\n').collect();
    // Non-empty lines from each index to the end, counted once so that a body made of
    // marker lines stays linear.
    let mut non_empty_from = vec![0usize; lines.len() + 1];
    for i in (0..lines.len()).rev() {
        non_empty_from[i] = non_empty_from[i + 1] + usize::from(!lines[i].trim().is_empty());
    }
    let tail = |from: usize| non_empty_from[from];
    let cut = |at: usize| normalize_whitespace(&lines[..at].join("\n"));

    let rules: [(LinePredicate, usize); 3] = [
        (&|l: &str| l.trim() == "--", MAX_SIGNATURE_LINES + 1),
        (&is_mobile_line, MAX_MOBILE_LINES),
        (&is_disclaimer_line, MAX_DISCLAIMER_LINES),
    ];
    for (matches, limit) in rules {
        if let Some(at) = (1..lines.len()).find(|&i| matches(lines[i]) && tail(i) <= limit) {
            return cut(at);
        }
    }
    // A closing salutation near the end, followed by at most two short lines of name.
    let start = lines.len().saturating_sub(4).max(1);
    for i in start..lines.len() {
        if !is_salutation(lines[i]) {
            continue;
        }
        let rest: Vec<&str> = lines[i + 1..]
            .iter()
            .copied()
            .filter(|l| !l.trim().is_empty())
            .collect();
        let joined = rest.join(" ");
        if rest.len() <= 2 && joined.chars().count() <= 80 && !joined.contains('?') {
            return cut(i);
        }
    }
    normalized
}

/// `clean` from `text` (§4.3.1). Never empties a non-empty body (rule 6).
pub fn clean(text: &str) -> Cleaned {
    let text = to_lf(text);
    let cleaned = normalize_whitespace(&remove_invisible(&strip_signature(&strip_quoted(&text))));
    if !cleaned.is_empty() || text.is_empty() {
        return Cleaned {
            clean: cleaned,
            fallback: false,
        };
    }
    // Rule 6: clean equals text. The invisible-character rule of §4.3.4 still applies,
    // because it covers `clean` whatever produced it.
    Cleaned {
        clean: remove_invisible(&text),
        fallback: true,
    }
}

// ---------------------------------------------------------------------------------------
// Invisible characters (§4.3.4).

fn is_tag(c: char) -> bool {
    (0xE0000..=0xE007F).contains(&u32::from(c))
}

/// A tag character allowed inside an emoji tag sequence: tag digits and tag lowercase
/// letters (U+E0030 to U+E0039, U+E0061 to U+E007A).
fn is_tag_spec(c: char) -> bool {
    matches!(u32::from(c), 0xE0030..=0xE0039 | 0xE0061..=0xE007A)
}

fn is_variation_selector(c: char) -> bool {
    matches!(u32::from(c), 0xFE00..=0xFE0F | 0xE0100..=0xE01EF)
}

/// C0 controls except tab and LF, DEL, and C1 controls: removed (MUST).
fn is_forbidden_control(c: char) -> bool {
    matches!(u32::from(c), 0x00..=0x08 | 0x0B..=0x1F | 0x7F..=0x9F)
}

/// Bidirectional controls (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069),
/// U+200B, U+2060 and U+FEFF: removed (SHOULD).
fn is_removable_format(c: char) -> bool {
    matches!(
        u32::from(c),
        0x061C | 0x200E | 0x200F | 0x202A..=0x202E | 0x2066..=0x2069 | 0x200B | 0x2060 | 0xFEFF
    )
}

/// The length in chars of an emoji tag sequence starting at `chars[i]`, if one starts
/// there: U+1F3F4, then 3 to 6 tag digits or tag lowercase letters, then U+E007F.
fn tag_sequence_len(chars: &[char], i: usize) -> Option<usize> {
    if chars.get(i) != Some(&'\u{1F3F4}') {
        return None;
    }
    let specs = chars[i + 1..]
        .iter()
        .take(7)
        .take_while(|&&c| is_tag_spec(c))
        .count();
    ((3..=6).contains(&specs) && chars.get(i + 1 + specs) == Some(&'\u{E007F}'))
        .then_some(specs + 2)
}

/// The invisible-character rule (§4.3.4), its steps in order: C0 controls except tab and
/// LF, DEL and C1 controls are removed first, so that a control inside an emoji tag
/// sequence does not break it; then every Tag character outside an emoji tag sequence
/// (MUST) and bidirectional controls, U+200B, U+2060 and U+FEFF (SHOULD); then any
/// variation selector that directly follows another (MUST). U+200C and U+200D are kept.
pub fn remove_invisible(text: &str) -> String {
    let chars: Vec<char> = text.chars().filter(|&c| !is_forbidden_control(c)).collect();
    let mut out = String::with_capacity(text.len());
    let mut i = 0;
    while i < chars.len() {
        if let Some(len) = tag_sequence_len(&chars, i) {
            out.extend(&chars[i..i + len]);
            i += len;
            continue;
        }
        let c = chars[i];
        i += 1;
        if is_tag(c) || is_removable_format(c) {
            continue;
        }
        // Judged on the output, so that a selector left adjacent to another by a removal
        // is collapsed too and the rule is idempotent.
        if is_variation_selector(c) && out.chars().next_back().is_some_and(is_variation_selector) {
            continue;
        }
        out.push(c);
    }
    out
}

// ---------------------------------------------------------------------------------------
// segments (§4.3.5).

/// Whether `line` is an omission marker of the form this module writes.
fn is_omission_marker(line: &str) -> bool {
    let Some(rest) = line.strip_prefix("> [") else {
        return false;
    };
    let digits = rest.chars().take_while(char::is_ascii_digit).count();
    digits > 0
        && matches!(
            &rest[digits..],
            " quoted line omitted]" | " quoted lines omitted]"
        )
}

/// Partition `clean` into typed segments whose texts, joined by LF, equal `clean`.
pub fn segments(clean: &str) -> Vec<Segment> {
    if clean.is_empty() {
        return Vec::new();
    }
    let lines: Vec<&str> = clean.split('\n').collect();
    let forward_at = lines.iter().position(|l| is_forward_marker(l));
    let mut groups: Vec<(&'static str, Vec<&str>)> = Vec::new();
    for (i, line) in lines.iter().enumerate() {
        let kind = if forward_at.is_some_and(|f| i >= f) {
            "forwarded"
        } else if line.trim().is_empty() {
            match groups.last_mut() {
                Some((_, members)) => {
                    members.push(line);
                    continue;
                }
                None => "authored",
            }
        } else if is_omission_marker(line) {
            "omission-marker"
        } else if is_quoted(line) {
            "quoted-context"
        } else {
            "authored"
        };
        match groups.last_mut() {
            // Leading blank lines join the first segment, whatever its kind.
            Some((k, members)) if *k == kind || members.iter().all(|m| m.trim().is_empty()) => {
                *k = kind;
                members.push(line);
            }
            _ => groups.push((kind, vec![line])),
        }
    }
    groups
        .into_iter()
        .enumerate()
        .map(|(index, (kind, members))| Segment {
            id: format!("s{index}"),
            kind,
            text: members.join("\n"),
        })
        .collect()
}

// ---------------------------------------------------------------------------------------
// forAI (§4.3.4).

/// Replace `[cid:name@host]` placeholders with `[image: name]`.
fn replace_cid_placeholders(line: &str) -> String {
    let mut out = String::with_capacity(line.len());
    let mut rest = line;
    while let Some(start) = rest.find("[cid:") {
        let Some(len) = rest[start..].find(']') else {
            break;
        };
        let inner = &rest[start + 5..start + len];
        // §4.3.4: the invisible-character rule already ran; `[`, `]`, CR and LF go too.
        let name: String = inner
            .split('@')
            .next()
            .unwrap_or("")
            .chars()
            .filter(|c| !matches!(c, '[' | ']' | '\r' | '\n'))
            .collect();
        let name = name.trim();
        out.push_str(&rest[..start]);
        if !name.is_empty() && !name.contains(char::is_whitespace) {
            out.push_str(&format!("[image: {name}]"));
        }
        rest = &rest[start + len + 1..];
    }
    out.push_str(rest);
    out
}

/// Collapse a forwarded-message marker and the header block under it into one line.
fn collapse_forward_headers(lines: Vec<String>) -> Vec<String> {
    let Some(at) = lines.iter().position(|l| is_forward_marker(l)) else {
        return lines;
    };
    let mut i = at + 1;
    while i < lines.len() && lines[i].trim().is_empty() {
        i += 1;
    }
    let mut fields = Vec::new();
    while i < lines.len()
        && is_header_line(
            lines[i].trim(),
            &["From", "Date", "Sent", "Subject", "To", "Cc"],
        )
    {
        fields.push(lines[i].trim().to_string());
        i += 1;
    }
    let summary = if fields.is_empty() {
        "[Forwarded message]".to_string()
    } else {
        format!("[Forwarded message] {}", fields.join(" | "))
    };
    let mut out = lines[..at].to_vec();
    out.push(summary);
    out.extend(lines[i..].iter().cloned());
    out
}

fn count(text: &str) -> usize {
    text.chars().count()
}

fn first_chars(text: &str, n: usize) -> &str {
    match text.char_indices().nth(n) {
        Some((byte, _)) => &text[..byte],
        None => text,
    }
}

fn last_chars(text: &str, n: usize) -> &str {
    let total = count(text);
    if n >= total {
        return text;
    }
    match text.char_indices().nth(total - n) {
        Some((byte, _)) => &text[byte..],
        None => "",
    }
}

/// Cut `text` in the middle, keeping its beginning and end, with a marker line at the cut.
fn cut_middle(text: &str, max: usize) -> String {
    let marker = format!("\n{TRUNCATION_MARKER}\n");
    let budget = max.saturating_sub(count(&marker));
    let head_len = budget - budget / 4;
    let tail_len = budget - head_len;
    let head = first_chars(text, head_len).trim_end();
    let tail = last_chars(text, tail_len).trim_start();
    if tail.is_empty() {
        format!("{head}\n{TRUNCATION_MARKER}")
    } else {
        format!("{head}{marker}{tail}")
    }
}

/// `forAI` from `clean`, at most `max_chars` code points (raised to
/// [`MIN_FOR_AI_MAX_CHARS`]). Reduction order: quoted context, then forwarded content
/// beyond its start, then the middle of what remains.
pub fn derive_for_ai(clean: Option<&str>, max_chars: usize) -> ForAI {
    let Some(clean) = clean else {
        return ForAI {
            for_ai: None,
            truncated: false,
        };
    };
    let max = max_chars.max(MIN_FOR_AI_MAX_CHARS);
    let lines: Vec<String> = remove_invisible(clean)
        .split('\n')
        .map(replace_cid_placeholders)
        .collect();
    let text = normalize_whitespace(&collapse_forward_headers(lines).join("\n"));
    if count(&text) <= max {
        return ForAI {
            for_ai: Some(text),
            truncated: false,
        };
    }

    // 1. Replace each run of quoted context (and its omission markers) with a marker.
    let forward_at = text.split('\n').position(is_forward_marker_or_summary);
    let mut reduced: Vec<&str> = Vec::new();
    for (i, line) in text.split('\n').enumerate() {
        let in_forward = forward_at.is_some_and(|f| i >= f);
        if !in_forward && is_quoted(line) {
            if reduced.last() != Some(&TRUNCATION_MARKER) {
                reduced.push(TRUNCATION_MARKER);
            }
        } else {
            reduced.push(line);
        }
    }
    let text = normalize_whitespace(&reduced.join("\n"));
    if count(&text) <= max {
        return ForAI {
            for_ai: Some(text),
            truncated: true,
        };
    }

    // 2. Cut forwarded content beyond its start.
    let lines: Vec<String> = text.split('\n').map(String::from).collect();
    let mut text = text;
    if let Some(f) = lines.iter().position(|l| is_forward_marker_or_summary(l)) {
        let before = lines[..f].join("\n");
        let forwarded = lines[f..].join("\n");
        let tail = format!("\n{TRUNCATION_MARKER}");
        let room = max as isize - count(&before) as isize - 1 - count(&tail) as isize;
        if room >= count(&lines[f]) as isize {
            let kept = first_chars(&forwarded, room as usize).trim_end();
            let joined = if before.is_empty() {
                format!("{kept}{tail}")
            } else {
                format!("{before}\n{kept}{tail}")
            };
            return ForAI {
                for_ai: Some(joined),
                truncated: true,
            };
        }
        // Not even the start of the forward fits: keep its first line and cut the rest.
        text = if before.is_empty() {
            format!("{}\n{TRUNCATION_MARKER}", lines[f])
        } else {
            format!("{before}\n{}\n{TRUNCATION_MARKER}", lines[f])
        };
        if count(&text) <= max {
            return ForAI {
                for_ai: Some(text),
                truncated: true,
            };
        }
    }

    // 3. Cut the middle, keeping the beginning and the end.
    ForAI {
        for_ai: Some(cut_middle(&text, max)),
        truncated: true,
    }
}

fn is_forward_marker_or_summary(line: &str) -> bool {
    is_forward_marker(line) || line.starts_with("[Forwarded message")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cleaned(text: &str) -> String {
        clean(text).clean
    }

    #[test]
    fn top_post_drops_history_and_attribution() {
        let out = cleaned(
            "Thanks, fine.\n\nOn Sun, 29 Jun 2026 at 09:00, A <a@x> wrote:\n> old\n> older\n",
        );
        assert_eq!(out, "Thanks, fine.");
    }

    #[test]
    fn inline_and_bottom_posts_keep_authored_lines_with_context() {
        let out = cleaned("Intro.\n> q1\nA1.\n> q2\nA2.");
        assert_eq!(out, "Intro.\n> q1\nA1.\n> q2\nA2.");
        let out = cleaned("> 1\n> 2\n> 3\n> 4\n> 5\nNo.");
        assert_eq!(out, "> [2 quoted lines omitted]\n> 3\n> 4\n> 5\nNo.");
    }

    #[test]
    fn all_quoted_falls_back_to_text() {
        let result = clean("> only a quote");
        assert_eq!(result.clean, "> only a quote");
        assert!(result.fallback);
    }

    #[test]
    fn history_markers() {
        assert_eq!(
            cleaned("Yes.\n-----Original Message-----\nFrom: a\nold"),
            "Yes."
        );
        assert_eq!(
            cleaned("Ok.\n\n________________________________\nFrom: A <a@x>\nSent: Monday\n\nOld?"),
            "Ok."
        );
        assert_eq!(
            cleaned("Ok.\n\n=====\nFrom: A <a@x>\nDate: Monday\n\nOld?"),
            "Ok."
        );
        // A divider alone is not history.
        assert_eq!(cleaned("A\n\n_____\n\nB"), "A\n\n_____\n\nB");
        // A divider directly above an `Original Message` separator is history too.
        assert_eq!(
            cleaned("Yes.\n\n__________\n\n-----Original Message-----\nFrom: a\nold"),
            "Yes."
        );
    }

    #[test]
    fn forwarded_content_is_kept() {
        let text = "FYI.\n\n---------- Forwarded message ---------\nFrom: V <v@x>\nDate: Mon\nSubject: S\n\n> quoted in forward\nBody.";
        assert_eq!(cleaned(text), text);
        let segs = segments(text);
        assert_eq!(segs.len(), 2);
        assert_eq!(segs[0].kind, "authored");
        assert_eq!(segs[0].text, "FYI.\n");
        assert_eq!(segs[1].kind, "forwarded");
        let ai = derive_for_ai(Some(text), 8000).for_ai.unwrap();
        assert!(ai.contains("[Forwarded message] From: V <v@x> | Date: Mon | Subject: S"));
        assert!(!ai.contains("---------- Forwarded"));
    }

    #[test]
    fn signatures() {
        assert_eq!(cleaned("Hi.\n-- \nAlice\nCEO"), "Hi.");
        assert_eq!(cleaned("Hi.\nSent from my iPhone"), "Hi.");
        assert_eq!(cleaned("See you then.\n\nCheers,\nAlice"), "See you then.");
        let lookalike = "Quick.\nSent from my iPhone\n\nOne.\nTwo.\nThree.\nFour.";
        assert_eq!(cleaned(lookalike), lookalike);
        // Never strips the first line.
        assert_eq!(cleaned("Thanks"), "Thanks");
    }

    /// Linear time on a body made of signature markers and other line patterns: 800 KB
    /// in under 1 second in release and 5 seconds in debug.
    #[test]
    fn marker_lines_stay_linear() {
        let limit = if cfg!(debug_assertions) {
            std::time::Duration::from_secs(5)
        } else {
            std::time::Duration::from_secs(1)
        };
        for line in [
            "-- ",
            "Sent from my iPhone",
            "Confidentiality notice",
            "Thanks,",
            "> q",
            "On Mon, Ann wrote:",
            "From: a@example.com",
            "-----Original Message-----",
            "----------",
            "[cid:a@example.com",
        ] {
            let body = format!("{line}\n").repeat(800 * 1024 / (line.len() + 1));
            let started = std::time::Instant::now();
            let out = clean(&body);
            let _ = segments(&out.clean);
            let _ = derive_for_ai(Some(&out.clean), DEFAULT_FOR_AI_MAX_CHARS);
            let elapsed = started.elapsed();
            assert!(elapsed < limit, "{line:?}: {elapsed:?}");
        }
    }

    #[test]
    fn invisible_characters() {
        let flag = "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}";
        assert_eq!(remove_invisible(flag), flag);
        assert_eq!(remove_invisible("a\u{E0041}\u{E0042}b"), "ab");
        assert_eq!(
            remove_invisible("\u{202E}x\u{200B}y\u{2060}z\u{FEFF}"),
            "xyz"
        );
        assert_eq!(
            remove_invisible("a\u{200C}b\u{200D}c"),
            "a\u{200C}b\u{200D}c"
        );
        // A sequence without CANCEL TAG is not well formed: its tags go.
        assert_eq!(remove_invisible("\u{1F3F4}\u{E0067}x"), "\u{1F3F4}x");
        assert_eq!(cleaned("Hi\u{E0049}\u{E0047}."), "Hi.");
    }

    /// §4.3.4: U+061C, U+200E and U+200F are bidirectional controls and go too.
    #[test]
    fn bidi_marks_are_removed() {
        assert_eq!(remove_invisible("x\u{200E}y\u{200F}z\u{061C}!"), "xyz!");
    }

    /// §4.3.4: controls go first (step 1), so a control inside an emoji tag sequence
    /// leaves the sequence whole for step 2 (review round 3, blocking 8).
    #[test]
    fn controls_are_removed_before_tag_sequences() {
        let input = "x\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{1B}\u{E006E}\u{E0067}\u{E007F}y";
        assert_eq!(
            remove_invisible(input),
            "x\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}y"
        );
        // A bidi control (an optional removal) does not join a sequence: it is removed
        // with the Tag characters, not before them.
        let input = "\u{1F3F4}\u{E0067}\u{200E}\u{E0062}\u{E0065}\u{E007F}";
        assert_eq!(remove_invisible(input), "\u{1F3F4}");
    }

    /// §4.3.4: only U+1F3F4, 3 to 6 tag digits or lowercase letters, then U+E007F is kept.
    #[test]
    fn tag_sequences_are_kept_only_in_the_flag_form() {
        // A tag payload after another emoji is smuggled text, not a flag.
        let smuggled = "\u{1F600}\u{E0069}\u{E0067}\u{E006E}\u{E006F}\u{E0072}\u{E0065}\u{E007F}";
        assert_eq!(remove_invisible(smuggled), "\u{1F600}");
        // Uppercase tag letters, tag spaces and other tag characters are not in the form.
        assert_eq!(
            remove_invisible("\u{1F3F4}\u{E0047}\u{E0042}\u{E0045}\u{E007F}"),
            "\u{1F3F4}"
        );
        assert_eq!(
            remove_invisible("\u{1F3F4}\u{E0067}\u{E0020}\u{E0062}\u{E007F}"),
            "\u{1F3F4}"
        );
        // Two specs are too few, seven too many.
        assert_eq!(
            remove_invisible("\u{1F3F4}\u{E0067}\u{E0062}\u{E007F}"),
            "\u{1F3F4}"
        );
        let seven =
            "\u{1F3F4}\u{E0061}\u{E0062}\u{E0063}\u{E0064}\u{E0065}\u{E0066}\u{E0067}\u{E007F}";
        assert_eq!(remove_invisible(seven), "\u{1F3F4}");
        // Three and six are both kept; digits count.
        let three = "\u{1F3F4}\u{E0075}\u{E0073}\u{E0031}\u{E007F}";
        assert_eq!(remove_invisible(three), three);
        let six = "\u{1F3F4}\u{E0075}\u{E0073}\u{E0074}\u{E0078}\u{E0030}\u{E0039}\u{E007F}";
        assert_eq!(remove_invisible(six), six);
        // A selector between the black flag and its tags breaks the sequence.
        assert_eq!(
            remove_invisible("\u{1F3F4}\u{FE0F}\u{E0067}\u{E0062}\u{E0065}\u{E007F}"),
            "\u{1F3F4}\u{FE0F}"
        );
        // A lone CANCEL TAG and the language tag go.
        assert_eq!(remove_invisible("a\u{E007F}\u{E0001}\u{E0000}b"), "ab");
    }

    /// §4.3.4: C0 controls except tab and LF, DEL and C1 controls are removed.
    #[test]
    fn controls_are_removed() {
        assert_eq!(
            remove_invisible("a\u{0}b\u{1B}[31mc\u{7F}d\u{85}e\u{9F}f\rg\u{C}h"),
            "ab[31mcdefgh"
        );
        assert_eq!(remove_invisible("a\tb\nc"), "a\tb\nc");
        assert_eq!(cleaned("Hi\u{0}\u{1B} there"), "Hi there");
    }

    /// §4.3.4: a variation selector that follows another is removed; ZWJ and ZWNJ stay.
    #[test]
    fn stacked_variation_selectors_collapse() {
        assert_eq!(
            remove_invisible("\u{2764}\u{FE0F}\u{FE0F}\u{FE0E}x"),
            "\u{2764}\u{FE0F}x"
        );
        assert_eq!(
            remove_invisible("a\u{E0100}\u{E0101}\u{FE00}b\u{FE01}"),
            "a\u{E0100}b\u{FE01}"
        );
        // A removal does not leave two selectors side by side.
        assert_eq!(remove_invisible("a\u{FE0F}\u{200B}\u{FE0F}b"), "a\u{FE0F}b");
        let family = "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}";
        assert_eq!(remove_invisible(family), family);
        for s in [
            "a\u{FE0F}\u{0}\u{FE0F}",
            "\u{1F3F4}\u{0}\u{E0067}\u{E0062}\u{E0065}\u{E007F}",
        ] {
            let once = remove_invisible(s);
            assert_eq!(remove_invisible(&once), once);
        }
    }

    /// §4.3.4: the image placeholder's filename loses `[` and `]`.
    #[test]
    fn placeholder_filenames_lose_brackets() {
        assert_eq!(
            replace_cid_placeholders("[cid:a[b.png@example.com]"),
            "[image: ab.png]"
        );
    }

    #[test]
    fn segments_partition_clean() {
        let clean = "Intro.\n\n> [2 quoted lines omitted]\n> q\nAnswer.\n";
        let segs = segments(clean);
        let joined: Vec<&str> = segs.iter().map(|s| s.text.as_str()).collect();
        assert_eq!(joined.join("\n"), clean);
        let kinds: Vec<&str> = segs.iter().map(|s| s.kind).collect();
        assert_eq!(
            kinds,
            ["authored", "omission-marker", "quoted-context", "authored"]
        );
        assert_eq!(segs[3].id, "s3");
        assert!(segments("").is_empty());
    }

    #[test]
    fn for_ai_truncation() {
        let long = "word ".repeat(5000);
        let out = derive_for_ai(Some(&long), 1000);
        assert!(out.truncated);
        let text = out.for_ai.unwrap();
        assert!(text.chars().count() <= 1000);
        assert!(text.contains("\n[truncated]\n"));

        let quoted = format!("> {}\nShort answer.", "q ".repeat(600));
        let out = derive_for_ai(Some(&quoted), 200);
        assert!(out.truncated);
        assert_eq!(out.for_ai.as_deref(), Some("[truncated]\nShort answer."));

        let fwd = format!(
            "See below.\n---------- Forwarded message ---------\n{}",
            "body ".repeat(400)
        );
        let out = derive_for_ai(Some(&fwd), 300);
        let text = out.for_ai.unwrap();
        assert!(text.starts_with("See below.\n[Forwarded message]"));
        assert!(text.ends_with("\n[truncated]"));
        assert!(text.chars().count() <= 300);

        let multibyte = "é".repeat(3000);
        let out = derive_for_ai(Some(&multibyte), 100);
        assert!(out.for_ai.unwrap().chars().count() <= 100);
        assert_eq!(
            derive_for_ai(None, 100),
            ForAI {
                for_ai: None,
                truncated: false
            }
        );
    }

    #[test]
    fn cid_placeholders() {
        assert_eq!(
            replace_cid_placeholders("see [cid:image001.png@01D2] here"),
            "see [image: image001.png] here"
        );
        assert_eq!(replace_cid_placeholders("[cid:"), "[cid:");
    }
}
