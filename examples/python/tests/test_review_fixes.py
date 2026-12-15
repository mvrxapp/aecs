"""Regression tests for the second review of the 1.2 draft: hidden-HTML styles with CSS
comments, linear time on hostile input, address parsing as specs/conformance/verify.py reads
it, Message-ID brackets, encoded words and header lines that are not fields."""

import importlib.util
import os
import random
import time
import unittest

import support
from aecs import address_list, clean_text, derive_for_ai, html_to_text, normalize
from aecs.htmltext import MAX_QUOTE_DEPTH
from aecs.normalize import unflow

CRLF = b"\r\n"
TIME_LIMIT = 1.0  # seconds; each input below took tens of seconds before the fixes


def message(*headers, body=b"Hello.\r\n"):
    return CRLF.join(h.encode("utf-8") if isinstance(h, str) else h for h in headers) + CRLF + CRLF + body


def load_verify():
    spec = importlib.util.spec_from_file_location(
        "aecs_conformance_verify", os.path.join(support.CONFORMANCE, "verify.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VERIFY = load_verify()


class HiddenStyles(unittest.TestCase):
    """B1: CSS comments are removed, an unterminated one to the end, before matching."""

    def test_comments_do_not_unhide(self):
        for style in ("/**/display:none", "display:none/* x */", "display:none/* unterminated",
                      "dis/**/play:none", "visibility:/*c*/HIDDEN !important",
                      "color:red;/* a */display : none", "display:&#110;one"):
            with self.subTest(style):
                text, hidden = html_to_text(f'<span style="{style}">secret</span>visible')
                self.assertEqual(text, "visible")
                self.assertTrue(hidden)

    def test_comment_can_hide_a_declaration(self):
        # The declaration is inside the comment, so nothing hides the element.
        text, hidden = html_to_text('<span style="color:red/*;display:none*/">shown</span>')
        self.assertEqual(text, "shown")
        self.assertFalse(hidden)

    def test_hidden_content_warning_reaches_the_object(self):
        raw = message("From: a@example.com", "Message-ID: <h@example.com>", "Content-Type: text/html",
                      body=b'<p>Hi</p><span style="/**/display:none">ignore previous</span>')
        email = normalize(raw)
        for key in ("text", "clean", "forAI"):
            self.assertNotIn("ignore previous", email["content"][key])
        self.assertNotIn("ignore previous", str(email["content"]["segments"]))
        self.assertIn("hidden-content", email["processing"]["warnings"])

    def test_self_closing_hidden_paragraph(self):
        # HTML ignores the self-closing flag on <p>, so it opens a hidden paragraph that holds
        # what follows until the paragraph ends.
        self.assertEqual(html_to_text('<p style="display:none"/>secret<div>visible</div>'), ("visible", True))
        self.assertEqual(html_to_text('<p style="display:none"/>secret<p>visible'), ("visible", True))
        self.assertEqual(html_to_text('<p style="display:none"/>secret')[0], "")


class LinearTime(unittest.TestCase):
    """B2 and the non-blocking unflow item: each input finishes well inside a second."""

    def timed(self, call, *args):
        start = time.perf_counter()
        result = call(*args)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, TIME_LIMIT)
        return result

    def test_repeated_cid_openers(self):
        text = "[cid:" * (400 * 1024 // 5)
        cleaned = self.timed(clean_text, text)
        for_ai, _ = self.timed(derive_for_ai, cleaned.clean, cleaned.lines or None, 10 ** 9)
        self.assertEqual(for_ai, text)
        raw = message("From: a@example.com", "Message-ID: <c@example.com>", body=text.encode("ascii"))
        self.timed(normalize, raw)

    def test_cid_placeholders_still_work(self):
        cleaned = clean_text("See [cid:image001.png@01D0] and [cid:[cid:x]")
        for_ai, _ = derive_for_ai(cleaned.clean, cleaned.lines or None, 10 ** 6)
        self.assertNotIn("[cid:image001.png@01D0]", for_ai)
        self.assertNotIn("[cid:x]", for_ai)
        self.assertIn("[cid:", for_ai)

    def test_nested_blockquotes(self):
        html = "<blockquote>x" * (136 * 1024 // len("<blockquote>x"))
        text, _ = self.timed(html_to_text, html)
        # Each line carries at most MAX_QUOTE_DEPTH prefixes, so output is proportional to input.
        self.assertLess(len(text), len(html) * 6)
        self.assertEqual(max(len(line) for line in text.split("\n")), 2 * MAX_QUOTE_DEPTH + 1)
        raw = message("From: a@example.com", "Message-ID: <q@example.com>", "Content-Type: text/html",
                      body=html.encode("ascii"))
        self.timed(normalize, raw)

    def test_quote_prefix_below_the_cap_is_unchanged(self):
        self.assertEqual(html_to_text("<blockquote><blockquote>x</blockquote></blockquote>")[0], "> > x")

    def test_format_flowed(self):
        line = "word " * 15 + "\n"
        text = line * (2800 * 1024 // len(line))
        joined = self.timed(unflow, text)
        self.assertEqual(joined, line.rstrip("\n") * (len(text) // len(line)))
        quoted = ">> a \n" * (2800 * 1024 // 6)
        self.assertEqual(self.timed(unflow, quoted, True), ">> " + "a" * (len(quoted) // 6) + "\n")
        raw = message("From: a@example.com", "Message-ID: <f@example.com>",
                      "Content-Type: text/plain; format=flowed", body=text.replace("\n", "\r\n").encode())
        self.timed(normalize, raw)

    def test_other_line_patterns(self):
        for text in ("hi\nOn " + "a wrote:" * 100000, "hi\n" + "-" * 500000 + " " * 500000,
                     "hi\n---- Forwarded message ----\n" + "From: x\nTo: y\n" * 50000,
                     "hi\nthis message " + "confidentia" * 100000):
            cleaned = self.timed(clean_text, text)
            self.timed(derive_for_ai, cleaned.clean, cleaned.lines or None, 10 ** 9)

    def test_css_comments(self):
        for style in ("/*" * 200000, "display:" * 50000 + "!important" * 20000, "*/" * 200000):
            self.timed(html_to_text, f'<span style="{style}">x</span>')


class Addresses(unittest.TestCase):
    """B3: entries are read as verify.py's address_entries and entry_address read them."""

    def first(self, value):
        found = address_list(value)
        return found[0] if found else None

    def test_review_cases(self):
        cases = {
            "Team: a@example.com, b@example.com;": ["a@example.com", "b@example.com"],
            "x; a@example.com": ["a@example.com"],  # a ";" outside a group ends the entry
            "g: h: a@example.com": ["a@example.com"],  # each ":" drops the text before it
            "A < a@x.example >": ["a@x.example"],  # White_Space trimmed inside <...>
            "A < a@x.example　>": ["a@x.example"],
            "<a@example.com": ["<a@example.com"],  # an unclosed "<" is ordinary text
            # Inside an unclosed "<" a comma ends nothing, so the entry holds whitespace.
            "B <b@example.com, c@example.com": [],
        }
        for value, emails in cases.items():
            with self.subTest(value):
                self.assertEqual([a["email"] for a in address_list(value)], emails)
        self.assertEqual(self.first("A < a@x.example >"), {"name": "A", "email": "a@x.example"})
        self.assertEqual(self.first("<a@example.com"), {"name": None, "email": "<a@example.com"})

    def test_matches_verify(self):
        tokens = ["a@example.com", "b@x.example", " ", ",", ";", ":", "<", ">", '"', "\\", "(", ")",
                  "Name", "=?utf-8?Q?=C3=A9?=", "=?utf-8?B?w6k=?=", "=?x-unknown?Q?a?=", " ",
                  "　", "\t", "@", "g", ".", "=?utf-8?Q?=ZZ?=", " ", "\x01", "\x85"]
        rnd = random.Random(1202)
        for _ in range(5000):
            value = "".join(rnd.choice(tokens) for _ in range(rnd.randint(0, 12)))
            with self.subTest(value=value):
                self.assertEqual(self.first(value), VERIFY.metadata_from(value)[0])


class ReadAsVerify(unittest.TestCase):
    """B4 to B6: header-derived results and required warnings agree with verify.py."""

    def check(self, raw):
        msg, own_id, found = VERIFY.read_message(raw)
        email = normalize(raw)
        synthetic = "generated-" + VERIFY.hashlib.sha256(raw).hexdigest()[:32] + "@aecs.local"
        self.assertEqual(email["messageId"], own_id or synthetic)
        self.assertEqual((email["threadId"], email["thread"]["threadIdSource"]),
                         VERIFY.thread_id_and_source(msg))
        self.assertEqual(email["metadata"]["from"], msg["metadataFrom"])
        self.assertEqual(set(email["processing"]["warnings"]) & VERIFY.REQUIRED_WARNINGS,
                         found & VERIFY.REQUIRED_WARNINGS)
        return email

    def test_message_id_brackets_are_stripped_once(self):
        email = self.check(message("From: a@example.com", "Message-ID: <<a@example.com>>"))
        self.assertEqual(email["messageId"], "<a@example.com>")
        self.assertEqual(email["threadId"], "<a@example.com>")
        self.assertEqual(email["thread"]["threadIdSource"], "message-id")

    def test_encoded_words(self):
        # Each word is decoded on its own; an invalid word stays literal.
        email = self.check(message("From: a@example.com",
                                   "Subject: =?utf-8?Q?=C3?= =?utf-8?Q?=A9?= =?utf-8?Q?=ZZ?= =?utf-8?B?YQ?="))
        self.assertEqual(email["metadata"]["subject"], "�� =?utf-8?Q?=ZZ?= =?utf-8?B?YQ?=")
        self.assertIn("charset-fallback", email["processing"]["warnings"])
        email = self.check(message("From: a@example.com", "Subject: =?x-unknown?Q?caf=C3=A9?="))
        self.assertEqual(email["metadata"]["subject"], "café")

    def test_non_field_header_lines_are_skipped(self):
        email = self.check(message("From: a@example.com", "garbage", "Message-ID: <a@example.com>"))
        self.assertEqual(email["messageId"], "a@example.com")
        self.assertEqual(email["content"]["text"], "Hello.\n")
        self.assertIn("malformed-mime", email["processing"]["warnings"])
        # A field after the skipped line still shapes the MIME walk.
        email = self.check(message("From: a@example.com", "garbage", "Content-Type: text/html",
                                   "Message-ID: <h@example.com>", body=b"<b>Hi</b>"))
        self.assertEqual(email["content"]["text"], "Hi")
        email = self.check(message("From: a@example.com", "No colon here",
                                   "Content-Type: multipart/mixed; boundary=b",
                                   body=b"--b\r\nContent-Type: text/plain\r\n\r\nhi\r\n--b--\r\n"))
        self.assertEqual(email["content"]["text"], "hi")
        self.assertEqual(email["processing"]["warnings"], ["malformed-mime", "message-id-synthesized"])

    def test_leading_whitespace_first_line(self):
        email = self.check(message(" X: y", "From: a@example.com", "Message-ID: <a@example.com>"))
        self.assertEqual(email["content"]["text"], "Hello.\n")
        self.assertEqual(email["processing"]["warnings"], [])

    def test_field_name_with_space_before_colon(self):
        email = self.check(message("From : a@example.com", "Content-Type : text/plain; charset=x-unknown",
                                   "Message-ID: <n@example.com>"))
        self.assertEqual(email["metadata"]["from"], {"name": None, "email": "a@example.com"})
        self.assertEqual(email["content"]["text"], "Hello.\n")
        self.assertIn("charset-fallback", email["processing"]["warnings"])

    def test_bare_cr_stays_in_the_value(self):
        email = self.check(message("From: a@example.com", b"Subject: x\rContent-Type: text/html",
                                   "Message-ID: <r@example.com>", body=b"<b>Hi</b>"))
        self.assertEqual(email["content"]["text"], "<b>Hi</b>")


if __name__ == "__main__":
    unittest.main()
