"""Regression tests for the fourth review of the 1.2 draft: cut tags, the document mode from the
DOCTYPE, U+0000 in HTML, the form end tag, WHATWG decoders and indexes, the Content-Type
grammar, base64 bodies, charset label whitespace, Date whitespace, the divider above a
separator, attachment size with an empty boundary and the driver's references."""

import json
import os
import random
import time
import unittest

import support
from aecs import clean_text, html_to_text, normalize, parse_date
from aecs import charsets
from aecs.charsets import decode, decode_with, encoding_for_label
from aecs.mediatype import MALFORMED, base64_body, media_type
from test_review_fixes import VERIFY, message

import driver  # examples/python/driver.py, on sys.path through support


def warnings(email):
    return email["processing"]["warnings"]


def html_email(markup):
    return normalize(message("From: a@example.com", "Content-Type: text/html; charset=utf-8",
                             body=markup.encode("utf-8")))


class CutTags(unittest.TestCase):
    """B1: the first frameset, select, svg, math, template or noscript start tag ends the
    readable content; it and everything after it are hidden, with hidden-content."""

    # The review's reproducers: each leaked SECRET, without a warning, before the fix.
    REPRODUCERS = [
        "<head></head><noscript hidden>SECRET</noscript>AFTER",
        "<frameset>SECRET",
        "<div hidden><select></div>SECRET",
        "<svg><style><div hidden></style>SECRET</div>",
        "<svg><title><p hidden></title>SECRET</p>",
        "<div hidden><svg><desc></div>SECRET",
        "<div hidden><math><mi></div>SECRET",
        "<svg><textarea><div hidden></textarea>SECRET</div>",
        "<template></br>SECRET</template>",
        "<template><body>SECRET</template>",
        "</head><noscript hidden>SECRET",
        "<html><head></head><frameset>SECRET</frameset></html>",
        "<div><p><frameset>SECRET",
        "<math><style><div hidden></style>SECRET</div>",
        "<div hidden><svg><foreignObject></div>SECRET",
        "<div hidden><svg><![CDATA[ </svg></div> ]]>SECRET</svg></div>",
        "<template></html>SECRET</template>",
        "<SVG>SECRET",
        "<noscript>SECRET</noscript>",
    ]

    def test_cut_hides_the_rest(self):
        for case in self.REPRODUCERS:
            with self.subTest(case):
                email = html_email(f"<p>VISIBLE</p>{case}")
                for key in ("text", "clean", "forAI"):
                    self.assertNotIn("SECRET", email["content"][key])
                    self.assertIn("VISIBLE", email["content"][key])
                self.assertIn("hidden-content", warnings(email))
                self.assertEqual(email["content"]["html"], f"<p>VISIBLE</p>{case}")

    def test_only_a_start_tag_token_cuts(self):
        for case in ("<!-- <svg> -->", '<a title="<svg>">', "<textarea><svg></textarea>",
                     "<title><svg></title>", "<style><svg></style>", "</svg>", "</template>",
                     "<script><svg></script>", "&lt;svg&gt;", "<svgx>"):
            with self.subTest(case):
                text, hidden = html_to_text(f"<p>BEFORE</p>{case}<p>AFTER</p>")
                self.assertIn("AFTER", text)
                self.assertFalse(hidden)


class DocumentMode(unittest.TestCase):
    """Non-blocking 1: the DOCTYPE sets the document mode; in no-quirks and limited-quirks mode
    a <table> closes an open <p>."""

    BODY = "<p hidden>SECRET<table><tr><td>CELL</td></tr></table>AFTER"

    def rendered(self, doctype):
        return html_to_text(doctype + self.BODY)

    def test_no_quirks_and_limited_quirks_close_the_paragraph(self):
        for doctype in ("<!DOCTYPE html>", "<!doctype HTML >", "<!DOCTYPE html SYSTEM 'about:legacy-compat'>",
                        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
                        '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">',
                        '<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01//EN" "http://www.w3.org/TR/html4/strict.dtd">',
                        "<!-- first -->\n <!DOCTYPE html>"):
            with self.subTest(doctype):
                text, hidden = self.rendered(doctype)
                self.assertIn("CELL", text)
                self.assertIn("AFTER", text)
                self.assertNotIn("SECRET", text)
                self.assertTrue(hidden)

    def test_quirks(self):
        for doctype in ("", '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">',
                        '<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">',
                        "<!DOCTYPE svg>", "<!DOCTYPE>", "<!DOCTYPE html x>", "<!DOCTYPEhtml>",
                        '<!DOCTYPE html PUBLIC "a\x00b">', "x<!DOCTYPE html>", "<b></b><!DOCTYPE html>",
                        '<!DOCTYPE html SYSTEM "http://www.ibm.com/data/dtd/v11/ibmxhtml1-transitional.dtd">'):
            with self.subTest(doctype):
                text, hidden = self.rendered(doctype)
                self.assertNotIn("CELL", text)
                self.assertNotIn("SECRET", text)
                self.assertTrue(hidden)

    def test_long_doctype_is_linear(self):
        for doctype in ("<!DOCTYPE " + "h" * 200_000 + " " * 200_000 + "x>",
                        '<!DOCTYPE html PUBLIC "' + "p" * 200_000 + '"' + " " * 200_000 + "x>",
                        "<!DOCTYPE html" + " \t" * 200_000):
            started = time.monotonic()
            html_to_text(doctype + self.BODY)
            self.assertLess(time.monotonic() - started, 1)

    def test_agrees_with_verify(self):
        for doctype in ("<!DOCTYPE html>", '<!DOCTYPE html PUBLIC "-//W3O//DTD W3 HTML 3.0//EN//">',
                        '<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Frameset//EN" "x">', "<!DOCTYPE html SYSTEM>"):
            with self.subTest(doctype):
                self.assertEqual("".join(html_to_text(doctype + self.BODY)[0].split()),
                                 "".join(VERIFY.html_text(doctype + self.BODY)[0].split()))


class NulInHtml(unittest.TestCase):
    """Non-blocking 4: U+0000 is dropped from data-state text and is U+FFFD elsewhere; U+FFFD
    never counts as hidden content."""

    def test_dropped_from_text(self):
        self.assertEqual(html_to_text("<p>VIS\x00IBLE</p>"), ("VISIBLE", False))

    def test_nul_alone_is_not_hidden_content(self):
        self.assertEqual(html_to_text("<p>A</p><div hidden>\x00</div>"), ("A", False))
        self.assertEqual(html_to_text("<p>A</p><div hidden><textarea>\x00</textarea></div>"), ("A", False))
        email = html_email("<p>VISIBLE</p><p hidden>\x00 \x00</p>")
        self.assertNotIn("hidden-content", warnings(email))

    def test_replacement_elsewhere(self):
        self.assertEqual(html_to_text("<textarea>a\x00b</textarea>")[0], "a\ufffdb")
        self.assertEqual(html_to_text("<plaintext>a\x00b")[0], "a\ufffdb")
        self.assertEqual(html_to_text('<a href="https://example.com/\x00">x</a>')[0],
                         "x <https://example.com/\ufffd>")
        # A NUL in a tag name makes another element, not a hidden one it resembles.
        self.assertEqual(html_to_text("<p>A</p><di\x00v hidden>B</di\x00v>")[0], "A")

    def test_hidden_text_with_nul_still_counts(self):
        self.assertEqual(html_to_text("<p>A</p><div hidden>S\x00</div>"), ("A", True))


class FormEndTag(unittest.TestCase):
    """</form> generates implied end tags, so it closes an open p inside the form."""

    def test_form_end_closes_hidden_paragraph(self):
        text, hidden = html_to_text("<form><p hidden>SECRET</form>AFTER")
        self.assertEqual(text, "AFTER")
        self.assertTrue(hidden)
        markup = "<div><form><li hidden>SECRET</form>AFTER</div>"
        self.assertEqual("".join(html_to_text(markup)[0].split()), "".join(VERIFY.html_text(markup)[0].split()))


class WhatwgDecoders(unittest.TestCase):
    """B4: each encoding is decoded with its WHATWG decoder and index."""

    CASES = [
        ("iso-2022-jp", b"10\x1b$B;~!A\x1b(B12", "10時～12"),
        ("iso-2022-jp", b"\x1b$B-!-\"-j\x1b(B", "①②㈱"),
        ("euc-jp", bytes.fromhex("a1c1ada1a1dd"), "～①－"),
        ("euc-kr", "똠방각하".encode("cp949"), "똠방각하"),
        ("ks_c_5601-1987", bytes.fromhex("94ee"), "뷁"),
        ("euc-kr", bytes.fromhex("a2e6"), "€"),
        ("big5", bytes.fromhex("8740"), "䏰"),
        ("big5", bytes.fromhex("8862"), "Ê\u0304"),
        ("gbk", bytes.fromhex("a3a0a6d9"), "\u3000︐"),
        ("gbk", b"\x80", "€"),
        ("gb18030", bytes.fromhex("8130d33090308130"), "\u0452\U00010000"),
        ("shift_jis", bytes.fromhex("82a081608740"), "あ～①"),
    ]

    def test_valid_input(self):
        for label, octets, want in self.CASES:
            with self.subTest(label=label, octets=octets.hex()):
                name, _ = encoding_for_label(label)
                self.assertEqual(decode_with(octets, name), (want, False))
                email = normalize(message("From: a@example.com",
                                          f"Content-Type: text/plain; charset={label}",
                                          body=b"A" + octets + b"Z\r\n"))
                self.assertEqual(email["content"]["text"], f"A{want}Z\n")
                self.assertNotIn("charset-fallback", warnings(email))

    def test_invalid_input_follows_the_standard(self):
        cases = [
            ("Shift_JIS", b"\x82", "\ufffd"),
            ("Shift_JIS", b"\x82A", "\ufffdA"),
            ("EUC-KR", b"\xff\x81\xff", "\ufffd\ufffd"),
            ("Big5", b"\x81\x41", "\ufffdA"),
            ("gb18030", b"\x81\x30\x41", "\ufffd0A"),
            ("gb18030", b"\x81\x30\x81\x41", "\ufffd0\u4e04"),
            ("EUC-JP", b"\x8f\xa1", "\ufffd"),
            ("ISO-2022-JP", b"\x1b(B\x1b(B", "\ufffd"),
            ("ISO-2022-JP", b"\x1b$Bx", "\ufffd"),
            ("ISO-2022-JP", b"\x1b", "\ufffd"),
            ("ISO-2022-JP", b"\x1b$", "\ufffd$"),
            ("ISO-2022-JP", b"\x0e", "\ufffd"),
            ("UTF-8", b"\xed\xa0\x80A", "\ufffd\ufffd\ufffdA"),
            ("UTF-8", b"\xf0\x9f\x98", "\ufffd"),
            ("UTF-16LE", b"\x00\xd8A\x00", "\ufffdA"),
            ("UTF-16BE", b"\x00A\x00", "A\ufffd"),
        ]
        for name, octets, want in cases:
            with self.subTest(name=name, octets=octets.hex()):
                self.assertEqual(decode_with(octets, name), (want, True))
                self.assertEqual(VERIFY.decode_with(octets, name), (want, True))

    def test_agrees_with_verify_on_random_input(self):
        rng = random.Random(int(os.environ.get("AECS_FUZZ_SEED", "4")))
        names = [name for name in VERIFY.WHATWG_ENCODINGS if name not in VERIFY.UNKNOWN_ENCODINGS]
        special = [0x1B, 0x24, 0x28, 0x42, 0x4A, 0x49, 0x40, 0x0E, 0x21, 0x7E, 0x5C, 0x80, 0x81,
                   0x8E, 0x8F, 0xA1, 0xFE, 0xFF, 0x30, 0x39, 0x41, 0xD8, 0xDC, 0xED, 0xF4]
        for _ in range(6000):
            name = rng.choice(names)
            octets = bytes(rng.choice(special) if rng.random() < 0.5 else rng.randrange(256)
                           for _ in range(rng.randint(0, 10)))
            self.assertEqual(decode_with(octets, name), VERIFY.decode_with(octets, name), (name, octets))

    def test_index_data_matches_verify(self):
        for name, entry in VERIFY.INDEXES.items():
            with self.subTest(name):
                if name == "gb18030-ranges":
                    self.assertEqual([list(pair) for pair in charsets._data()["indexes"][name]["ranges"]],
                                     entry["ranges"])
                    continue
                ours, theirs = charsets.index(name), entry["codePoints"]
                width = max(len(ours), len(theirs))
                self.assertEqual(ours + [None] * (width - len(ours)), theirs + [None] * (width - len(theirs)))

    def test_index_data_is_the_package_own_and_records_its_source(self):
        package = os.path.dirname(os.path.abspath(charsets.__file__))
        self.assertEqual(os.path.dirname(charsets._INDEX_FILE), package)
        with open(charsets._INDEX_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["commit"], "45c90d7e46727d282aaf7794fbae60973831749b")
        self.assertEqual((data["committed"], data["retrieved"]), ("2026-12-10", "2026-12-15"))
        self.assertIn("github.com/whatwg/encoding", data["source"])
        self.assertTrue(os.path.exists(os.path.join(support.PACKAGE_ROOT, data["generator"].split("examples/python/")[1])))

    def test_decoding_is_linear(self):
        for name, octets in (("Big5", "中文字".encode("big5") * 60_000), ("EUC-JP", b"\x8f\xa1" * 150_000),
                             ("ISO-2022-JP", b"\x1b$B;~\x1b(B" * 40_000), ("gb18030", b"\x81\x30\x81" * 100_000),
                             ("UTF-8", b"\xe0\x80" * 150_000), ("UTF-16LE", b"\x00\xd8" * 150_000)):
            with self.subTest(name):
                started = time.monotonic()
                decode_with(octets, name)
                self.assertLess(time.monotonic() - started, 1)


class CharsetLabelWhitespace(unittest.TestCase):
    """Non-blocking 6: a label is trimmed of ASCII whitespace and nothing else."""

    def test_trim(self):
        self.assertEqual(encoding_for_label(" windows-1251\t\r\n\f"), ("windows-1251", False))
        for label in ("\u00a0utf-8", "utf-8\u2003", "\x0butf-8", "\ufeffutf-8", "utf-8\x85"):
            with self.subTest(label=label):
                self.assertEqual(encoding_for_label(label), (None, True))

    def test_body(self):
        cyrillic = "Привет".encode("cp1251")
        email = normalize(message("From: a@example.com", 'Content-Type: text/plain; charset=" windows-1251\t"',
                                  body=cyrillic))
        self.assertEqual(email["content"]["text"], "Привет")
        self.assertNotIn("charset-fallback", warnings(email))
        email = normalize(message("From: a@example.com", 'Content-Type: text/plain; charset="\u00a0windows-1251"',
                                  body=cyrillic))
        self.assertEqual(email["content"]["text"], cyrillic.decode("cp1252"))
        self.assertIn("charset-fallback", warnings(email))


class ContentTypeGrammar(unittest.TestCase):
    """Non-blocking 5: the §4.3.2 Content-Type grammar decides the media type and parameters."""

    def test_grammar(self):
        self.assertEqual(media_type(' text / Plain (c) ; format="flowed;x" ; charset=windows-1251 (x)'),
                         ("text/plain", {"format": "flowed;x", "charset": "windows-1251"}))
        self.assertEqual(media_type("text/plain; charset=a; CHARSET=b"), ("text/plain", {"charset": "a"}))
        self.assertEqual(media_type("text/plain;;charset*=utf-8''x;"), ("text/plain", {"charset*": "utf-8''x"}))
        self.assertEqual(media_type(None), (None, {}))
        for value in ("", "   ", "text", "text/", "/plain", "text/plain charset=x", 'text/plain; charset="x',
                      "text/plain; charset=\u00a0x", "text/plain\x00", "text/plain; =x", "text/plain; a",
                      'text/plain; charset="x" y', "text/plain\r"):
            with self.subTest(value=value):
                self.assertEqual(media_type(value), (MALFORMED, {}))
                self.assertEqual(VERIFY.media_type(value), (VERIFY.MALFORMED, {}))

    def test_malformed_message_type_is_opaque(self):
        for value in ("", "text/plain charset=windows-1251", "text/html\x00", 'text/plain; charset="x'):
            with self.subTest(value=value):
                email = normalize(message("From: a@example.com", "Content-Type: " + value))
                self.assertIsNone(email["content"]["text"])
                self.assertIn("malformed-mime", warnings(email))
                self.assertIn("opaque-body", warnings(email))
                self.assertEqual([item["contentType"] for item in email["attachments"]],
                                 ["application/octet-stream"])

    def test_malformed_multipart_is_not_descended(self):
        raw = message("From: a@example.com", "Content-Type: multipart/mixed boundary=B",
                      body=b"--B\r\nContent-Type: text/plain\r\n\r\nINSIDE\r\n--B--\r\n")
        email = normalize(raw)
        self.assertIsNone(email["content"]["text"])
        self.assertIn("malformed-mime", warnings(email))

    def test_malformed_part_type(self):
        raw = message("From: a@example.com", "Content-Type: multipart/mixed; boundary=B",
                      body=b"--B\r\nContent-Type: text/plain\r\n\r\nFIRST\r\n"
                           b"--B\r\nContent-Type: text/plain charset=x\r\n\r\nSECOND\r\n--B--\r\n")
        email = normalize(raw)
        self.assertEqual(email["content"]["text"], "FIRST")
        self.assertIn("malformed-mime", warnings(email))
        self.assertEqual([item["contentType"] for item in email["attachments"]], ["application/octet-stream"])

    def test_parameters(self):
        cyrillic = "Привет".encode("cp1251")
        cases = [("text/plain; charset=windows-1251; charset=utf-8", "Привет", False),
                 ("text / plain (body); format=\"flowed;x\"; charset=windows-1251 (Cyrillic)", "Привет", False),
                 ("text/plain; charset*=windows-1251''", cyrillic.decode("cp1252"), True)]
        for value, want, fallback in cases:
            with self.subTest(value=value):
                email = normalize(message("From: a@example.com", "Content-Type: " + value, body=cyrillic))
                self.assertEqual(email["content"]["text"], want)
                self.assertEqual("charset-fallback" in warnings(email), fallback)
                self.assertNotIn("malformed-mime", warnings(email))

    def test_boundary_from_the_grammar(self):
        # A comment and a quoted boundary holding ";": the email package splits the same parts.
        raw = message("From: a@example.com", 'Content-Type: multipart/mixed (c); boundary="a;b"; boundary=z',
                      body=b"--a;b\r\nContent-Type: text/plain\r\n\r\nPART\r\n--a;b--\r\n")
        email = normalize(raw)
        self.assertEqual(email["content"]["text"], "PART")
        self.assertNotIn("malformed-mime", warnings(email))

    def test_long_content_type_is_linear(self):
        params = "".join(f'; p{n:x}="a\\"b(c)"' for n in range(10000))
        raw = message("From: a@example.com", f"Content-Type: text/plain{params} (" + "x" * 20_000)
        started = time.monotonic()
        email = normalize(raw)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(email["content"]["text"], "Hello.\n")


class Base64Bodies(unittest.TestCase):
    """Non-blocking 7: base64 skips characters outside the alphabet, stops at the first "=",
    and adds malformed-mime unless the body is complete, padded groups."""

    def body(self, payload):
        return normalize(message("From: a@example.com", "Content-Transfer-Encoding: base64",
                                 "Content-Type: text/plain; charset=utf-8", body=payload))

    def test_cases(self):
        cases = [(b"aGVsbG8=\r\nd29ybGQ=\r\n", "hello", True),
                 (b"aGVsbG8gd29ybGQ=\r\n-- \r\nfooter text\r\n", "hello world", True),
                 (b"aGVs bG8g\r\n\td29y\r\nbGQ=\r\n", "hello world", False),
                 (b"aGVs!bG8=", "hello", True),
                 (b"aGVsbG8", "hello", True),
                 (b"aGVsbG8gd", "hello ", True),
                 (b"", "", False),
                 (b"aGVs\xcf\xf0bG8=\r\n", "hello", True),
                 (b"\x81\xd3\xa0aGVsbG8=", "hello", True)]
        for payload, want, malformed in cases:
            with self.subTest(payload=payload):
                self.assertEqual(base64_body(payload), (want.encode(), malformed))
                self.assertEqual(VERIFY.base64_body(payload), (want.encode(), malformed))
                email = self.body(payload)
                self.assertEqual(email["content"]["text"] or "", want)
                self.assertEqual("malformed-mime" in warnings(email), malformed)

    def test_attachment_size_uses_the_same_decoding(self):
        raw = message("From: a@example.com", "Content-Type: multipart/mixed; boundary=B",
                      body=b"--B\r\nContent-Type: text/plain\r\n\r\nHi\r\n--B\r\nContent-Type: application/pdf\r\n"
                           b"Content-Transfer-Encoding: base64\r\n\r\naGVsbG8=\r\nd29ybGQ=\r\n--B--\r\n")
        email = normalize(raw)
        self.assertEqual([item["size"] for item in email["attachments"]], [5])

    def test_large_body_is_linear(self):
        started = time.monotonic()
        email = self.body(b"aGVsbG8g\r\n!" * 120_000)
        self.assertLess(time.monotonic() - started, 1)
        self.assertIn("malformed-mime", warnings(email))


class DateWhitespace(unittest.TestCase):
    """B3 (checked here too): only space and tab surround a Date value."""

    def test_unparseable(self):
        for value in ("\u00a0Mon, 29 Jun 2026 10:00:00 +0000\u00a0", "\u3000Mon, 29 Jun 2026 10:00:00 +0000",
                      "\x0bMon, 29 Jun 2026 10:00:00 +0000\x0c", "\rMon, 29 Jun 2026 10:00:00 +0000",
                      "\r 2026-06-29T10:00:00Z"):
            with self.subTest(value=value):
                self.assertEqual(parse_date(value), (None, None))
        self.assertEqual(parse_date(" \tMon, 29 Jun 2026 10:00:00 +0000 \t")[0], "2026-06-29T10:00:00Z")

    def test_message(self):
        raw = message("From: a@example.com", "Subject: s", b"Date: \xc2\xa0Mon, 29 Jun 2026 10:00:00 +0000")
        email = normalize(raw)
        self.assertIsNone(email["metadata"]["date"])
        self.assertIn("date-unparseable", warnings(email))
        got = VERIFY.read_message(raw)[0]
        self.assertEqual(email["threadId"], VERIFY.thread_id_and_source(got)[0])


class DividerAboveSeparator(unittest.TestCase):
    """Non-blocking 13: a divider directly above an Original Message separator is history."""

    def test_divider_goes_with_the_history(self):
        result = clean_text("Thanks, that works for me.\n\n________________________________\n"
                            "-----Original Message-----\nFrom: Alice <alice@example.com>\n"
                            "Sent: Monday\nSubject: Room\n\nCan we move?")
        self.assertEqual(result.clean, "Thanks, that works for me.")


class EmptyBoundarySize(unittest.TestCase):
    """Non-blocking 10: a multipart with an empty boundary is an attachment whose size is its
    body as received."""

    def test_size(self):
        body = b"--\r\nContent-Type: text/plain\r\n\r\nx\r\n"
        for value in ('multipart/mixed; boundary=""', "multipart/mixed"):
            with self.subTest(value=value):
                email = normalize(message("From: a@example.com", "Content-Type: " + value, body=body))
                self.assertEqual([item["size"] for item in email["attachments"]], [len(body)])
                self.assertIn("malformed-mime", warnings(email))
                self.assertIn("opaque-body", warnings(email))


class DriverReferences(unittest.TestCase):
    """Non-blocking 11: each references element is a whole header value."""

    def test_multi_id_element(self):
        response = driver.handle({"op": "threadId", "messageId": "<m@example.com>",
                                  "inReplyTo": "<p@example.net>",
                                  "references": ["<a@example.com> <c@example.org>"],
                                  "from": "a@example.com", "subject": "s", "date": None})
        self.assertEqual(response, {"threadId": "a@example.com", "threadIdSource": "references"})

    def test_elements_are_concatenated(self):
        response = driver.handle({"op": "threadId", "messageId": None, "inReplyTo": None,
                                  "references": ["no ids here (<x@example.com>)", "b@example.com c@example.com"],
                                  "from": None, "subject": None, "date": None})
        self.assertEqual(response, {"threadId": "b@example.com", "threadIdSource": "references"})

    def test_from_is_used_as_given(self):
        response = driver.handle({"op": "threadId", "references": [], "from": " A@Example.com ",
                                  "subject": "s", "date": None})
        self.assertEqual(response["threadIdSource"], "fallback")
        self.assertEqual(response["threadId"], VERIFY.fallback_hash(" A@Example.com ", "s", None))


if __name__ == "__main__":
    unittest.main()
