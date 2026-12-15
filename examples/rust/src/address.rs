//! Address lists (AECS-1 §4.2): mailboxes, display names and group syntax.

use serde::Serialize;

use crate::mime::decode_words;

/// `{ "name": string | null, "email": string }`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Address {
    pub name: Option<String>,
    pub email: String,
}

/// Split an address-list value into mailbox strings. Groups are flattened into their
/// members and an empty group contributes nothing.
fn split_mailboxes(value: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut current = String::new();
    let mut in_quote = false;
    let mut escaped = false;
    let mut comment = 0usize;
    let mut angle = false;
    for c in value.chars() {
        if escaped {
            escaped = false;
            current.push(c);
            continue;
        }
        if in_quote {
            match c {
                '\\' => escaped = true,
                '"' => in_quote = false,
                _ => {}
            }
            current.push(c);
            continue;
        }
        if comment > 0 {
            match c {
                '\\' => escaped = true,
                '(' => comment += 1,
                ')' => comment -= 1,
                _ => {}
            }
            current.push(c);
            continue;
        }
        match c {
            '"' => {
                in_quote = true;
                current.push(c);
            }
            '(' => {
                comment = 1;
                current.push(c);
            }
            '<' => {
                angle = true;
                current.push(c);
            }
            '>' => {
                angle = false;
                current.push(c);
            }
            ',' | ';' if !angle => out.push(std::mem::take(&mut current)),
            // A group's display name ends at the colon and is not an address.
            ':' if !angle => current.clear(),
            _ => current.push(c),
        }
    }
    out.push(current);
    out.into_iter().filter(|m| !m.trim().is_empty()).collect()
}

/// Remove quotes (with backslash escapes) and comments, collapsing whitespace.
fn display_text(raw: &str) -> (String, Option<String>) {
    let mut text = String::new();
    let mut first_comment: Option<String> = None;
    let mut comment_text = String::new();
    let mut comment = 0usize;
    let mut in_quote = false;
    let mut escaped = false;
    for c in raw.chars() {
        if escaped {
            escaped = false;
            if comment > 0 {
                comment_text.push(c);
            } else {
                text.push(c);
            }
            continue;
        }
        if c == '\\' && (in_quote || comment > 0) {
            escaped = true;
            continue;
        }
        if comment > 0 {
            match c {
                '(' => comment += 1,
                ')' => {
                    comment -= 1;
                    if comment == 0 {
                        if first_comment.is_none() {
                            first_comment = Some(std::mem::take(&mut comment_text));
                        }
                        continue;
                    }
                }
                _ => {}
            }
            comment_text.push(c);
            continue;
        }
        match c {
            '"' => in_quote = !in_quote,
            '(' if !in_quote => comment = 1,
            _ => text.push(c),
        }
    }
    let collapse = |s: &str| s.split_whitespace().collect::<Vec<_>>().join(" ");
    let first_comment = first_comment
        .map(|c| collapse(&c))
        .filter(|c| !c.is_empty());
    (collapse(&text), first_comment)
}

/// The byte range of the top-level `<...>` in a mailbox string, if any.
fn angle_range(mailbox: &str) -> Option<(usize, usize)> {
    let mut in_quote = false;
    let mut escaped = false;
    let mut comment = 0usize;
    let mut open = None;
    for (i, c) in mailbox.char_indices() {
        if escaped {
            escaped = false;
            continue;
        }
        match c {
            '\\' if in_quote || comment > 0 => escaped = true,
            '"' if comment == 0 => in_quote = !in_quote,
            '(' if !in_quote => comment += 1,
            ')' if !in_quote && comment > 0 => comment -= 1,
            '<' if !in_quote && comment == 0 && open.is_none() => open = Some(i),
            '>' if !in_quote && comment == 0 => {
                if let Some(start) = open {
                    return Some((start, i));
                }
            }
            _ => {}
        }
    }
    None
}

/// Remove comments outside quoted strings, keeping the quoted strings as written.
fn remove_comments(entry: &str) -> String {
    let mut out = String::with_capacity(entry.len());
    let mut comment = 0usize;
    let mut in_quote = false;
    let mut escaped = false;
    for c in entry.chars() {
        if escaped {
            escaped = false;
            if comment == 0 {
                out.push(c);
            }
            continue;
        }
        if comment > 0 {
            match c {
                '\\' => escaped = true,
                '(' => comment += 1,
                ')' => comment -= 1,
                _ => {}
            }
            continue;
        }
        match c {
            '\\' if in_quote => escaped = true,
            '"' => in_quote = !in_quote,
            '(' if !in_quote => {
                comment = 1;
                continue;
            }
            _ => {}
        }
        out.push(c);
    }
    out
}

/// Whether an addr-spec is a mailbox (§4.2): no whitespace or control character, and an
/// `@` with a character on each side.
pub fn is_mailbox(addr_spec: &str) -> bool {
    !addr_spec
        .chars()
        .any(|c| c.is_whitespace() || c.is_control())
        && addr_spec
            .char_indices()
            .any(|(i, c)| c == '@' && i > 0 && i + 1 < addr_spec.len())
}

/// One entry of an address list (§4.2). Its addr-spec is the text inside its `<...>`,
/// otherwise the entry with comments removed, trimmed. An entry whose addr-spec is not a
/// mailbox is skipped.
fn parse_mailbox(entry: &str) -> Option<Address> {
    let (email, name) = match angle_range(entry) {
        Some((start, end)) => {
            let (name, _) = display_text(&entry[..start]);
            (entry[start + 1..end].to_string(), Some(name))
        }
        None => {
            let (_, comment) = display_text(entry);
            (remove_comments(entry).trim().to_string(), comment)
        }
    };
    if !is_mailbox(&email) {
        return None;
    }
    let name = name
        .map(|n| decode_words(&n).0.trim().to_string())
        .filter(|n| !n.is_empty());
    Some(Address { name, email })
}

/// The addr-spec of the first mailbox in a `From` value (§4.2, §5.5), if any.
pub fn first_mailbox(value: &str) -> Option<Address> {
    parse_address_list(value).into_iter().next()
}

/// Parse an address-list header value. Unparseable members are skipped.
pub fn parse_address_list(value: &str) -> Vec<Address> {
    split_mailboxes(value)
        .iter()
        .filter_map(|m| parse_mailbox(m))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn a(name: Option<&str>, email: &str) -> Address {
        Address {
            name: name.map(str::to_string),
            email: email.to_string(),
        }
    }

    #[test]
    fn mailboxes_and_names() {
        assert_eq!(
            parse_address_list("\"Doe, Jane\" <jane@x.example>, bob@x.example (Bob B), <c@x>"),
            vec![
                a(Some("Doe, Jane"), "jane@x.example"),
                a(Some("Bob B"), "bob@x.example"),
                a(None, "c@x")
            ]
        );
        assert_eq!(
            parse_address_list("=?UTF-8?B?UmVuw6ll?= <renee@x>"),
            vec![a(Some("Ren\u{e9}e"), "renee@x")]
        );
    }

    /// §4.2: an entry is a mailbox only when its addr-spec has no whitespace or control
    /// character and an `@` with a character on each side.
    #[test]
    fn entries_that_are_not_mailboxes_are_skipped() {
        assert_eq!(first_mailbox("MAILER-DAEMON"), None);
        assert_eq!(first_mailbox("Mail Delivery System <MAILER-DAEMON>"), None);
        assert_eq!(first_mailbox("Mailer <>"), None);
        assert_eq!(first_mailbox("a@"), None);
        assert_eq!(first_mailbox("@example.com"), None);
        assert_eq!(first_mailbox("bob @ example.com"), None);
        assert_eq!(first_mailbox("<a\u{1}b@example.com>"), None);
        // The first mailbox wins, skipping entries before it that are not mailboxes.
        assert_eq!(
            first_mailbox("MAILER-DAEMON, Sam <sam@example.com>, b@example.com"),
            Some(a(Some("Sam"), "sam@example.com"))
        );
        // Commas inside quotes, comments and angle brackets do not split entries.
        assert_eq!(
            first_mailbox("\"x, y\" (c, d) <x@example.com>"),
            Some(a(Some("x, y"), "x@example.com"))
        );
        // Without angle brackets, comments are removed and quoted strings stay.
        assert_eq!(
            first_mailbox(" \"j.d\"@example.com (J (D)) "),
            Some(a(Some("J (D)"), "\"j.d\"@example.com"))
        );
        // The text inside the brackets is the addr-spec as written.
        assert_eq!(
            first_mailbox("<@relay.example.com:u@example.com>"),
            Some(a(None, "@relay.example.com:u@example.com"))
        );
        assert_eq!(first_mailbox("A < a@example.com >"), None);
        assert_eq!(first_mailbox("Undisclosed senders:;"), None);
    }

    #[test]
    fn groups_are_flattened() {
        assert_eq!(
            parse_address_list("Team: a@x, B <b@x>;, c@x"),
            vec![a(None, "a@x"), a(Some("B"), "b@x"), a(None, "c@x")]
        );
        assert!(parse_address_list("undisclosed-recipients:;").is_empty());
        assert!(parse_address_list("").is_empty());
    }

    #[test]
    fn broken_input_does_not_panic() {
        for v in [
            "<",
            ">",
            "\"",
            "(",
            "\\",
            "a <b",
            "<a@b",
            "\"a <b@c>",
            "((x)",
            ":;:;,,",
        ] {
            let _ = parse_address_list(v);
        }
    }
}
