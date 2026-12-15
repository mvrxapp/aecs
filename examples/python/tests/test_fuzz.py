"""Cheap property and fuzz tests: nothing raises, and every output stays well formed.

Set AECS_FUZZ_SEED to replay a run, and AECS_FUZZ_ROUNDS to run longer.
"""

import os
import random
import re
import unittest

import support
from aecs import clean_text, derive_for_ai, extract_ids, normalize, parse_date, thread_id

SEED = int(os.environ.get("AECS_FUZZ_SEED", "20261215"))
ROUNDS = int(os.environ.get("AECS_FUZZ_ROUNDS", "150"))
INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

SEEDS = [
    b"From: a@example.com\r\nMessage-ID: <s1@example.net>\r\nContent-Type: multipart/alternative; boundary=A\r\n\r\n"
    b"--A\r\nContent-Type: text/plain; format=flowed; charset=utf-8\r\n\r\nHi \r\nthere\r\n> q\r\n"
    b"--A\r\nContent-Type: text/html; charset=windows-1252\r\n\r\n<p hidden>x</p><blockquote>q</blockquote>\x93\r\n--A--\r\n",
    b"From: =?utf-8?b?w6k=?= <b@example.com>\r\nReferences: <r1@example.net> (c) <r2@example.net>\r\nDate: Mon, 29 Jun 2026 14:32 PDT\r\n"
    b"Content-Type: multipart/mixed; boundary=M\r\n\r\n--M\r\nContent-Type: text/plain; charset=koi8-r\r\n\r\n\xc1\xc2\r\n"
    b"--M\r\nContent-Type: message/rfc822\r\n\r\nSubject: inner\r\n\r\nhi\r\n"
    b"--M\r\nContent-Type: application/octet-stream; name*=utf-8''%E2%82%AC.bin\r\nContent-Transfer-Encoding: base64\r\n\r\n!!notbase64\r\n--M--\r\n",
]


def mutate(rng, octets):
    data = bytearray(octets)
    for _ in range(rng.randint(1, 8)):
        choice = rng.random()
        position = rng.randrange(len(data) + 1)
        if choice < 0.3 and data:
            data[rng.randrange(len(data))] = rng.randrange(256)
        elif choice < 0.5:
            data[position:position] = rng.choice([b"\r\n", b"\r\n\r\n", b"--", b"=?utf-8?q?=FF?=", b"\xff\xfe",
                                                  b"Content-Type: multipart/mixed; boundary=Z\r\n", b"\r\n--Z\r\n",
                                                  b"(", b")", b"<", b">", b"@", b"\x00", "\U000E0041".encode("utf-8")])
        elif choice < 0.7 and data:
            del data[position:position + rng.randint(1, 40)]
        elif choice < 0.85 and data:
            start = rng.randrange(len(data))
            data[position:position] = data[start:start + rng.randint(1, 80)]
        else:
            data = data[:position]
    return bytes(data)


class Fuzz(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(SEED)

    def assert_well_formed(self, octets, label):
        email = normalize(octets, for_ai_limit=self.rng.choice([20, 200, 8000]))
        found = support.problems(email, octets)
        self.assertEqual(found, [], f"{label} seed={SEED}: {found}")

    def test_random_bytes(self):
        for round_number in range(ROUNDS):
            size = self.rng.choice([0, 1, 10, 100, 1000, 5000])
            octets = bytes(self.rng.randrange(256) for _ in range(size))
            self.assert_well_formed(octets, f"random round {round_number}")

    def test_mutated_messages(self):
        corpus = support.message_octets() + SEEDS
        for round_number in range(ROUNDS * 2):
            octets = mutate(self.rng, self.rng.choice(corpus))
            self.assert_well_formed(octets, f"mutation round {round_number}")

    def test_normalize_is_deterministic(self):
        for octets in support.message_octets() + SEEDS:
            a, b = normalize(octets, processed_at="2026-01-01T00:00:00Z"), normalize(
                octets, processed_at="2026-01-01T00:00:00Z")
            self.assertEqual(a, b)

    def test_dates(self):
        tokens = ["Mon,", "Sun ,", "29", "1", "00", "Jun", "jun", "Feb", "Foo", "2026", "99", "103", "0", "10000",
                  "14:32", "14:32:60", "25:00", "23:59:59", "+0000", "-0000", "+9999", "-2400", "EST", "pdt",
                  "A", "(c)", "(", ")", "\r\n ", " ", "T", "Z", "2026-06-29T14:32:00Z", "١", "\x00"]
        for _ in range(ROUNDS * 20):
            value = " ".join(self.rng.choice(tokens) for _ in range(self.rng.randint(0, 9)))
            date, timestamp = parse_date(value)
            self.assertEqual(date is None, timestamp is None, value)
            if date is not None:
                self.assertRegex(date, INSTANT)
                self.assertIsInstance(timestamp, int)
                self.assertEqual(parse_date(date), (date, timestamp), value)

    def test_threading_never_raises(self):
        alphabet = "<>@ ,()\\\r\n\tabc.é\u0000"
        for _ in range(ROUNDS * 10):
            value = "".join(self.rng.choice(alphabet) for _ in range(self.rng.randint(0, 30)))
            ids = extract_ids(value)
            self.assertTrue(all(isinstance(item, str) and item for item in ids))
            tid, source = thread_id(value, value, ids, value, value, None)
            self.assertTrue(tid)
            self.assertIn(source, ("references", "in-reply-to", "message-id", "fallback"))

    def test_clean_keeps_every_authored_line(self):
        # §4.3.1 rule 1 as a property: with no history or signature markers in play, every
        # authored line survives, wherever it sits among quoted lines.
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "42", "‍", "\U000E0041"]
        for _ in range(ROUNDS * 4):
            lines, authored = [], []
            for _ in range(self.rng.randint(1, 15)):
                kind = self.rng.random()
                sentence = " ".join(self.rng.choice(words) for _ in range(self.rng.randint(1, 5)))
                if kind < 0.4:
                    lines.append("> " + sentence)
                elif kind < 0.5:
                    lines.append("")
                else:
                    line = f"line {len(lines)} {sentence}"
                    lines.append(line)
                    authored.append(line.replace("\U000E0041", "").rstrip())
            text = "\n".join(lines)
            result = clean_text(text)
            for line in authored:
                self.assertIn(line, result.clean, text)
            if text.strip():
                self.assertTrue(result.clean.strip() or result.fallback, text)
            if result.segments is not None:
                self.assertEqual("\n".join(s["text"] for s in result.segments), result.clean)

    def test_for_ai_bounds(self):
        for _ in range(ROUNDS * 2):
            text = "".join(self.rng.choice(["a", " ", "\n", "> q\n", "\U0001F600", "é", "\n\n\n", "[cid:x@y]"])
                           for _ in range(self.rng.randint(0, 400)))
            limit = self.rng.randint(0, 300)
            result = clean_text(text)
            for_ai, truncated = derive_for_ai(result.clean, result.lines or None, limit)
            if result.clean is None:
                continue
            if truncated:
                self.assertIn("[truncated]", for_ai)
                self.assertLessEqual(len(for_ai), max(limit, len("[truncated]")))
            else:
                self.assertLessEqual(len(for_ai), limit)


if __name__ == "__main__":
    unittest.main()
