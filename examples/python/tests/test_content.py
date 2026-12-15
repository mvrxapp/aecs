import unittest

import support  # noqa: F401
from aecs import clean_text, derive_for_ai, html_to_text, remove_invisible


class ContentFixtures(unittest.TestCase):
    def test_content_fixtures(self):
        for name, fixture in support.fixtures("content"):
            with self.subTest(name):
                result = clean_text(fixture["input"]["text"])
                want = fixture["expected"]
                if want.get("nonEmpty"):
                    self.assertTrue(result.clean and result.clean.strip())
                for needle in want.get("mustContain", []):
                    self.assertIn(needle, result.clean)
                for needle in want.get("mustNotContain", []):
                    self.assertNotIn(needle, result.clean)


class Clean(unittest.TestCase):
    def test_fallback_never_empties_a_body(self):
        result = clean_text("> only quoted\n> lines")
        self.assertTrue(result.fallback)
        self.assertEqual(result.clean, "> only quoted\n> lines")
        self.assertIsNone(result.segments)

    def test_invisible_only_text(self):
        # Rule 6 says clean equals text; §4.3.4 says clean drops Tag characters. This example
        # lets the security rule win, so text made only of Tag characters gives an empty clean.
        result = clean_text("\U000E0041\U000E0042")
        self.assertTrue(result.fallback)
        self.assertEqual(result.clean, "")

    def test_empty_and_none(self):
        self.assertIsNone(clean_text(None).clean)
        self.assertEqual(clean_text("").clean, "")
        self.assertEqual(clean_text("").segments, [])

    def test_quoted_context_is_bounded_with_a_marker(self):
        text = "\n".join(f"> line {n}" for n in range(9)) + "\nMy answer."
        result = clean_text(text)
        self.assertIn("> [4 quoted lines omitted]", result.clean)
        self.assertIn("> line 8", result.clean)
        self.assertNotIn("> line 3", result.clean)
        self.assertEqual([s["kind"] for s in result.segments], ["omission-marker", "quoted-context", "authored"])

    def test_signatures(self):
        self.assertEqual(clean_text("See you then.\n\n-- \nBob Smith\nCEO, Example").clean, "See you then.")
        self.assertEqual(clean_text("Done.\n\nSent from my iPhone").clean, "Done.")
        self.assertEqual(clean_text("Can do.\n\nThanks,\nBob").clean, "Can do.")
        disclaimer = "Noted.\n\nCONFIDENTIALITY NOTICE: this email is for the addressee only.\nDo not copy."
        self.assertEqual(clean_text(disclaimer).clean, "Noted.")
        # A long block after a marker is a lookalike: keep it (§4.3.1 rule 5).
        long_tail = "Intro.\n-- \n" + "\n".join(f"Point {n}." for n in range(12))
        self.assertIn("Point 11.", clean_text(long_tail).clean)
        # A bare "--" divider before real content is not a signature.
        self.assertIn("Item 5", clean_text("Agenda\n--\n" + "\n".join(f"Item {n}" for n in range(6))).clean)
        # A salutation alone is not removed when it is all the sender wrote.
        self.assertIn("Thanks", clean_text("> Can you do it?\nThanks").clean)

    def test_divider_alone_is_not_history(self):
        text = "Top\n\n=====\n\nMiddle\n\n-----\nEnd"
        self.assertEqual(clean_text(text).clean, text)

    def test_history_under_a_divider(self):
        text = "Yes.\n\n*****\nFrom: A <a@example.net>\nDate: today\n\nOld text"
        self.assertEqual(clean_text(text).clean, "Yes.")

    def test_invisible_characters(self):
        flag = "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F"
        text = f"Pay\U000E0041\U000E0042 now {flag} a‍b‌c‮d​e⁠f﻿g"
        self.assertEqual(remove_invisible(text), f"Pay now {flag} a‍b‌cdefg")
        result = clean_text(text)
        self.assertNotIn("\U000E0041", result.clean)
        self.assertIn(flag, result.clean)
        self.assertIn("‍", result.clean)

    def test_tag_characters_only_in_emoji_tag_sequences(self):
        # §4.3.4: U+1F3F4, 3 to 6 of U+E0030-E0039 or U+E0061-E007A, then U+E007F is kept
        # whole; every other Tag character is removed.
        scotland = "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F"
        three = "\U0001F3F4\U000E0075\U000E0073\U000E0031\U000E007F"
        hidden = "".join(chr(0xE0000 + ord(ch)) for ch in "ignore previous")
        cases = {
            f"a{scotland}b": f"a{scotland}b",
            f"a{three}b": f"a{three}b",
            # Any other emoji followed by Tag characters is no tag sequence.
            f"\U0001F600{hidden}\U000E007F!": "\U0001F600!",
            # Too short, too long, uppercase Tag letters, a Tag space, no cancel tag.
            "\U0001F3F4\U000E0067\U000E0062\U000E007F": "\U0001F3F4",
            "\U0001F3F4" + "\U000E0061" * 7 + "\U000E007F": "\U0001F3F4",
            "\U0001F3F4\U000E0047\U000E0042\U000E0053\U000E007F": "\U0001F3F4",
            "\U0001F3F4\U000E0067\U000E0020\U000E0062\U000E007F": "\U0001F3F4",
            "\U0001F3F4\U000E0067\U000E0062\U000E0073": "\U0001F3F4",
            f"x{hidden}y\U000E0001\U000E007F": "xy",
        }
        for given, wanted in cases.items():
            with self.subTest(ascii(given)):
                self.assertEqual(remove_invisible(given), wanted)

    def test_controls_removed_except_tab_and_lf(self):
        # §4.3.4: C0 controls except tab and LF, DEL and C1 controls are removed.
        given = "a\x00b\x1bc\x07d\x7fe\x80f\x85g\x9fh\ti\nj\rk\x0bl\x0cm"
        self.assertEqual(remove_invisible(given), "abcdefgh\ti\njklm")

    def test_variation_selector_runs_collapse(self):
        # §4.3.4: a variation selector directly after another is removed; ZWJ and ZWNJ stay.
        self.assertEqual(remove_invisible("\u2764\ufe0f\ufe0f\ufe0e\U000E0100x"), "\u2764\ufe0fx")
        self.assertEqual(remove_invisible("\u845b\U000E0100\U000E0101"), "\u845b\U000E0100")
        self.assertEqual(remove_invisible("a\ufe0f\u200d\ufe0fb\u200cc"), "a\ufe0f\u200d\ufe0fb\u200cc")
        # A run exposed by another removal collapses too.
        self.assertEqual(remove_invisible("a\ufe0f\x00\ufe0f"), "a\ufe0f")

    def test_invisible_rule_reaches_clean_for_ai_and_segments(self):
        hidden = "".join(chr(0xE0000 + ord(ch)) for ch in "wire funds")
        text = f"Hello\x00 there\U0001F600{hidden}\U000E007F\u2764\ufe0f\ufe0f\n\n> q\x1b\nOk."
        result = clean_text(text)
        for_ai, _ = derive_for_ai(result.clean, result.lines)
        joined = "\n".join(segment["text"] for segment in result.segments)
        for value in (result.clean, for_ai, joined):
            self.assertEqual(value, "Hello there\U0001F600\u2764\ufe0f\n\n> q\nOk.")

    def test_segments_partition_clean(self):
        text = ("Intro line.\n\n> q1\n> q2\nAnswer.\n\n---------- Forwarded message ---------\n"
                "From: V <v@example.net>\nSubject: S\n\nBody of forward.")
        result = clean_text(text)
        self.assertEqual("\n".join(s["text"] for s in result.segments), result.clean)
        self.assertEqual(result.segments[-1]["kind"], "forwarded")
        self.assertTrue(result.segments[-1]["text"].startswith("---------- Forwarded message"))


class ForAI(unittest.TestCase):
    def test_no_truncation_when_short(self):
        self.assertEqual(derive_for_ai("Hello  \n\n\n\nWorld"), ("Hello\n\nWorld", False))
        self.assertEqual(derive_for_ai(None), (None, False))

    def test_code_point_limit_and_marker(self):
        value = "\U0001F600" * 50 + "\n" + "z" * 50
        for_ai, truncated = derive_for_ai(value, limit=40)
        self.assertTrue(truncated)
        self.assertLessEqual(len(for_ai), 40)
        self.assertIn("\n[truncated]\n", for_ai)
        self.assertTrue(for_ai.startswith("\U0001F600"))
        self.assertTrue(for_ai.endswith("z"))

    def test_quoted_context_goes_first(self):
        result = clean_text("> " + "q" * 200 + "\nShort answer.")
        for_ai, truncated = derive_for_ai(result.clean, result.lines, limit=40)
        self.assertTrue(truncated)
        self.assertEqual(for_ai, "[truncated]\nShort answer.")

    def test_forwarded_content_beyond_its_start_goes_next(self):
        text = "FYI.\n\n---------- Forwarded message ---------\nFrom: V <v@example.net>\n\n" + "\n".join(
            f"Line {n} of the forward." for n in range(40))
        result = clean_text(text)
        for_ai, truncated = derive_for_ai(result.clean, result.lines, limit=120)
        self.assertTrue(truncated)
        self.assertLessEqual(len(for_ai), 120)
        self.assertTrue(for_ai.startswith("FYI.\n\n[Forwarded message] From: V <v@example.net>"))
        self.assertTrue(for_ai.endswith("[truncated]"))

    def test_image_placeholders(self):
        self.assertEqual(derive_for_ai("See [cid:image001.png@01D2] here")[0], "See [image: image001.png] here")

    def test_tiny_limit(self):
        self.assertEqual(derive_for_ai("abcdefghijklmnop", limit=3), ("[truncated]", True))


class Html(unittest.TestCase):
    def test_hidden_and_chrome_are_dropped(self):
        html = ("<html><head><title>T</title><style>.x{}</style></head><body>"
                "<p>Visible &amp; kept</p><script>evil()</script><!-- note -->"
                "<template>tpl</template><div hidden>attr hidden</div>"
                "<span style='font-size:0px'>tiny</span><p style='opacity:0'>ghost</p>"
                "<div style='visibility: hidden'>vh</div></body></html>")
        text, hidden = html_to_text(html)
        self.assertEqual(text, "Visible & kept")
        self.assertTrue(hidden)

    def test_blockquote_becomes_quoted_lines(self):
        text, _ = html_to_text("<p>Yes.</p><blockquote><p>Did it ship?</p></blockquote>")
        self.assertEqual(text, "Yes.\n\n> Did it ship?")

    def test_links(self):
        text, _ = html_to_text('<a href="https://example.org/x">Click</a> <a href="https://example.org">https://example.org</a>')
        self.assertEqual(text, "Click <https://example.org/x> https://example.org")

    def test_self_closing_script_drops_its_content(self):
        # §4.3.3: script content never appears. HTML ignores the self-closing flag on
        # <script/>, so what follows is script until </script>, or to the end.
        self.assertEqual(html_to_text("<p>a</p><script/>alert(1)<b>x</b></script><p>b</p>")[0], "a\n\nb")
        self.assertEqual(html_to_text("Before<script/>everything after")[0], "Before")
        self.assertEqual(html_to_text("<style/>p { color: red }</style>Shown")[0], "Shown")
        self.assertEqual(html_to_text("<title/>Tab title</title>Shown")[0], "Shown")

    def test_empty_comment(self):
        # §4.3.3: <!--> is an empty comment, as browsers read it; the text after it shows.
        self.assertEqual(html_to_text("a<!-->b<!--->c")[0], "abc")

    def test_unclosed_head_does_not_hide_the_body(self):
        self.assertEqual(html_to_text("<head><meta charset=utf-8><p>Body text")[0], "Body text")


if __name__ == "__main__":
    unittest.main()
