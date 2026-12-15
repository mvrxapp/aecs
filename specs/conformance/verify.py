#!/usr/bin/env python3
"""
Checker for the AECS-1 conformance fixtures in specs/conformance/.

This is not an implementation of AECS-1. It is an independent, minimal reading of
AECS-1 §5 (threading), §6 (timestamps) and §4.1.1 (synthetic Message-IDs), used only to
confirm that the fixtures' "expected" values agree with the specification. It also checks the
content-preservation fixtures (specs/conformance/content/*.json) against the line rules
in AECS-1 §4.3.1: every line a fixture requires to be kept must be one the spec forbids
removing, and every line it requires to be removed must be one the spec allows removing. Run it whenever a
fixture is added or changed:

    python3 specs/conformance/verify.py
"""

import base64
import glob
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))


def strip_id(raw: str) -> str:
    value = raw.strip()
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1].strip()
    return value


def valid_message_id(raw) -> Optional[str]:
    if not raw:
        return None
    value = strip_id(raw)
    if value.count("@") != 1:
        return None
    left, right = value.split("@", 1)
    if not left or not right:
        return None
    return value


def thread_id_and_source(msg: dict):
    """AECS-1 §5.3. Returns (threadId, threadIdSource)."""
    for ref in msg["references"]:
        value = valid_message_id(ref)
        if value:
            return value, "references"
    value = valid_message_id(msg["inReplyTo"])
    if value:
        return value, "in-reply-to"
    value = valid_message_id(msg["messageId"])
    if value:
        return value, "message-id"
    subject = unicodedata.normalize("NFC", (msg["subject"] or "").strip().lower())
    from_email = unicodedata.normalize("NFC", (msg["from"] or "").lower())
    date = unicodedata.normalize("NFC", metadata_date(msg["date"]) or "")
    basis = f"{from_email}:{subject}:{date}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest(), "fallback"


def thread_id(msg: dict) -> str:
    return thread_id_and_source(msg)[0]


# --- AECS-1 §5.2 Message-ID extraction ----------------------------------------------

def remove_comments(value: str) -> str:
    out, depth, escaped = [], 0, False
    for ch in value:
        if escaped:
            escaped = False
            if depth == 0:
                out.append(ch)
            continue
        if ch == "\\":
            escaped = True
            if depth == 0:
                out.append(ch)
            continue
        if ch == "(":
            depth += 1
            continue
        if ch == ")" and depth > 0:
            depth -= 1
            continue
        if depth == 0:
            out.append(ch)
    return "".join(out)


def unfold(value: str) -> str:
    return re.sub(r"\r?\n(?=[ \t])", "", value)


def extract_ids(value) -> list:
    if not value:
        return []
    text = remove_comments(unfold(value))
    found = re.findall(r"<([^<>\s]+)>", text)
    if found:
        return found
    return [piece for piece in re.split(r"[\s,]+", text) if piece]


# --- AECS-1 §6.1 Date parsing ---------------------------------------------------------

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
ZONES = {"ut": 0, "gmt": 0, "z": 0, "est": -300, "edt": -240, "cst": -360, "cdt": -300,
         "mst": -420, "mdt": -360, "pst": -480, "pdt": -420}
RFC5322 = re.compile(
    r"^(?:[A-Za-z]+\s*,\s*)?(\d{1,2})\s+([A-Za-z]{3})\s+(\d{2,4})\s+"
    r"(\d{1,2})\s*:\s*(\d{1,2})(?:\s*:\s*(\d{1,2}))?\s*([+-]\d{4}|[A-Za-z]+)$"
)
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$")


def parse_date(value) -> Optional[datetime]:
    if not value:
        return None
    text = " ".join(remove_comments(unfold(value)).split())
    if ISO.match(text):
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).replace(microsecond=0)
        except ValueError:
            return None
    match = RFC5322.match(text)
    if not match:
        return None
    day, mon, year, hour, minute, second, zone = match.groups()
    month = MONTHS.get(mon.lower())
    if month is None:
        return None
    y = int(year)
    if len(year) == 2:
        y += 2000 if y < 50 else 1900
    elif len(year) == 3:
        y += 1900
    sec = int(second) if second is not None else 0
    if sec == 60:
        sec = 59
    if zone[0] in "+-":
        minutes = int(zone[1:3]) * 60 + int(zone[3:5])
        offset = -minutes if zone[0] == "-" else minutes
    else:
        offset = ZONES.get(zone.lower(), 0)
    if y < 1 or y > 9999:
        return None
    try:
        local = datetime(y, month, int(day), int(hour), int(minute), sec,
                         tzinfo=timezone(timedelta(minutes=offset)))
        return local.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def metadata_date(date):
    parsed = parse_date(date)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ") if parsed else None


def metadata_timestamp(date):
    parsed = parse_date(date)
    if not parsed:
        return None
    return int((parsed - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds())


# --- AECS-1 §4.3.1 line rules (content-preservation fixtures) ---------------------

def is_attribution(lines, i):
    line = lines[i].strip()
    if re.match(r"^On\b.+wrote:$", line, re.I):
        return True
    if not re.match(r"^On\b.+", line, re.I) or i + 1 >= len(lines):
        return False
    nxt = lines[i + 1].strip()
    after = lines[i + 2].strip() if i + 2 < len(lines) else ""
    return bool(re.search(r"wrote:$", nxt, re.I)) and len(nxt) <= 80 and (after == "" or after.startswith(">"))


def is_header_block(lines, i):
    if i < 0 or i >= len(lines) or not re.match(r"^From:\s+\S+", lines[i].strip(), re.I):
        return False
    window = [l.strip() for l in lines[i + 1:i + 6] if l.strip()]
    return any(re.match(r"^(Sent|Date|To|Subject):\s+", l, re.I) for l in window)


def is_forward_marker(lines, i):
    """True when the previous non-empty line marks a forward, so the header block is forwarded content."""
    prev = next((lines[j].strip() for j in range(i - 1, -1, -1) if lines[j].strip()), "")
    return bool(re.match(r"^[-_]{2,}\s*Forwarded message\s*[-_]{2,}$", prev, re.I) or re.match(r"^Begin forwarded message:$", prev, re.I))


def history_start(lines):
    for i, raw in enumerate(lines):
        line = raw.strip()
        if re.match(r"^-{2,}\s*Original Message\s*-{2,}$", line, re.I):
            return i
        if re.match(r"^_{5,}$", line):
            nxt = next((j for j in range(i + 1, len(lines)) if lines[j].strip()), -1)
            if is_header_block(lines, nxt):
                return i
        elif is_header_block(lines, i) and not is_forward_marker(lines, i):
            return i
    return len(lines)


def classify(lines):
    """Return (kind per line, index where unprefixed history starts)."""
    end = history_start(lines)
    kinds = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if i >= end:
            kinds.append("history")
        elif not line:
            kinds.append("blank")
        elif line.startswith(">"):
            kinds.append("quoted")
        elif is_attribution(lines, i) or (i > 0 and re.search(r"wrote:$", line, re.I) and is_attribution(lines, i - 1)):
            kinds.append("attribution")
        else:
            kinds.append("authored")
    return kinds


def check_content_fixture(fixture):
    """Return a list of problems; empty means the fixture agrees with §4.3.1."""
    lines = fixture["input"]["text"].split("\n")
    kinds = classify(lines)
    authored = [i for i, k in enumerate(kinds) if k == "authored"]
    last_authored = authored[-1] if authored else -1
    problems = []

    def owning_lines(snippet):
        return [i for i, l in enumerate(lines) if snippet in l]

    for snippet in fixture["expected"].get("mustContain", []):
        idx = owning_lines(snippet)
        if not idx:
            problems.append(f"mustContain not in input: {snippet!r}")
        elif authored and not any(kinds[i] == "authored" for i in idx):
            problems.append(f"mustContain is not an authored line, so §4.3.1 allows removing it: {snippet!r}")
    for snippet in fixture["expected"].get("mustNotContain", []):
        idx = owning_lines(snippet)
        if not idx:
            problems.append(f"mustNotContain not in input: {snippet!r}")
        for i in idx:
            removable = kinds[i] in ("history", "attribution") or (kinds[i] == "quoted" and i > last_authored)
            if not removable:
                problems.append(f"mustNotContain is a line §4.3.1 requires keeping: {snippet!r}")
    return problems


def report(label, problems):
    print(f"[{'FAIL' if problems else 'ok'}] {label}")
    for problem in problems:
        print(f"         {problem}")
    return bool(problems)


def check_threading_fixture(fixture):
    got_thread_id = thread_id(fixture["input"])
    got_date = metadata_date(fixture["input"]["date"])
    got_timestamp = metadata_timestamp(fixture["input"]["date"])
    want = fixture["expected"]
    problems = []
    if got_thread_id != want["threadId"]:
        problems.append(f"threadId: got={got_thread_id!r} want={want['threadId']!r}")
    if "metadataDate" in want and got_date != want["metadataDate"]:
        problems.append(f"metadataDate: got={got_date!r} want={want['metadataDate']!r}")
    if got_timestamp != want["metadataTimestamp"]:
        problems.append(f"timestamp: got={got_timestamp!r} want={want['metadataTimestamp']!r}")
    return problems


def check_dates_fixture(fixture):
    problems = []
    for case in fixture["cases"]:
        got_date = metadata_date(case["input"])
        got_ts = metadata_timestamp(case["input"])
        if got_date != case["metadataDate"] or got_ts != case["metadataTimestamp"]:
            problems.append(f"{case['input']!r}: got ({got_date!r}, {got_ts!r}) want "
                            f"({case['metadataDate']!r}, {case['metadataTimestamp']!r})")
    return problems


def check_references_fixture(fixture):
    problems = []
    for case in fixture["cases"]:
        inp, want = case["input"], case["expected"]
        refs = extract_ids(inp.get("references"))
        irt = extract_ids(inp.get("inReplyTo"))
        msg = {
            "references": refs,
            "inReplyTo": inp.get("inReplyTo"),
            "messageId": inp.get("messageId"),
            "from": inp.get("from"),
            "subject": inp.get("subject"),
            "date": inp.get("date"),
        }
        got = {
            "references": refs,
            "inReplyTo": irt[0] if irt else None,
        }
        got["threadId"], got["threadIdSource"] = thread_id_and_source(msg)
        for key, value in want.items():
            if got.get(key) != value:
                problems.append(f"{case['name']}: {key} got={got.get(key)!r} want={value!r}")
    return problems


def header_value(octets: bytes, name: str):
    head = octets.split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
    text = unfold(head.decode("latin-1"))
    for line in re.split(r"\r?\n", text):
        if line.lower().startswith(name.lower() + ":"):
            return line.split(":", 1)[1].strip()
    return None


def check_message_fixture(fixture):
    problems = []
    inp, want = fixture["input"], fixture["expected"]
    octets = base64.b64decode(inp["rawBase64"])
    try:
        octets.decode("utf-8")
        encoding = "utf8"
    except UnicodeDecodeError:
        encoding = "base64"
    got = {"rawFullEncoding": encoding}
    own_id = valid_message_id(header_value(octets, "Message-ID"))
    got["messageId"] = own_id or "generated-" + hashlib.sha256(octets).hexdigest()[:32] + "@aecs.local"
    if "rawFull" in want:
        got["rawFull"] = octets.decode("utf-8") if encoding == "utf8" else base64.b64encode(octets).decode("ascii")
    msg = {
        "references": extract_ids(header_value(octets, "References")),
        "inReplyTo": header_value(octets, "In-Reply-To"),
        "messageId": header_value(octets, "Message-ID"),
        "from": (extract_ids(header_value(octets, "From")) or [None])[0],
        "subject": header_value(octets, "Subject"),
        "date": header_value(octets, "Date"),
    }
    got["threadId"], got["threadIdSource"] = thread_id_and_source(msg)
    for key, value in want.items():
        if key == "warningsInclude":
            continue
        if got.get(key) != value:
            problems.append(f"{key}: got={got.get(key)!r} want={value!r}")
    if "warningsInclude" in want and own_id is None and "message-id-synthesized" not in want["warningsInclude"]:
        problems.append("synthetic messageId but expected warnings omit message-id-synthesized")
    return problems


def check_schema_fixtures(paths):
    try:
        import jsonschema
    except ImportError:
        print("[skip] schema/ instances (pip install jsonschema to check them)")
        return 0
    schema = json.load(open(os.path.join(HERE, "..", "schema", "normalized-email.schema.json")))
    validator = jsonschema.Draft202012Validator(schema)
    failures = 0
    for path in paths:
        fixture = json.load(open(path))
        errors = list(validator.iter_errors(fixture["instance"]))
        ok = (not errors) == fixture["valid"]
        problems = [] if ok else [f"expected valid={fixture['valid']}, errors={[e.message for e in errors][:3]}"]
        failures += report(f"schema/{os.path.basename(path)}", problems)
    return failures


def run(directory, check):
    paths = sorted(glob.glob(os.path.join(HERE, directory, "*.json")))
    failures = 0
    for path in paths:
        failures += report(f"{directory}/{os.path.basename(path)}", check(json.load(open(path))))
    print(f"{len(paths) - failures}/{len(paths)} {directory}/ fixtures verified\n")
    return len(paths), failures


def main() -> int:
    total, failures = 0, 0
    for directory, check in (
        ("fixtures", check_threading_fixture),
        ("references", check_references_fixture),
        ("dates", check_dates_fixture),
        ("messages", check_message_fixture),
        ("content", check_content_fixture),
    ):
        count, failed = run(directory, check)
        total += count
        failures += failed
    schema_paths = sorted(glob.glob(os.path.join(HERE, "schema", "*.json")))
    failures += check_schema_fixtures(schema_paths)
    total += len(schema_paths)
    if total == 0:
        print("no fixtures found: run from anywhere, but keep this file inside specs/conformance/")
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
