//! A cheap seeded fuzz: random and mutated input through `normalize`, the date parser,
//! cleaning and the HTML renderer. Nothing may panic, and the invariants AECS-1 states
//! must hold for every object. Set `AECS_FUZZ_ITERATIONS` to run longer.

use aecs_example::content::{self, MIN_FOR_AI_MAX_CHARS};
use aecs_example::dates::parse_date;
use aecs_example::html::html_to_text;
use aecs_example::{normalize_with, NormalizeOptions};
use base64::Engine as _;

/// xorshift64*: deterministic, no dependency.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }
    fn below(&mut self, n: usize) -> usize {
        if n == 0 {
            0
        } else {
            (self.next() % n as u64) as usize
        }
    }
    fn pick<'a, T>(&mut self, items: &'a [T]) -> &'a T {
        &items[self.below(items.len())]
    }
}

fn iterations(default: usize) -> usize {
    std::env::var("AECS_FUZZ_ITERATIONS")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(default)
}

const SEEDS: &[&str] = &[
    "From: Renee <Renee@Example.com>\r\nTo: Sam <sam@example.com>\r\nSubject: Cafe booking \r\nDate: Mon, 29 Jun 2026 09:15:00 +0800\r\nContent-Type: text/plain; charset=ISO-8859-1\r\n\r\nSee you at the caf\u{e9} at ten.\r\n",
    "From: a@x\r\nMessage-ID: <m@x>\r\nReferences: <r1@x> (c) <r2@x>\r\nContent-Type: multipart/alternative; boundary=\"b1\"\r\n\r\n--b1\r\nContent-Type: text/plain; format=flowed\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\nYes =\r\nplease.\r\n\r\nOn Mon, A wrote:\r\n> Can you?\r\n--b1\r\nContent-Type: multipart/related; boundary=b2\r\n\r\n--b2\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>Yes please.</p><blockquote>Can you?</blockquote><img src=\"cid:i1@x\">\r\n--b2\r\nContent-Type: image/png\r\nContent-ID: <i1@x>\r\nContent-Transfer-Encoding: base64\r\n\r\niVBORw0KGgo=\r\n--b2--\r\n--b1--\r\n",
    "Subject: =?utf-8?B?w6k=?= =?iso-8859-1?Q?caf=E9?=\r\nContent-Type: multipart/mixed; boundary=z\r\n\r\n--z\r\nContent-Type: text/plain\r\n\r\nFYI\r\n\r\n---------- Forwarded message ---------\r\nFrom: V <v@x>\r\nSubject: S\r\n\r\nBody\r\n--z\r\nContent-Disposition: attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf\r\nContent-Type: application/pdf\r\n\r\nPDF\r\n--z--\r\n",
    "Content-Type: multipart/signed; boundary=s; protocol=x\r\n\r\n--s\r\nContent-Type: text/html\r\n\r\n<div style=\"display:none\">hidden</div>Hi\u{E0041} there\u{202E}\r\n--s\r\nContent-Type: application/pgp-signature\r\n\r\nsig\r\n--s--\r\n",
];

const TOKENS: &[&[u8]] = &[
    b"\r\n",
    b"\n",
    b"\r\n\r\n",
    b"--",
    b"--b1",
    b"--b1--",
    b"--z",
    b"--s",
    b"=?",
    b"?=",
    b"=?utf-8?B?",
    b"=?x?Q?",
    b"<",
    b">",
    b"\"",
    b"(",
    b")",
    b":",
    b";",
    b",",
    b"=",
    b"=\r\n",
    b"\xff",
    b"\xc3",
    b"\xe2\x80",
    b"\0",
    b"Content-Type: multipart/mixed; boundary=b1\r\n",
    b"Content-Transfer-Encoding: base64\r\n",
    b"Content-Type: text/html\r\n",
    b"Message-ID: <x@y>\r\n",
    b"Date: 31 Dec 9999 23:59:59 -2359\r\n",
    b"> ",
    b"On Mon, A wrote:",
    b"From: x\r\nSent: y\r\n",
    b"-- \r\n",
    b"<blockquote>",
    b"<!--",
    b"&#x",
    b"\xf3\xa0\x80\x81",
    b"\xe2\x80\xae",
];

fn mutate(rng: &mut Rng, input: &[u8]) -> Vec<u8> {
    let mut out = input.to_vec();
    for _ in 0..=rng.below(8) {
        let at = rng.below(out.len() + 1);
        match rng.below(5) {
            0 if !out.is_empty() => {
                let i = rng.below(out.len());
                out[i] = rng.next() as u8;
            }
            1 => {
                let token = rng.pick(TOKENS);
                out.splice(at..at, token.iter().copied());
            }
            2 if !out.is_empty() => {
                let end = (at + rng.below(40)).min(out.len());
                out.drain(at..end);
            }
            3 => {
                let end = (at + rng.below(80)).min(out.len());
                let copy = out[at..end].to_vec();
                let to = rng.below(out.len() + 1);
                out.splice(to..to, copy);
            }
            _ => out.truncate(at),
        }
    }
    out
}

fn check(raw: &[u8], limit: usize) {
    let options = NormalizeOptions {
        for_ai_max_chars: limit,
        ..Default::default()
    };
    let email = normalize_with(raw, &options);
    let json = serde_json::to_value(&email).expect("serialises");
    assert!(!email.message_id.is_empty() && !email.thread_id.is_empty());
    assert_eq!(email.processing.spec_version, "1.2");

    // rawFull carries the octets exactly.
    let restored = match email.content.raw_full_encoding {
        "utf8" => email.content.raw_full.as_bytes().to_vec(),
        _ => base64::engine::general_purpose::STANDARD
            .decode(&email.content.raw_full)
            .unwrap(),
    };
    assert_eq!(restored, raw);

    // Dates are null or the §6 form.
    if let Some(date) = &email.metadata.date {
        assert_eq!(
            parse_date(date).map(|p| p.timestamp),
            email.metadata.timestamp
        );
    } else {
        assert!(email.metadata.timestamp.is_none());
    }

    let text = email.content.text.as_deref();
    let clean = email.content.clean.as_deref();
    assert_eq!(text.is_some(), clean.is_some());
    if let (Some(text), Some(clean)) = (text, clean) {
        // Rule 6: a non-empty body never yields an empty clean (unless it was invisible only).
        if !content::remove_invisible(text).is_empty() {
            assert!(!clean.is_empty(), "empty clean for {text:?}");
        }
        assert_eq!(content::remove_invisible(clean), clean);
        match &email.content.segments {
            Some(segments) => {
                assert!(!email.processing.clean_fallback);
                let joined: Vec<&str> = segments.iter().map(|s| s.text.as_str()).collect();
                assert_eq!(joined.join("\n"), clean);
            }
            None => assert!(email.processing.clean_fallback),
        }
        let for_ai = email.content.for_ai.as_deref().unwrap();
        assert!(for_ai.chars().count() <= limit.max(MIN_FOR_AI_MAX_CHARS));
        assert_eq!(content::remove_invisible(for_ai), for_ai);
        if email.processing.for_ai_truncated {
            assert!(for_ai.split('\n').any(|l| l == content::TRUNCATION_MARKER));
        }
    }
    for (index, attachment) in email.attachments.iter().enumerate() {
        assert_eq!(attachment.id, format!("{}:{index}", email.message_id));
        assert!(!attachment.content_type.is_empty());
    }
    assert!(json["processing"]["warnings"].is_array());
}

#[test]
fn random_bytes_never_panic() {
    let mut rng = Rng(0x5eed_0001);
    for _ in 0..iterations(1500) {
        let len = rng.below(600);
        let raw: Vec<u8> = (0..len).map(|_| rng.next() as u8).collect();
        check(&raw, 64 + rng.below(400));
    }
}

#[test]
fn mutated_messages_keep_their_invariants() {
    let mut rng = Rng(0x5eed_0002);
    for _ in 0..iterations(3000) {
        let seed = rng.pick(SEEDS).as_bytes();
        let raw = mutate(&mut rng, seed);
        check(&raw, 64 + rng.below(400));
    }
}

#[test]
fn date_parser_never_panics_and_round_trips() {
    const PARTS: &[&str] = &[
        "Mon",
        ",",
        " ",
        "  ",
        "\r\n ",
        "(c)",
        "(",
        ")",
        "29",
        "1",
        "0",
        "00",
        "99",
        "103",
        "2026",
        "9999",
        "10000",
        "Jun",
        "Feb",
        "jUN",
        "Xyz",
        "14",
        ":",
        "32",
        "60",
        "61",
        "+0000",
        "-0000",
        "+2359",
        "-9999",
        "+0800",
        "EST",
        "pdt",
        "A",
        "Z",
        "T",
        "-",
        "2026-06-29T10:00:00",
        ".5",
        "+08:00",
        "\u{e9}",
        "\u{ff12}",
    ];
    let mut rng = Rng(0x5eed_0003);
    for _ in 0..iterations(20000) {
        let value: String = (0..rng.below(14)).map(|_| *rng.pick(PARTS)).collect();
        if let Some(parsed) = parse_date(&value) {
            assert_eq!(parsed.iso.len(), 20, "{value:?} -> {}", parsed.iso);
            assert!(parsed.iso.ends_with('Z'));
            assert_eq!(
                parse_date(&parsed.iso).map(|p| p.timestamp),
                Some(parsed.timestamp)
            );
        }
    }
}

#[test]
fn clean_and_html_never_panic() {
    const LINES: &[&str] = &[
        "Hello.",
        "",
        "> quoted",
        ">",
        "On Mon, A wrote:",
        "On Mon, Alice",
        "<a@x> wrote:",
        "-----Original Message-----",
        "From: A <a@x>",
        "Sent: Monday",
        "Subject: x",
        "_____",
        "-- ",
        "Sent from my iPhone",
        "Cheers,",
        "Alice",
        "---------- Forwarded message ---------",
        "Begin forwarded message:",
        "[cid:image001.png@x]",
        "\u{E0041}\u{E0042}",
        "\u{1F3F4}\u{E0067}\u{E007F}",
        "\u{202E}x",
        "<p>",
        "</blockquote>",
        "&amp;",
    ];
    let mut rng = Rng(0x5eed_0004);
    for _ in 0..iterations(5000) {
        let text: Vec<&str> = (0..rng.below(30)).map(|_| *rng.pick(LINES)).collect();
        let text = text.join(if rng.below(2) == 0 { "\n" } else { "\r\n" });
        let cleaned = content::clean(&text);
        if !content::remove_invisible(&text).trim().is_empty() {
            assert!(
                !cleaned.clean.trim().is_empty() || cleaned.fallback,
                "{text:?}"
            );
        }
        let segments = content::segments(&cleaned.clean);
        let joined: Vec<&str> = segments.iter().map(|s| s.text.as_str()).collect();
        assert_eq!(joined.join("\n"), cleaned.clean);
        let limit = 64 + rng.below(200);
        let for_ai = content::derive_for_ai(Some(&cleaned.clean), limit);
        assert!(for_ai.for_ai.unwrap().chars().count() <= limit);
        let _ = html_to_text(&text);
    }
}
