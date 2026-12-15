//! A cheap seeded fuzz: random, mutated and adversarially built input through
//! `normalize`, the date parser, cleaning and the HTML renderer. Nothing may panic, the
//! same input must always give the same output, and the invariants AECS-1 states must
//! hold for every object. Set `AECS_FUZZ_ITERATIONS` to run longer.

use aecs_example::content::{self, MIN_FOR_AI_MAX_CHARS};
use aecs_example::dates::parse_date;
use aecs_example::html::html_to_text;
use aecs_example::mime::{MAX_HEADER_BYTES, MAX_HEADER_FIELDS};
use aecs_example::threading::{synthetic_message_id, valid_message_id, ThreadIdSource};
use aecs_example::{normalize_with, NormalizeError, NormalizeOptions, NormalizedEmail};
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

fn options(limit: usize) -> NormalizeOptions {
    NormalizeOptions {
        for_ai_max_chars: limit,
        processed_at: Some("2026-06-29T00:00:00Z".to_string()),
        ..Default::default()
    }
}

/// `normalize` must fail, and only because the message header section is over the
/// header-size bound (§4.3.2): never derive identifiers from a truncated section.
fn check_rejected(raw: &[u8]) {
    assert_eq!(
        normalize_with(raw, &options(2000)).map(|e| e.message_id),
        Err(NormalizeError::HeaderSectionTooLarge)
    );
}

/// Normalise `raw` and check the invariants. `None` when it was rejected for an
/// over-large header section, which only a section near the bound can cause.
fn try_check(raw: &[u8], limit: usize) -> Option<NormalizedEmail> {
    let options = options(limit);
    let email = match normalize_with(raw, &options) {
        Ok(email) => email,
        Err(error) => {
            assert_eq!(error, NormalizeError::HeaderSectionTooLarge);
            let (section, _) = aecs_example::mime::split_header_body(raw);
            assert!(section.len() > MAX_HEADER_BYTES || section.len() > 2 * MAX_HEADER_FIELDS);
            assert_eq!(normalize_with(raw, &options).err(), Some(error));
            return None;
        }
    };
    let json = serde_json::to_value(&email).expect("serialises");
    assert!(!email.message_id.is_empty() && !email.thread_id.is_empty());
    assert_eq!(email.processing.spec_version, "1.2");

    // Deterministic: a second run over the same octets gives the same object.
    let again = serde_json::to_value(normalize_with(raw, &options).expect("normalises"))
        .expect("serialises");
    assert_eq!(json, again, "output differs between runs");

    // Identity (§4.1.1, §5.1, §5.3): a valid ID, or the synthetic one with its warning.
    let synthesized = email
        .processing
        .warnings
        .iter()
        .any(|w| w == "message-id-synthesized");
    if synthesized {
        assert_eq!(email.message_id, synthetic_message_id(raw));
    } else {
        assert_eq!(
            valid_message_id(Some(&email.message_id)),
            Some(email.message_id.as_str())
        );
    }
    match email.thread.thread_id_source {
        ThreadIdSource::Fallback => {
            assert_eq!(email.thread_id.len(), 64);
            assert!(email.thread_id.bytes().all(|b| b.is_ascii_hexdigit()));
        }
        source => {
            assert_eq!(
                valid_message_id(Some(&email.thread_id)),
                Some(email.thread_id.as_str())
            );
            if source == ThreadIdSource::MessageId {
                assert_eq!(email.thread_id, email.message_id);
            }
        }
    }

    // rawFull carries the octets exactly, as a string only for valid UTF-8 without NUL.
    let restored = match email.content.raw_full_encoding {
        "utf8" => {
            assert!(!raw.contains(&0));
            email.content.raw_full.as_bytes().to_vec()
        }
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
    Some(email)
}

/// Normalise `raw`, which is within the header-size bound, and check the invariants.
fn check(raw: &[u8], limit: usize) -> NormalizedEmail {
    try_check(raw, limit).expect("the header section is within the bound")
}

/// Charset labels a part or encoded word may carry: known, unknown, empty and hostile.
const CHARSETS: &[&str] = &[
    "utf-8",
    "UTF-8",
    "iso-8859-1",
    "windows-1252",
    "us-ascii",
    "utf-7",
    "utf-16",
    "x-unknown",
    "",
    "\"\"",
    "utf-8\0",
    "\u{e9}",
    "iso-2022-jp",
    "gb18030",
    "shift_jis",
];

const ENCODINGS: &[&str] = &[
    "7bit",
    "8bit",
    "binary",
    "base64",
    "quoted-printable",
    "x-uuencode",
    "",
    "BASE64",
];

/// Header lines that try to smuggle structure through decoding (§4.2): encoded CR and LF
/// followed by header names, NULs and control characters in IDs, comments, unclosed
/// brackets, and dates just outside the grammar.
const HOSTILE_HEADERS: &[&[u8]] = &[
    b"Subject: =?UTF-8?Q?Invoice=0D=0ABcc:_victim=40example.org?=",
    b"Subject: =?utf-8?B?DQpCY2M6IHZpY3RpbUBleGFtcGxlLm9yZw0K?=",
    b"From: =?utf-8?Q?Sam=0D=0ABcc:_x=40example.org?= <sam@example.com>",
    b"To: =?utf-8?Q?a=2C_b=40example.org?= <alex@example.org>",
    b"Message-ID: =?utf-8?Q?=3Cinjected=40example.org=3E?=",
    b"Message-ID: <a\0b@example.com>",
    b"Message-ID: <a\x01b@example.com>",
    b"Message-ID: <foo bar@example.com>",
    b"In-Reply-To: <p1@example.com> (comment)",
    b"In-Reply-To: <p1@example.com",
    b"References: <r1@example.com> (unclosed <r2@example.com>",
    b"References: <a b@example.com>, c@example.com",
    b"References: \0<r@example.com>",
    b"Date: Mon, 29 Jun 2026 9:15:00 +0800",
    b"Date: 2026-06-29T10:00:60Z",
    b"Date: 2026-06-29T10:00:00+0800",
    b"Date: 1 Jan 0001 00:00:00 +0100",
    b"Subject: =?x-unknown?Q?caf=E9?=",
    b"Subject: =?utf-8?B?////?=",
    b"Subject: \xff\xfe caf\xe9",
    b"Subject: before\0after",
    b"Content-Type: text/plain; charset=\"",
    b"Content-Type: multipart/mixed",
    b"Content-Type: multipart/mixed; boundary=",
    b"Content-Type: ; ; ;",
    b"Content-Disposition: attachment; filename*=x-unknown''%ff%fe",
    b"Content-Disposition: attachment; filename*0*=utf-8''a; filename*2=c",
];

const COMMON_HEADERS: &[&[u8]] = &[
    b"From: Sam <sam@example.com>",
    b"To: Alex <alex@example.org>",
    b"Cc: Team: a@example.com, b@example.com;",
    b"Subject: Plan",
    b"Date: Mon, 29 Jun 2026 09:15:00 +0800",
    b"Message-ID: <m1@example.com>",
    b"In-Reply-To: <p1@example.com>",
    b"References: <r1@example.com> <p1@example.com>",
    b"MIME-Version: 1.0",
    b"Reply-To: reply@example.com",
    b"List-Id: News <news.example.com>",
    b"Auto-Submitted: auto-replied; x",
];

/// A header block: common headers, some dropped (missing), some repeated (duplicates),
/// some hostile, in a random order.
fn header_block(rng: &mut Rng, eol: &[u8]) -> Vec<u8> {
    let mut lines: Vec<&[u8]> = Vec::new();
    for header in COMMON_HEADERS {
        match rng.below(6) {
            0 => {}
            1 => lines.extend([*header, *header]),
            _ => lines.push(header),
        }
    }
    for _ in 0..rng.below(4) {
        lines.push(*rng.pick::<&[u8]>(HOSTILE_HEADERS));
    }
    for i in (1..lines.len()).rev() {
        let j = rng.below(i + 1);
        lines.swap(i, j);
    }
    let mut out = Vec::new();
    for line in lines {
        out.extend_from_slice(line);
        out.extend_from_slice(eol);
    }
    out
}

/// A leaf part: plain, HTML or binary, any charset and transfer encoding, with NULs or
/// invalid octets, and when `huge`, about 1.5 MB of body.
fn leaf(rng: &mut Rng, eol: &[u8], huge: bool) -> Vec<u8> {
    let charset = *rng.pick(CHARSETS);
    let encoding = *rng.pick(ENCODINGS);
    let mime = *rng.pick(&[
        "text/plain",
        "text/html",
        "application/pdf",
        "image/png",
        "",
    ]);
    let mut out = Vec::new();
    out.extend_from_slice(format!("Content-Type: {mime}; charset={charset}").as_bytes());
    out.extend_from_slice(eol);
    out.extend_from_slice(format!("Content-Transfer-Encoding: {encoding}").as_bytes());
    out.extend_from_slice(eol);
    if rng.below(3) == 0 {
        out.extend_from_slice(b"Content-Disposition: attachment; filename=\"r\xe9sum\xe9.pdf\"");
        out.extend_from_slice(eol);
    }
    out.extend_from_slice(eol);
    if huge {
        // One very long line, then many short quoted ones.
        let size = 700_000 + rng.below(100_000);
        out.extend(std::iter::repeat_n(b'a', size));
        out.extend_from_slice(eol);
        for _ in 0..size / 40 {
            out.extend_from_slice(b"> quoted line with some words in it");
            out.extend_from_slice(eol);
        }
    }
    let body: &[u8] = rng.pick::<&[u8]>(&[
        &b"Yes, Thursday works.\r\n\r\nOn Mon, Alex wrote:\r\n> Can you?"[..],
        b"<html><body><p>Hi<div><div><div><blockquote>q</blockquote></body>",
        b"SGVsbG8gd29ybGQ=\r\n!!!not base64===",
        b"caf=E9 =\r\nsoft =ZZ bad =",
        b"Before\0after\0\0",
        b"\xff\xfe\xc3\x28\xe2\x82",
        b"-- \r\nSam",
        b"",
    ]);
    out.extend_from_slice(body);
    out.extend_from_slice(eol);
    out
}

/// A multipart tree. Boundaries may be unterminated, missing their closing dashes, or
/// reused by a child.
fn multipart(rng: &mut Rng, eol: &[u8], depth: usize, huge: bool) -> Vec<u8> {
    if depth == 0 {
        return leaf(rng, eol, huge);
    }
    let boundary = match rng.below(8) {
        0 => "same".to_string(),
        1 => "b".to_string(),
        _ => format!("b{depth}x{}", rng.below(1000)),
    };
    let kind = *rng.pick(&["mixed", "alternative", "related", "signed", "digest"]);
    let mut out = Vec::new();
    out.extend_from_slice(
        format!("Content-Type: multipart/{kind}; boundary=\"{boundary}\"").as_bytes(),
    );
    out.extend_from_slice(eol);
    out.extend_from_slice(eol);
    for child in 0..1 + rng.below(3) {
        out.extend_from_slice(format!("--{boundary}").as_bytes());
        out.extend_from_slice(eol);
        // Deep chains go down the first child; its siblings stay leaves.
        let next = if child == 0 { depth - 1 } else { 0 };
        out.extend(multipart(rng, eol, next, huge && child == 0));
    }
    match rng.below(4) {
        0 => {}
        1 => out.extend_from_slice(format!("--{boundary}").as_bytes()),
        _ => {
            out.extend_from_slice(format!("--{boundary}--").as_bytes());
            out.extend_from_slice(eol);
        }
    }
    out
}

/// A whole message: a header block whose last field opens the multipart tree.
fn adversarial(rng: &mut Rng, depth: usize, huge: bool) -> Vec<u8> {
    let eol: &[u8] = if rng.below(4) == 0 { b"\n" } else { b"\r\n" };
    let mut raw = header_block(rng, eol);
    raw.extend(multipart(rng, eol, depth, huge));
    raw
}

#[test]
fn adversarial_messages_keep_their_invariants() {
    let mut rng = Rng(0x5eed_0005);
    for _ in 0..iterations(600) {
        let depth = rng.below(6);
        let raw = adversarial(&mut rng, depth, false);
        let email = check(&raw, 64 + rng.below(400));
        // Decoded text never supplies a header (§4.2): no Bcc field was written.
        assert!(email.metadata.bcc.is_empty());
    }
}

#[test]
fn deep_nesting_and_huge_input_never_panic() {
    let mut rng = Rng(0x5eed_0006);
    // Far deeper than any real message, and past any nesting limit.
    for depth in [40, 200, 1000] {
        check(&adversarial(&mut rng, depth, false), 2000);
    }
    for _ in 0..3 {
        let raw = adversarial(&mut rng, 2, true);
        assert!(raw.len() > 1_000_000);
        check(&raw, 2000);
    }
    // One enormous header: over the header-size bound, so normalize fails (§4.3.2).
    let mut raw = b"Subject: ".to_vec();
    raw.extend(std::iter::repeat_n(b'x', 500_000));
    raw.extend_from_slice(b"\r\n\r\nbody\r\n");
    check_rejected(&raw);
    // Thousands of headers, most of them duplicates: over the field bound.
    let mut raw = Vec::new();
    for i in 0..5000 {
        raw.extend_from_slice(format!("X-H{i}: v\r\nTo: a{i}@example.com\r\n").as_bytes());
    }
    raw.extend_from_slice(b"\r\nbody");
    check_rejected(&raw);
    // A long folded References with nested, unclosed comments: over the octet bound.
    let mut raw = b"References: <r0@example.com>".to_vec();
    for i in 0..20000 {
        raw.extend_from_slice(format!("\r\n (c{i} <r{i}@example.com>").as_bytes());
    }
    raw.extend_from_slice(b"\r\n\r\nbody");
    check_rejected(&raw);
    // The same shapes just inside the bounds are read.
    let mut raw = Vec::new();
    for i in 0..(MAX_HEADER_FIELDS / 2) {
        raw.extend_from_slice(format!("X-H{i}: v\r\nTo: a{i}@example.com\r\n").as_bytes());
    }
    raw.extend_from_slice(b"\r\nbody");
    let email = check(&raw, 2000);
    assert!(email
        .processing
        .warnings
        .contains(&"duplicate-header".to_string()));
    let mut raw = b"References: <r0@example.com>".to_vec();
    for i in 0..5000 {
        raw.extend_from_slice(format!("\r\n (c{i} <r{i}@example.com>").as_bytes());
    }
    raw.extend_from_slice(b"\r\n\r\nbody");
    check(&raw, 2000);
}

#[test]
fn random_bytes_never_panic() {
    let mut rng = Rng(0x5eed_0001);
    for _ in 0..iterations(1500) {
        let len = rng.below(600);
        let raw: Vec<u8> = (0..len).map(|_| rng.next() as u8).collect();
        try_check(&raw, 64 + rng.below(400));
    }
}

#[test]
fn mutated_messages_keep_their_invariants() {
    let mut rng = Rng(0x5eed_0002);
    for _ in 0..iterations(3000) {
        let seed = rng.pick(SEEDS).as_bytes();
        let raw = mutate(&mut rng, seed);
        try_check(&raw, 64 + rng.below(400));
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
