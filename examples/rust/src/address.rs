//! Address lists (AECS-1 §4.2): mailboxes, display names and group syntax.

use serde::Serialize;

use crate::mime::decode_words;

/// `{ "name": string | null, "email": string }`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Address {
    pub name: Option<String>,
    pub email: String,
}

/// Where a character of an address field stands (§4.2).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Context {
    Top,
    Quoted,
    Comment,
    Angle,
}

/// Split an address field into entries (§4.2), each a list of characters with their
/// context. Commas and the semicolon that ends a group end an entry; a group's colon
/// discards the group name. None of them counts inside a quoted string, a comment or
/// angle brackets, and inside angle brackets only `>` is recognised. The closing `>` is
/// at the top level.
fn address_entries(value: &str) -> Vec<Vec<(char, Context)>> {
    let mut entries = Vec::new();
    let mut current: Vec<(char, Context)> = Vec::new();
    let mut context = Context::Top;
    let mut depth = 0usize;
    let mut escaped = false;
    for c in value.chars() {
        match context {
            Context::Quoted => {
                current.push((c, context));
                if escaped {
                    escaped = false;
                } else if c == '\\' {
                    escaped = true;
                } else if c == '"' {
                    context = Context::Top;
                }
            }
            Context::Comment => {
                current.push((c, context));
                if escaped {
                    escaped = false;
                } else if c == '\\' {
                    escaped = true;
                } else if c == '(' {
                    depth += 1;
                } else if c == ')' {
                    depth -= 1;
                    if depth == 0 {
                        context = Context::Top;
                    }
                }
            }
            Context::Angle => {
                if c == '>' {
                    context = Context::Top;
                    current.push((c, Context::Top));
                } else {
                    current.push((c, context));
                }
            }
            Context::Top => match c {
                ',' | ';' => entries.push(std::mem::take(&mut current)),
                ':' => current.clear(),
                _ => {
                    match c {
                        '"' => context = Context::Quoted,
                        '(' => {
                            context = Context::Comment;
                            depth = 1;
                        }
                        '<' => context = Context::Angle,
                        _ => {}
                    }
                    current.push((c, context));
                }
            },
        }
    }
    entries.push(current);
    entries
}

/// `value` without Unicode White_Space at either end (§4.2, §5).
fn trim_white_space(value: &str) -> &str {
    value.trim_matches(char::is_whitespace)
}

/// The addr-spec and display name of one entry (§4.2). The addr-spec is the text inside
/// the first closed `<...>`, otherwise the entry with comments removed; either is trimmed
/// of White_Space. The display name is the text before the `<`, comments and double
/// quotes removed, decoded, trimmed, or `None` when empty or when there are no brackets.
/// The flag is true when decoding the display name needs `charset-fallback`.
fn entry_address(entry: &[(char, Context)]) -> (String, Option<String>, bool) {
    if let Some(open) = entry
        .iter()
        .position(|&(c, k)| c == '<' && k == Context::Angle)
    {
        let inner: String = entry[open + 1..]
            .iter()
            .take_while(|&&(_, k)| k == Context::Angle)
            .map(|&(c, _)| c)
            .collect();
        let inner_len = entry[open + 1..]
            .iter()
            .take_while(|&&(_, k)| k == Context::Angle)
            .count();
        if open + 1 + inner_len < entry.len() {
            let phrase: String = entry[..open]
                .iter()
                .filter(|&&(c, k)| k != Context::Comment && c != '"')
                .map(|&(c, _)| c)
                .collect();
            let (name, fallback) = decode_words(trim_white_space(&phrase));
            let name = trim_white_space(&name);
            return (
                trim_white_space(&inner).to_string(),
                (!name.is_empty()).then(|| name.to_string()),
                fallback,
            );
        }
    }
    let bare: String = entry
        .iter()
        .filter(|&&(_, k)| k != Context::Comment)
        .map(|&(c, _)| c)
        .collect();
    (trim_white_space(&bare).to_string(), None, false)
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

/// The first mailbox in a `From` value (§4.2, §5.5), if any.
pub fn first_mailbox(value: &str) -> Option<Address> {
    first_mailbox_checked(value).0
}

/// [`first_mailbox`], and whether decoding its display name needs `charset-fallback`
/// (§4.2: display-name encoded words carry the same warning as any other).
pub fn first_mailbox_checked(value: &str) -> (Option<Address>, bool) {
    address_entries(value)
        .iter()
        .find_map(|entry| mailbox(entry))
        .map_or((None, false), |(address, fallback)| {
            (Some(address), fallback)
        })
}

/// The mailboxes of an address-list header value, in order. Other entries are skipped.
pub fn parse_address_list(value: &str) -> Vec<Address> {
    parse_address_list_checked(value).0
}

/// [`parse_address_list`], and whether decoding any of their display names needs
/// `charset-fallback`.
pub fn parse_address_list_checked(value: &str) -> (Vec<Address>, bool) {
    let mut fallback = false;
    let list = address_entries(value)
        .iter()
        .filter_map(|entry| mailbox(entry))
        .map(|(address, fell_back)| {
            fallback |= fell_back;
            address
        })
        .collect();
    (list, fallback)
}

/// The entry as an [`Address`] when its addr-spec is a mailbox, with its fallback flag.
fn mailbox(entry: &[(char, Context)]) -> Option<(Address, bool)> {
    let (email, name, fallback) = entry_address(entry);
    is_mailbox(&email).then_some((Address { name, email }, fallback))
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
            parse_address_list(
                "\"Doe, Jane\" <jane@example.com>, bob@example.com (Bob B), <c@example.com>"
            ),
            vec![
                a(Some("Doe, Jane"), "jane@example.com"),
                // Without angle brackets there is no display name; a comment is not one.
                a(None, "bob@example.com"),
                a(None, "c@example.com")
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
            Some(a(None, "\"j.d\"@example.com"))
        );
        // The text inside the brackets is the addr-spec as written.
        assert_eq!(
            first_mailbox("<@relay.example.com:u@example.com>"),
            Some(a(None, "@relay.example.com:u@example.com"))
        );
        assert_eq!(first_mailbox("Undisclosed senders:;"), None);
    }

    /// §4.2: trimming removes Unicode White_Space from both ends, inside `<...>` too.
    #[test]
    fn white_space_is_trimmed_inside_brackets() {
        assert_eq!(
            first_mailbox("A < a@example.com >"),
            Some(a(Some("A"), "a@example.com"))
        );
        assert_eq!(
            first_mailbox("<\u{3000}a@example.com\u{a0}>"),
            Some(a(None, "a@example.com"))
        );
        assert_eq!(
            first_mailbox("\u{2003}b@example.com\u{85}"),
            Some(a(None, "b@example.com"))
        );
        // Whitespace inside the addr-spec still makes it no mailbox.
        assert_eq!(first_mailbox("< a @example.com >"), None);
        assert_eq!(first_mailbox("a @example.com"), None);
    }

    /// §4.2: inside `<...>` only `>` is recognised, so commas, colons, quotes and
    /// parentheses there are part of the addr-spec.
    #[test]
    fn only_the_closing_bracket_counts_inside_brackets() {
        assert_eq!(
            parse_address_list("<a,b@example.com>, <c(d)@example.com>"),
            vec![a(None, "a,b@example.com"), a(None, "c(d)@example.com")]
        );
        // A second `<` inside the brackets is text, and the first `>` ends them.
        assert_eq!(
            first_mailbox("<<a@example.com>>"),
            Some(a(None, "<a@example.com"))
        );
        // Only the first `<...>` of an entry is used.
        assert_eq!(
            first_mailbox("A <a@example.com> <b@example.com>"),
            Some(a(Some("A"), "a@example.com"))
        );
    }

    /// An unclosed `<` is not bracketed: the whole entry, comments removed, is the
    /// addr-spec, so it is a mailbox only if that text is.
    #[test]
    fn an_unclosed_bracket_reads_the_whole_entry() {
        assert_eq!(
            first_mailbox("<a@example.com"),
            Some(a(None, "<a@example.com"))
        );
        assert_eq!(first_mailbox("Al <a@example.com"), None);
        // The unclosed bracket swallows the rest of the field, commas included.
        assert_eq!(parse_address_list("<a@example.com, b@example.com"), vec![]);
    }

    /// The display name keeps backslashes and internal spacing; only double quotes and
    /// comments are removed, then encoded words are decoded and the name is trimmed.
    #[test]
    fn display_names() {
        assert_eq!(
            first_mailbox("\"a\\\"b\" <q@example.com>"),
            Some(a(Some("a\\b"), "q@example.com"))
        );
        assert_eq!(
            first_mailbox("Jo  (x) Doe <j@example.com>"),
            Some(a(Some("Jo   Doe"), "j@example.com"))
        );
        assert_eq!(
            first_mailbox("\"\" <e@example.com>"),
            Some(a(None, "e@example.com"))
        );
        // Decoded text never supplies a delimiter.
        assert_eq!(
            parse_address_list("=?utf-8?q?a=2C_b?= <ab@example.com>"),
            vec![a(Some("a, b"), "ab@example.com")]
        );
    }

    #[test]
    fn groups_are_flattened() {
        assert_eq!(
            parse_address_list("Team: a@x, B <b@x>;, c@x"),
            vec![a(None, "a@x"), a(Some("B"), "b@x"), a(None, "c@x")]
        );
        assert!(parse_address_list("undisclosed-recipients:;").is_empty());
        // The specification's own example.
        assert_eq!(
            parse_address_list("Team: a@example.com, b@example.com;"),
            vec![a(None, "a@example.com"), a(None, "b@example.com")]
        );
        assert_eq!(
            parse_address_list("Team:;, b@example.com"),
            vec![a(None, "b@example.com")]
        );
        // A second `:` discards the text before it again.
        assert_eq!(
            parse_address_list("Outer: Inner: a@example.com;"),
            vec![a(None, "a@example.com")]
        );
        // A `;` ends an entry outside a group too.
        assert_eq!(
            parse_address_list("a@example.com; b@example.com"),
            vec![a(None, "a@example.com"), a(None, "b@example.com")]
        );
        // Colons and semicolons inside quotes, comments and brackets do not count.
        assert_eq!(
            parse_address_list("\"x:y;\" (p:q;) <a@example.com>"),
            vec![a(Some("x:y;"), "a@example.com")]
        );
        assert!(parse_address_list("").is_empty());
    }

    /// §4.2: a display name that needs a charset fallback reports it, also when it is the
    /// only fallback in the message (review round 3, blocking 7).
    #[test]
    fn display_name_fallback_is_reported() {
        for value in [
            "=?x-unknown?Q?=E9?= <a@example.com>",
            "=?utf-8?Q?=C3?= =?utf-8?Q?=A9?= <a@example.com>",
        ] {
            let (address, fallback) = first_mailbox_checked(value);
            assert_eq!(address.unwrap().email, "a@example.com");
            assert!(fallback, "{value}");
        }
        assert!(!first_mailbox_checked("=?utf-8?Q?caf=C3=A9?= <a@example.com>").1);
        assert!(!first_mailbox_checked("a@example.com").1);
        assert!(parse_address_list_checked("x@example.com, =?koi8-q?Q?=E9?= <a@example.com>").1);
        assert!(!parse_address_list_checked("x@example.com, A <a@example.com>").1);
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
