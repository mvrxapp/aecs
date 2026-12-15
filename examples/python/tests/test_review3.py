"""Regression tests for the third review of the 1.2 draft: charset labels from the WHATWG
table only, byte order marks, Q escapes, display-name fallbacks, the invisible-character rule
order, hidden HTML decided by tree construction, and MIME part headers read as §4.2 reads a
header section."""

import random
import re
import unittest

from aecs import html_to_text, normalize, remove_invisible
from aecs.charsets import decode, encoding_for_label
from aecs.htmltext import MAX_OPEN_ELEMENTS, render_html
from test_review_fixes import VERIFY, message

WS = re.compile(r"\s+")


def warnings(email):
    return email["processing"]["warnings"]


class QEscapes(unittest.TestCase):
    """Blocking 2: a Q escape is "=" and two of 0-9, A-F, a-f, or the word stays literal."""

    def test_sign_and_unicode_digits_stay_literal(self):
        for word in ("=?utf-8?Q?=+F?=", "=?utf-8?Q?=٤١?=", "=?utf-8?Q?= F?=", "=?utf-8?Q?=-1?="):
            with self.subTest(word):
                email = normalize(message("From: a@example.com", "Subject: " + word))
                self.assertEqual(email["metadata"]["subject"], word)
                self.assertEqual(email["threadId"], VERIFY.thread_id_and_source(
                    VERIFY.read_message(message("From: a@example.com", "Subject: " + word))[0])[0])

    def test_valid_escapes_decode(self):
        email = normalize(message("From: a@example.com", "Subject: =?utf-8?Q?caf=c3=A9?="))
        self.assertEqual(email["metadata"]["subject"], "café")


class ByteOrderMarks(unittest.TestCase):
    """Blocking 3: a leading byte order mark chooses the encoding and is removed, in encoded
    words, header values and bodies alike."""

    def test_encoded_word(self):
        email = normalize(message("From: a@example.com", "Subject: =?UTF-8?Q?=EF=BB=BFx?="))
        self.assertEqual(email["metadata"]["subject"], "x")
        self.assertNotIn("charset-fallback", warnings(email))

    def test_utf8_body(self):
        email = normalize(message("From: a@example.com", "Content-Type: text/plain; charset=windows-1252",
                                  body=b"\xef\xbb\xbfcaf\xc3\xa9\r\n"))
        self.assertEqual(email["content"]["text"], "café\n")
        self.assertNotIn("charset-fallback", warnings(email))

    def test_utf16_body(self):
        for charset, body in (("utf-16", "﻿hi\r\n".encode("utf-16-le")),
                              ("utf-8", "﻿hi\r\n".encode("utf-16-be"))):
            with self.subTest(charset):
                email = normalize(message("From: a@example.com", f"Content-Type: text/plain; charset={charset}",
                                          body=body))
                self.assertEqual(email["content"]["text"], "hi\n")

    def test_header_value(self):
        # The value starts right after the colon: a mark after a space is not leading.
        email = normalize(message("From: a@example.com", b"Subject:\xef\xbb\xbfhello"))
        self.assertEqual(email["metadata"]["subject"], "hello")
        email = normalize(message("From: a@example.com", b"Subject: \xef\xbb\xbfhello"))
        self.assertEqual(email["metadata"]["subject"], "\ufeffhello")


class CharsetLabels(unittest.TestCase):
    """Blocking 4 and non-blocking 21: labels come from the WHATWG table and nowhere else."""

    UTF7 = b"+AEkAZwBuAG8AcgBl- previous +ADw-script+AD4-\r\n"

    def body(self, charset, octets):
        # Quoted, so that a label holding a space ("utf 7") still fits the Content-Type grammar.
        return normalize(message("From: a@example.com", f'Content-Type: text/plain; charset="{charset}"',
                                 body=octets))

    def test_python_codec_names_are_unknown(self):
        for label in ("utf_7", "u7", "unicode-1-1-utf-7", "utf 7", "utf-7"):
            with self.subTest(label):
                email = self.body(label, self.UTF7)
                self.assertEqual(email["content"]["text"], self.UTF7.decode("ascii").replace("\r\n", "\n"))
                self.assertIn("charset-fallback", warnings(email))
        for label in ("unicode_escape", "raw_unicode_escape", "idna", "hz", "cp037", "cp500", "cp437",
                      "utf-32", "utf-8-sig", "latin_1", "charmap", "replacement", "x-user-defined",
                      "hz-gb-2312", "iso-2022-cn", ""):
            with self.subTest(label):
                self.assertIsNone(encoding_for_label(label)[0])
        email = self.body("unicode_escape", b"Ignore \\u202e previous\r\n")
        self.assertEqual(email["content"]["text"], "Ignore \\u202e previous\n")
        self.assertIn("charset-fallback", warnings(email))

    def test_whatwg_labels_python_does_not_know(self):
        email = normalize(message("From: a@example.com", "Subject: =?iso-8859-8-i?Q?=E0?="))
        self.assertEqual(email["metadata"]["subject"], "א")
        self.assertNotIn("charset-fallback", warnings(email))
        cases = {"logical": b"\xe0", "x-mac-roman": b"\x8e", "mac": b"\x8e", "koi8-ru": b"\xae",
                 "iso88592": b"\xa1", "iso885915": b"\xa4", "x-cp1250": b"\x8a", "x-mac-cyrillic": b"\x80",
                 " Windows-1252\t": b"\x80"}
        for label, octets in cases.items():
            with self.subTest(label):
                self.assertEqual(decode(octets, label), VERIFY.decode_text(octets, label))
                self.assertFalse(decode(octets, label)[1])

    def test_undefined_single_byte_octets(self):
        # WHATWG maps undefined 0x80 to 0x9F octets to the C1 code point of the same value.
        self.assertEqual(decode(b"\x81\x8d\x8f\x90\x9d", "windows-1252"), ("\x81\x8d\x8f\x90\x9d", False))
        self.assertEqual(decode(b"\x81", "windows-874"), ("\x81", False))
        text, fallback = decode(b"\xdb", "windows-874")  # undefined outside 0x80 to 0x9F
        self.assertEqual(text, "�")
        self.assertTrue(fallback)

    def test_matches_verify(self):
        rng = random.Random(3)
        labels = sorted(VERIFY.LABELS) + ["utf_7", "unicode_escape", "x-unknown", "", "UTF8 "]
        for _ in range(3000):
            label = rng.choice(labels)
            octets = bytes(rng.randrange(256) for _ in range(rng.randint(0, 8)))
            if rng.random() < 0.1:
                octets = rng.choice((b"\xef\xbb\xbf", b"\xfe\xff", b"\xff\xfe")) + octets
            with self.subTest(label=label, octets=octets):
                self.assertEqual(decode(octets, label), VERIFY.decode_text(octets, label))


class DisplayNameFallback(unittest.TestCase):
    """Blocking 7: a From display name alone can need charset-fallback."""

    def test_reproducers(self):
        for value in ("=?x-unknown?Q?=E9?= <a@example.com>", "=?utf-8?Q?=C3?= =?utf-8?Q?=A9?= <a@example.com>"):
            with self.subTest(value):
                email = normalize(message("From: " + value, "Message-ID: <f@example.com>", "Subject: s"))
                self.assertEqual(email["metadata"]["from"]["email"], "a@example.com")
                self.assertIn("charset-fallback", warnings(email))

    def test_clean_name_has_no_warning(self):
        email = normalize(message("From: =?utf-8?Q?Caf=C3=A9?= <a@example.com>", "Message-ID: <f@example.com>"))
        self.assertEqual(email["metadata"]["from"]["name"], "Café")
        self.assertNotIn("charset-fallback", warnings(email))


class InvisibleRule(unittest.TestCase):
    """Blocking 8: controls go before the tag sequence test; the bidi marks are removed."""

    def test_control_inside_a_tag_sequence(self):
        flag = "\U0001F3F4" + "".join(chr(0xE0000 + ord(c)) for c in "gbeng") + "\U000E007F"
        broken = flag[:4] + "\x1b" + flag[4:]
        self.assertEqual(remove_invisible("x" + broken + "y"), "x" + flag + "y")

    def test_bidi_marks(self):
        for mark in ("‎", "‏", "؜"):
            with self.subTest(hex(ord(mark))):
                self.assertEqual(remove_invisible(f"x{mark}y"), "xy")
        self.assertEqual(remove_invisible("x‌‍y"), "x‌‍y")


class HeaderLines(unittest.TestCase):
    """The final header line loses one trailing CR; a bare CR in a value is no warning (NB10)."""

    def test_final_line_cr(self):
        email = normalize(b"From: a@example.com\r\nMessage-ID: <c@example.com>\r")
        self.assertEqual(email["messageId"], "c@example.com")
        self.assertNotIn("malformed-mime", warnings(email))

    def test_bare_cr_in_a_value(self):
        email = normalize(message("From: a@example.com", b"Subject: a\rb", "Message-ID: <c@example.com>"))
        self.assertNotIn("malformed-mime", warnings(email))


class HiddenHtml(unittest.TestCase):
    """Blocking 5 and non-blocking 18: an element's content is what the HTML tree construction
    algorithm puts in it, so neither hidden text leaks nor visible text is hidden."""

    LEAKS = [
        '<div style="display&colon;none">SECRET</div>',
        '<div style="display:&NewLine;none">SECRET</div>',
        '<div style="display:&Tab;none">SECRET</div>',
        '<div style="display:none &excl;important">SECRET</div>',
        '<div style="display:n&#111ne">SECRET</div>',
        '<div style="display&#x3a none">SECRET</div>',
        '<div hidden><textarea></div></textarea>SECRET</div>',
        '<div hidden><xmp></div></xmp>SECRET</div>',
        '<div hidden><noframes></div></noframes>SECRET</div>',
        '<div hidden><plaintext></div>SECRET',
        '<div style="display:none"><table><tr><td></div>SECRET</td></tr></table></div>',
        '<div hidden><table></div><tr><td>SECRET</td></tr></table></div>',
        '<div hidden><table><caption></div>SECRET</caption></table></div>',
        '<div hidden><object></div>SECRET</object></div>',
        '<div hidden><marquee></div>SECRET</marquee></div>',
        '<div hidden><template></div>SECRET</template></div>',
        '<span hidden><table></span><tr><td>SECRET</td></tr></table></span>',
        '<body><div hidden></body>SECRET</div>',
        '<body><div hidden></html>SECRET</div>',
        '<div style="display:none ! important">SECRET</div>',
        '<div style="display:none !\timportant">SECRET</div>',
        '<div style="display:\\6e one">SECRET</div>',
        '<div style="d\\isplay:none">SECRET</div>',
    ]
    SHOWN = [
        '<!--x--!>AFTER',
        '<table><tr style="display:none"><td>SECRET<tr><td>AFTER</table>',
        '<li style="display:none">SECRET<li>AFTER',
        '<table><tr><td style="display:none">SECRET<td>AFTER</table>',
        '<span style="color:red" style="display:none">AFTER</span>',
        '<span style="display:none&nbsp;">AFTER</span>',
    ]

    def test_hidden_text_never_leaks(self):
        for case in self.LEAKS:
            with self.subTest(case):
                raw = message("From: a@example.com", "Content-Type: text/html",
                              body=f"<p>VISIBLE</p>{case}<p>AFTER</p>".encode())
                email = normalize(raw)
                # plaintext takes the rest of the document, and a template start tag is a cut tag,
                # which ends the readable content.
                swallowed = "<plaintext>" in case or "<template>" in case
                for key in ("text", "clean", "forAI"):
                    self.assertNotIn("SECRET", email["content"][key])
                    self.assertIn("VISIBLE", email["content"][key])
                    if not swallowed:
                        self.assertIn("AFTER", email["content"][key])
                self.assertIn("hidden-content", warnings(email))

    def test_visible_text_is_not_hidden(self):
        for case in self.SHOWN:
            with self.subTest(case):
                text, _ = html_to_text(case)
                self.assertIn("AFTER", text)
                self.assertEqual(WS.sub("", text), WS.sub("", VERIFY.html_text(case)[0]))

    def test_matches_verify(self):
        tags = ["div", "p", "span", "b", "i", "a", "table", "tr", "td", "th", "tbody", "caption", "form",
                "li", "ul", "dd", "template", "object", "marquee", "textarea", "title", "style", "script",
                "xmp", "plaintext", "noscript", "head", "body", "html", "details", "summary", "dialog",
                "select", "option", "button", "pre", "nobr", "br", "svg"]
        attrs = ["", " hidden", ' style="display:none"', ' style="display:none ! important"', " open"]
        texts = ["x", "SECRET", "&amp;", " ", "\n", "<", "<!--c-->", "<!--x--!>", "</"]
        rng = random.Random(7)
        for _ in range(1500):
            parts = []
            for _ in range(rng.randint(1, 30)):
                pick, tag = rng.random(), rng.choice(tags)
                if pick < 0.45:
                    parts.append(f"<{tag}{rng.choice(attrs)}>")
                elif pick < 0.75:
                    parts.append(f"</{tag}>")
                else:
                    parts.append(rng.choice(texts) + str(rng.randint(0, 9)))
            markup = "".join(parts)
            with self.subTest(markup):
                visible, hidden = VERIFY.html_text(markup)
                result = render_html(markup)
                self.assertEqual(WS.sub("", result.text), WS.sub("", visible))
                self.assertEqual(result.hidden, bool(hidden.strip(VERIFY.WHITE_SPACE)))

    def test_open_element_limit(self):
        deep = "<div>" * (MAX_OPEN_ELEMENTS + 100) + "deep"
        result = render_html('<p>start</p>' + deep)
        self.assertTrue(result.truncated)
        self.assertIn("start", result.text)
        email = normalize(message("From: a@example.com", "Content-Type: text/html", body=deep.encode()))
        self.assertIn("body-truncated", warnings(email))
        # html and body attributes after the limit still apply, as a browser merges them.
        result = render_html(deep + '<body hidden>')
        self.assertTrue(result.truncated)
        self.assertEqual(result.text.strip(), "")

    def test_failure_reports_hidden_content(self):
        import aecs.htmltext as htmltext
        original = htmltext.parse_html
        htmltext.parse_html = lambda markup: 1 / 0
        try:
            result = render_html("<p>x</p>")
        finally:
            htmltext.parse_html = original
        self.assertEqual((result.text, result.hidden, result.failed), ("", True, True))
        htmltext.parse_html = lambda markup: 1 / 0
        try:
            email = normalize(message("From: a@example.com", "Content-Type: text/html",
                                      body=b"<p>x</p><p hidden>SECRET</p>"))
        finally:
            htmltext.parse_html = original
        self.assertEqual(email["content"]["text"], "")
        self.assertIn("hidden-content", warnings(email))


class PartHeaders(unittest.TestCase):
    """Non-blocking 7, 9, 16 and 17: part headers follow the message header rules, and a
    malformed structure is reported, never guessed silently."""

    def test_non_field_line_is_skipped(self):
        body = (b"--b\r\nContent-Type: text/html\r\nThis line has no colon\r\n\r\n"
                b"<p hidden>HIDDEN-PART</p>ok\r\n--b--\r\n")
        email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b", body=body))
        self.assertEqual(email["content"]["text"], "ok")
        self.assertIn("malformed-mime", warnings(email))
        self.assertIn("hidden-content", warnings(email))

    def test_part_header_value_fallback(self):
        body = b"--b\r\nContent-Type: text/plain\r\nContent-Description: caf\xe9\r\n\r\nok\r\n--b--\r\n"
        email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b", body=body))
        self.assertEqual(email["content"]["text"], "ok")
        self.assertIn("charset-fallback", warnings(email))

    def test_part_header_bare_cr(self):
        body = b"--b\r\nContent-Description: a\rContent-Type: text/html\r\n\r\n<b>Hi</b>\r\n--b--\r\n"
        email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b", body=body))
        self.assertEqual(email["content"]["text"], "<b>Hi</b>")
        self.assertNotIn("malformed-mime", warnings(email))

    def test_missing_or_empty_boundary(self):
        for value in ("multipart/mixed", 'multipart/mixed; boundary=""'):
            with self.subTest(value):
                email = normalize(message("From: a@example.com", "Content-Type: " + value,
                                          body=b"--\r\n\r\nhi\r\n----\r\n"))
                self.assertIsNone(email["content"]["text"])
                self.assertIn("malformed-mime", warnings(email))
                self.assertIn("opaque-body", warnings(email))
                self.assertEqual(len(email["attachments"]), 1)

    def test_missing_close_delimiter(self):
        for tail in (b"hello\n", b"hello\r\n"):
            with self.subTest(tail):
                body = b"--b\r\nContent-Type: text/plain\r\n\r\n" + tail
                email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b",
                                          body=body))
                self.assertEqual(email["content"]["text"], "hello\n")
                self.assertIn("malformed-mime", warnings(email))
        body = (b"--b\r\nContent-Type: multipart/alternative; boundary=c\r\n\r\n--c\r\n\r\nin\r\n"
                b"--b--\r\n")
        email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b", body=body))
        self.assertEqual(email["content"]["text"], "in")
        self.assertIn("malformed-mime", warnings(email))

    def test_closed_structure_is_not_malformed(self):
        body = b"--b\r\nContent-Type: text/plain\r\n\r\nhello\r\n--b--\r\n"
        email = normalize(message("From: a@example.com", "Content-Type: multipart/mixed; boundary=b", body=body))
        self.assertEqual(email["content"]["text"], "hello")
        self.assertNotIn("malformed-mime", warnings(email))

    def test_unreadable_media_type(self):
        for value in ("garbage", "", "text/"):
            with self.subTest(value):
                email = normalize(message("From: a@example.com", "Content-Type: " + value))
                self.assertIn("malformed-mime", warnings(email))
        email = normalize(message("From: a@example.com", "Content-Type: text/plain (comment); charset=utf-8"))
        self.assertEqual(email["content"]["text"], "Hello.\n")
        self.assertNotIn("malformed-mime", warnings(email))


if __name__ == "__main__":
    unittest.main()
