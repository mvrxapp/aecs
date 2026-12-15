//! Timestamps (AECS-1 §6): the §6.1 `Date` grammar, UTC output with second precision,
//! and `null` rather than a guess.

use crate::threading::{remove_comments, unfold};

/// A parsed `Date`: `metadata.date` and `metadata.timestamp`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ParsedDate {
    /// `YYYY-MM-DDTHH:MM:SSZ`.
    pub iso: String,
    /// Unix epoch seconds; negative before 1970.
    pub timestamp: i64,
}

/// Parse a `Date` header value per §6.1. `None` means absent or unparseable.
pub fn parse_date(value: &str) -> Option<ParsedDate> {
    let cleaned = remove_comments(&unfold(value));
    // Runs of spaces and tabs become one space; any other whitespace stays and fails the
    // grammar below.
    let mut text = String::with_capacity(cleaned.len());
    for ch in cleaned.trim_matches([' ', '\t']).chars() {
        let ch = if ch == '\t' { ' ' } else { ch };
        if !(ch == ' ' && text.ends_with(' ')) {
            text.push(ch);
        }
    }
    if text.is_empty() || !text.is_ascii() {
        return None;
    }
    parse_iso(text.as_bytes()).or_else(|| parse_rfc5322(text.as_bytes()))
}

/// `metadata.date` and `metadata.timestamp` for an optional raw value.
pub fn normalize_date(value: Option<&str>) -> (Option<String>, Option<i64>) {
    match value.and_then(parse_date) {
        Some(parsed) => (Some(parsed.iso), Some(parsed.timestamp)),
        None => (None, None),
    }
}

/// Format epoch seconds as `YYYY-MM-DDTHH:MM:SSZ`, or `None` outside years 1 to 9999.
pub fn format_timestamp(timestamp: i64) -> Option<String> {
    let days = timestamp.div_euclid(86_400);
    let secs = timestamp.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    if !(1..=9999).contains(&year) {
        return None;
    }
    Some(format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        secs / 3600,
        (secs / 60) % 60,
        secs % 60
    ))
}

const MONTHS: [&str; 12] = [
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
];

/// Offsets in minutes for the obsolete alphabetic zones; any other letters mean +0000.
fn alphabetic_zone(zone: &str) -> i64 {
    match zone.to_ascii_lowercase().as_str() {
        "est" => -300,
        "edt" => -240,
        "cst" => -360,
        "cdt" => -300,
        "mst" => -420,
        "mdt" => -360,
        "pst" => -480,
        "pdt" => -420,
        _ => 0,
    }
}

struct Cursor<'a> {
    s: &'a [u8],
    pos: usize,
}

impl<'a> Cursor<'a> {
    fn peek(&self) -> Option<u8> {
        self.s.get(self.pos).copied()
    }
    fn eat(&mut self, byte: u8) -> bool {
        if self.peek() == Some(byte) {
            self.pos += 1;
            true
        } else {
            false
        }
    }
    fn spaces(&mut self) -> usize {
        let start = self.pos;
        while self.peek() == Some(b' ') {
            self.pos += 1;
        }
        self.pos - start
    }
    /// Between `min` and `max` ASCII digits, not followed by another digit.
    fn digits(&mut self, min: usize, max: usize) -> Option<(i64, usize)> {
        let start = self.pos;
        while self.pos - start < max && self.peek().is_some_and(|b| b.is_ascii_digit()) {
            self.pos += 1;
        }
        let len = self.pos - start;
        if len < min || self.peek().is_some_and(|b| b.is_ascii_digit()) {
            return None;
        }
        let value = self.s[start..self.pos]
            .iter()
            .fold(0i64, |acc, b| acc * 10 + i64::from(b - b'0'));
        Some((value, len))
    }
    /// One or more ASCII digits, skipped without a value, so that a fraction of any
    /// length cannot overflow.
    fn skip_digits(&mut self) -> Option<usize> {
        let start = self.pos;
        while self.peek().is_some_and(|b| b.is_ascii_digit()) {
            self.pos += 1;
        }
        (self.pos > start).then_some(self.pos - start)
    }
    fn letters(&mut self) -> &'a [u8] {
        let start = self.pos;
        while self.peek().is_some_and(|b| b.is_ascii_alphabetic()) {
            self.pos += 1;
        }
        &self.s[start..self.pos]
    }
    fn at_end(&self) -> bool {
        self.pos == self.s.len()
    }
}

/// RFC 5322 §3.3 `date-time` with the §4.3 obsolete forms, as constrained by §6.1.
fn parse_rfc5322(s: &[u8]) -> Option<ParsedDate> {
    let mut c = Cursor { s, pos: 0 };
    // Optional day-of-week: any letters, then a comma. Its value is ignored.
    if c.peek().is_some_and(|b| b.is_ascii_alphabetic()) {
        c.letters();
        c.spaces();
        if !c.eat(b',') {
            return None;
        }
        c.spaces();
    }
    let (day, _) = c.digits(1, 2)?;
    if c.spaces() == 0 {
        return None;
    }
    let month_name = c.letters();
    if month_name.len() != 3 {
        return None;
    }
    let month_name = std::str::from_utf8(month_name).ok()?.to_ascii_lowercase();
    let month = MONTHS.iter().position(|m| *m == month_name)? as i64 + 1;
    if c.spaces() == 0 {
        return None;
    }
    let (mut year, year_len) = c.digits(2, 4)?;
    match year_len {
        2 => year += if year < 50 { 2000 } else { 1900 },
        3 => year += 1900,
        _ => {}
    }
    if c.spaces() == 0 {
        return None;
    }
    let (hour, _) = c.digits(2, 2)?;
    c.spaces();
    if !c.eat(b':') {
        return None;
    }
    c.spaces();
    let (minute, _) = c.digits(2, 2)?;
    c.spaces();
    let mut second = 0;
    if c.eat(b':') {
        c.spaces();
        second = c.digits(2, 2)?.0;
        c.spaces();
    }
    let offset = match c.peek()? {
        sign @ (b'+' | b'-') => {
            c.pos += 1;
            let (hhmm, _) = c.digits(4, 4)?;
            let minutes = zone_minutes(hhmm / 100, hhmm % 100)?;
            if sign == b'-' {
                -minutes
            } else {
                minutes
            }
        }
        b if b.is_ascii_alphabetic() => {
            let zone = c.letters();
            alphabetic_zone(std::str::from_utf8(zone).ok()?)
        }
        _ => return None,
    };
    if !c.at_end() {
        return None;
    }
    if second == 60 {
        second = 59;
    }
    build(year, month, day, hour, minute, second, offset)
}

/// The §6.1 ISO 8601 form: `YYYY-MM-DDTHH:MM:SS`, an optional fraction, then `Z` or
/// `±HH:MM`. The fraction is dropped and a seconds value of 60 is treated as 59.
fn parse_iso(s: &[u8]) -> Option<ParsedDate> {
    let mut c = Cursor { s, pos: 0 };
    let (year, _) = c.digits(4, 4)?;
    if !c.eat(b'-') {
        return None;
    }
    let (month, _) = c.digits(2, 2)?;
    if !c.eat(b'-') {
        return None;
    }
    let (day, _) = c.digits(2, 2)?;
    if !c.eat(b'T') {
        return None;
    }
    let (hour, _) = c.digits(2, 2)?;
    if !c.eat(b':') {
        return None;
    }
    let (minute, _) = c.digits(2, 2)?;
    if !c.eat(b':') {
        return None;
    }
    let (mut second, _) = c.digits(2, 2)?;
    if c.eat(b'.') {
        // The fraction is discarded toward negative infinity, so its value is not needed.
        c.skip_digits()?;
    }
    let offset = match c.peek()? {
        b'Z' => {
            c.pos += 1;
            0
        }
        sign @ (b'+' | b'-') => {
            c.pos += 1;
            let (hh, _) = c.digits(2, 2)?;
            if !c.eat(b':') {
                return None;
            }
            let (mm, _) = c.digits(2, 2)?;
            let minutes = zone_minutes(hh, mm)?;
            if sign == b'-' {
                -minutes
            } else {
                minutes
            }
        }
        _ => return None,
    };
    if !c.at_end() || !(1..=12).contains(&month) {
        return None;
    }
    if second == 60 {
        second = 59;
    }
    build(year, month, day, hour, minute, second, offset)
}

/// A numeric zone's offset in minutes: hours 00 to 23 and minutes 00 to 59.
fn zone_minutes(hours: i64, minutes: i64) -> Option<i64> {
    if hours > 23 || minutes > 59 {
        return None;
    }
    Some(hours * 60 + minutes)
}

fn build(
    year: i64,
    month: i64,
    day: i64,
    hour: i64,
    minute: i64,
    second: i64,
    offset_minutes: i64,
) -> Option<ParsedDate> {
    if !(1..=9999).contains(&year) || hour > 23 || minute > 59 || second > 59 {
        return None;
    }
    if day < 1 || day > days_in_month(year, month) {
        return None;
    }
    let local = days_from_civil(year, month, day) * 86_400 + hour * 3600 + minute * 60 + second;
    let timestamp = local - offset_minutes * 60;
    let iso = format_timestamp(timestamp)?;
    Some(ParsedDate { iso, timestamp })
}

fn is_leap(year: i64) -> bool {
    (year % 4 == 0 && year % 100 != 0) || year % 400 == 0
}

fn days_in_month(year: i64, month: i64) -> i64 {
    match month {
        2 if is_leap(year) => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        1..=12 => 31,
        _ => 0,
    }
}

/// Days since 1970-01-01 in the proleptic Gregorian calendar (H. Hinnant's algorithm).
fn days_from_civil(year: i64, month: i64, day: i64) -> i64 {
    let y = if month <= 2 { year - 1 } else { year };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let mp = (month + 9) % 12;
    let doy = (153 * mp + 2) / 5 + day - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn d(value: &str) -> Option<(String, i64)> {
        parse_date(value).map(|p| (p.iso, p.timestamp))
    }

    #[test]
    fn standard_and_obsolete_forms() {
        assert_eq!(
            d("Mon, 29 Jun 2026 14:32:00 +0000"),
            Some(("2026-06-29T14:32:00Z".into(), 1_782_743_520))
        );
        assert_eq!(
            d("29 Jun 2026 14:32 +0800"),
            Some(("2026-06-29T06:32:00Z".into(), 1_782_714_720))
        );
        assert_eq!(
            d("Tue, 1 Jul 03 10:00:00 EST"),
            Some(("2003-07-01T15:00:00Z".into(), 1_057_071_600))
        );
        assert_eq!(
            d("Fri, 31 Dec 99 23:59:60 GMT"),
            Some(("1999-12-31T23:59:59Z".into(), 946_684_799))
        );
        assert_eq!(d("1 Jan 103 00:00:00 +0000").unwrap().1, 1_041_379_200);
        assert_eq!(d("1 Jan 1969 00:00:00 +0000").unwrap().1, -31_536_000);
        assert_eq!(d("Mon, 29 Jun 2026 14:32:00 A").unwrap().1, 1_782_743_520);
        assert_eq!(
            d("Mon , 29 Jun 2026 14 : 32 : 00 +0000").unwrap().1,
            1_782_743_520
        );
        assert_eq!(
            d("Mon, 29 Jun 2026\r\n 14:32:00 +0200 (CEST)").unwrap().1,
            1_782_736_320
        );
    }

    #[test]
    fn years_and_extremes() {
        assert_eq!(
            d("1 Jan 0001 00:00:00 +0000").unwrap().0,
            "0001-01-01T00:00:00Z"
        );
        assert_eq!(d("1 Jan 0001 00:00:00 +0100"), None);
        assert_eq!(
            d("31 Dec 9999 23:59:59 +0000").unwrap().0,
            "9999-12-31T23:59:59Z"
        );
        assert_eq!(d("31 Dec 9999 23:59:59 -0100"), None);
        assert_eq!(d("1 Jan 0000 00:00:00 +0000"), None);
        assert_eq!(d("1 Jan 10000 00:00:00 +0000"), None);
        assert_eq!(
            d("29 Feb 2024 00:00:00 +0000").unwrap().0,
            "2024-02-29T00:00:00Z"
        );
        assert_eq!(d("29 Feb 1900 00:00:00 +0000"), None);
        assert_eq!(d("1 Jan 1 00:00:00 +0000"), None);
    }

    #[test]
    fn unparseable_values() {
        for value in [
            "",
            "not a date",
            "Mon, 29 Jun 2026 14:32:00",
            "31 Feb 2026 10:00:00 +0000",
            "Mon, 29 Jun 2026 25:00:00 +0000",
            "Mon, 29 Jun 2026 14:60:00 +0000",
            "Mon, 29 Jun 2026 14:32:61 +0000",
            "Mon 29 Jun 2026 14:32:00 +0000",
            "29 June 2026 14:32:00 +0000",
            "29 Jun 2026 14:32:00 +00000",
            "29 Jun 2026 14:32:00 +0060",
            "29 Jun 2026 14:32:00 +2400",
            "123 Jun 2026 14:32:00 +0000",
            "29 Jun 2026 14:32:00 +0000 extra",
            "２９ Jun 2026 14:32:00 +0000",
            "29 Jun 2026 9:32:00 +0000",
            "29 Jun 2026 14:3:00 +0000",
            "29 Jun 2026 14:32:0 +0000",
            "29\u{a0}Jun 2026 14:32:00 +0000",
            "29 Jun 2026 14:32:00\r+0000",
        ] {
            assert_eq!(d(value), None, "{value:?}");
        }
    }

    #[test]
    fn iso_input() {
        assert_eq!(d("2026-06-29T10:00:00Z").unwrap().1, 1_782_727_200);
        assert_eq!(
            d("2026-06-29T10:00:00.999Z").unwrap().0,
            "2026-06-29T10:00:00Z"
        );
        assert_eq!(
            d("2026-06-29T18:00:00+08:00").unwrap().0,
            "2026-06-29T10:00:00Z"
        );
        assert_eq!(d("2026-06-29T10:00:60Z").unwrap().0, "2026-06-29T10:00:59Z");
        // §6.1: a fraction of any length is discarded. Twenty digits once overflowed i64.
        assert_eq!(
            d("2026-06-29T10:00:00.12345678901234567890Z").unwrap().0,
            "2026-06-29T10:00:00Z"
        );
        let long = format!("2026-06-29T10:00:00.{}+08:00", "9".repeat(10_000));
        assert_eq!(d(&long).unwrap().0, "2026-06-29T02:00:00Z");
        assert_eq!(d("2026-06-29T10:00:00.Z"), None);
        assert_eq!(d("2026-06-29T18:00+08:00"), None);
        assert_eq!(d("2026-06-29T18:00:00+0800"), None);
        assert_eq!(d("2026-06-29T18:00:00+24:00"), None);
        assert_eq!(d("2026-06-29t10:00:00z"), None);
        assert_eq!(d("2026-06-29 10:00:00Z"), None);
        assert_eq!(d("2026-13-29T10:00:00Z"), None);
        assert_eq!(d("2026-06-29T10:00:00"), None);
    }

    #[test]
    fn round_trip_formatting() {
        for ts in [-62_135_596_800_i64, -1, 0, 1, 951_782_400, 253_402_300_799] {
            let iso = format_timestamp(ts).unwrap();
            assert_eq!(parse_date(&iso).unwrap().timestamp, ts, "{iso}");
        }
        assert_eq!(format_timestamp(-62_135_596_801), None);
        assert_eq!(format_timestamp(253_402_300_800), None);
    }
}
