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
                    if comment == 0 && first_comment.is_none() {
                        first_comment = Some(std::mem::take(&mut comment_text));
                    }
                    continue;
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

fn parse_mailbox(mailbox: &str) -> Option<Address> {
    let (email, name) = match angle_range(mailbox) {
        Some((start, end)) => {
            let mut email = mailbox[start + 1..end].trim();
            // Obsolete route: <@a.example,@b.example:user@c.example>.
            if email.starts_with('@') {
                if let Some(colon) = email.rfind(':') {
                    email = email[colon + 1..].trim();
                }
            }
            let (name, _) = display_text(&mailbox[..start]);
            (email.to_string(), Some(name))
        }
        None => {
            let (email, comment) = display_text(mailbox);
            (email.replace(' ', ""), comment)
        }
    };
    if email.is_empty() {
        return None;
    }
    let name = name
        .map(|n| decode_words(&n).0.trim().to_string())
        .filter(|n| !n.is_empty());
    Some(Address { name, email })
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
        assert_eq!(parse_address_list("<@r.example:u@x>"), vec![a(None, "u@x")]);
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
