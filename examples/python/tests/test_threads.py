import unittest

import support  # noqa: F401  (puts the package on sys.path)
from aecs import extract_ids, fallback_thread_id, parse_date, synthetic_message_id, thread_id, valid_message_id


class ThreadingFixtures(unittest.TestCase):
    def test_threading_fixtures(self):
        for name, fixture in support.fixtures("fixtures"):
            with self.subTest(name):
                given = fixture["input"]
                date, timestamp = parse_date(given["date"])
                # Each references element is a whole header value (DRIVER.md).
                references = [found for element in given["references"] for found in extract_ids(element)]
                got, _ = thread_id(given["messageId"], given["inReplyTo"], references,
                                   given["from"], given["subject"], date)
                self.assertEqual(got, fixture["expected"]["threadId"])
                self.assertEqual(timestamp, fixture["expected"]["metadataTimestamp"])

    def test_reference_extraction_fixtures(self):
        for _, fixture in support.fixtures("references"):
            for case in fixture["cases"]:
                with self.subTest(case["name"]):
                    given, want = case["input"], case["expected"]
                    references = extract_ids(given.get("references"))
                    in_reply_to = (extract_ids(given.get("inReplyTo")) or [None])[0]
                    tid, source = thread_id(given.get("messageId"), given.get("inReplyTo"), references,
                                            given.get("from"), given.get("subject"),
                                            parse_date(given.get("date"))[0])
                    self.assertEqual(references, want["references"])
                    self.assertEqual(in_reply_to, want["inReplyTo"])
                    self.assertEqual((tid, source), (want["threadId"], want["threadIdSource"]))


class Rules(unittest.TestCase):
    def test_validity_is_the_minimal_test(self):
        self.assertEqual(valid_message_id("  <a@b>  "), "a@b")
        self.assertIsNone(valid_message_id("<a@b@c>"))
        self.assertIsNone(valid_message_id("<@b>"))
        self.assertIsNone(valid_message_id("<a@>"))
        self.assertIsNone(valid_message_id(""))
        self.assertIsNone(valid_message_id(None))
        # §5.1: whitespace and control characters make a value invalid, so a whole value
        # with a comment falls through to the next rule.
        self.assertIsNone(valid_message_id("<a@b> (comment)"))
        self.assertIsNone(valid_message_id("<a b@c>"))
        self.assertIsNone(valid_message_id("<a\x00b@c>"))
        self.assertIsNone(valid_message_id("< a@b >"))
        self.assertEqual(valid_message_id("\u2003<a@b>\u0085"), "a@b")

    def test_ids_are_case_sensitive(self):
        self.assertEqual(thread_id("<X@Example.com>", None, [], None, None, None)[0], "X@Example.com")

    def test_rule_order(self):
        self.assertEqual(thread_id("m@x", "p@x", ["bad", "r@x"], None, None, None), ("r@x", "references"))
        self.assertEqual(thread_id("m@x", "p@x", ["bad"], None, None, None), ("p@x", "in-reply-to"))
        self.assertEqual(thread_id("m@x", "<p@x> <q@x>", [], None, None, None), ("m@x", "message-id"))
        self.assertEqual(thread_id(None, None, [], "A@B.c", " Hi ", None)[1], "fallback")

    def test_fallback_encoding(self):
        # §5.5: the From address is lowercased, the subject lowercased and trimmed, NFC applied.
        self.assertEqual(fallback_thread_id("A@B.C", "  Café  ", "2026-01-01T00:00:00Z"),
                         fallback_thread_id("a@b.c", "café", "2026-01-01T00:00:00Z"))
        import hashlib
        self.assertEqual(fallback_thread_id(None, None, None), hashlib.sha256(b"::").hexdigest())

    def test_extraction_edge_cases(self):
        self.assertEqual(extract_ids("<a@b> (x <c@d>) <e@f>"), ["a@b", "e@f"])
        self.assertEqual(extract_ids("a@b,,  c@d"), ["a@b", "c@d"])
        self.assertEqual(extract_ids(None), [])
        self.assertEqual(extract_ids("  "), [])
        self.assertEqual(extract_ids("<a1 @b> c@d"), ["c@d"])  # pieces with < or > are dropped
        self.assertEqual(extract_ids("<a@b> (unclosed <c@d>"), ["a@b"])

    def test_synthetic_id_hashes_octets(self):
        self.assertEqual(synthetic_message_id(b""), "generated-e3b0c44298fc1c149afbf4c8996fb924@aecs.local")


if __name__ == "__main__":
    unittest.main()
