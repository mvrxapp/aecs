import unittest

import support  # noqa: F401
from aecs import parse_date


class Dates(unittest.TestCase):
    def test_date_fixtures(self):
        for _, fixture in support.fixtures("dates"):
            for case in fixture["cases"]:
                with self.subTest(case["name"]):
                    self.assertEqual(parse_date(case["input"]),
                                     (case["metadataDate"], case["metadataTimestamp"]))

    def test_grammar_edges(self):
        cases = {
            "29 jun 2026 14:32:00 +0000": ("2026-06-29T14:32:00Z", 1782743520),
            "Mon , 29 Jun 2026 14 : 32 : 00 +0000": ("2026-06-29T14:32:00Z", 1782743520),
            "Mon, 29 Jun 2026 14:32:00 xyz": ("2026-06-29T14:32:00Z", 1782743520),
            "29 Feb 2024 00:00:00 +0000": ("2024-02-29T00:00:00Z", 1709164800),
            "29 Feb 2100 00:00:00 +0000": (None, None),
            "1 Jan 0001 00:00:00 +0100": (None, None),  # the UTC instant falls before year 1
            "31 Dec 9999 23:59:59 -0001": (None, None),
            "1 Jan 10000 00:00:00 +0000": (None, None),
            "1 Foo 2026 00:00:00 +0000": (None, None),
            "1 Jan 2026 23:60:00 +0000": (None, None),
            "١ Jan 2026 00:00:00 +0000": (None, None),  # non-ASCII digits are not digits here
            "2026-06-29T14:32:00+08:00": ("2026-06-29T06:32:00Z", 1782714720),
            "2026-06-29T14:32:00.999Z": ("2026-06-29T14:32:00Z", 1782743520),
            "2026-06-29T14:32:60Z": (None, None),
            "": (None, None),
            "(only a comment)": (None, None),
        }
        for value, want in cases.items():
            with self.subTest(value):
                self.assertEqual(parse_date(value), want)

    def test_non_string_input(self):
        for value in (None, 0, b"Mon, 29 Jun 2026 14:32:00 +0000", [], {}):
            self.assertEqual(parse_date(value), (None, None))


if __name__ == "__main__":
    unittest.main()
