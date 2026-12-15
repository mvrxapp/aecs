"""Shared helpers for the tests: paths, fixtures and a structural NormalizedEmail check."""

import base64
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE_ROOT = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(os.path.dirname(PACKAGE_ROOT))
CONFORMANCE = os.path.join(REPO_ROOT, "specs", "conformance")
SCHEMA = os.path.join(REPO_ROOT, "specs", "schema", "normalized-email.schema.json")

if PACKAGE_ROOT not in sys.path:
    sys.path.insert(0, PACKAGE_ROOT)


def fixtures(directory):
    for path in sorted(glob.glob(os.path.join(CONFORMANCE, directory, "*.json"))):
        with open(path, encoding="utf-8") as handle:
            yield os.path.basename(path), json.load(handle)


def message_octets():
    return [base64.b64decode(fixture["input"]["rawBase64"]) for _, fixture in fixtures("messages")]


INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
TAG = re.compile(r"[\U000E0000-\U000E007F]")
WARNINGS = {"message-id-synthesized", "date-unparseable", "duplicate-header", "charset-fallback",
            "malformed-mime", "body-truncated", "opaque-body", "hidden-content",
            "alternative-mismatch"}

try:
    import jsonschema  # optional: the full schema check runs only when it is installed
    with open(SCHEMA, encoding="utf-8") as handle:
        _VALIDATOR = jsonschema.Draft202012Validator(json.load(handle))
except ImportError:  # pragma: no cover - depends on the environment
    _VALIDATOR = None


def problems(email, octets=None):
    """Everything structurally wrong with a NormalizedEmail; empty means it passes."""
    found = []

    def check(condition, message):
        if not condition:
            found.append(message)

    def nullable(value, kind, name):
        check(value is None or isinstance(value, kind), f"{name}: {type(value).__name__}")

    def address(value, name):
        check(isinstance(value, dict) and isinstance(value.get("email"), str) and value["email"]
              and (value.get("name") is None or isinstance(value["name"], str)), f"{name}: {value!r}")

    try:
        json.dumps(email, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as error:
        found.append(f"not JSON-serialisable: {error}")
    check(isinstance(email.get("messageId"), str) and email["messageId"], "messageId")
    check(isinstance(email.get("threadId"), str) and email["threadId"], "threadId")

    metadata = email.get("metadata") or {}
    for key in ("from", "sender"):
        if metadata.get(key) is not None:
            address(metadata[key], key)
    for key in ("replyTo", "to", "cc", "bcc"):
        if key in metadata:
            check(isinstance(metadata[key], list), f"{key} not a list")
            for item in metadata[key] or []:
                address(item, key)
    for key in ("subject", "autoSubmitted", "listId"):
        nullable(metadata.get(key), str, key)
    for key in ("date", "receivedAt"):
        value = metadata.get(key)
        check(value is None or (isinstance(value, str) and INSTANT.fullmatch(value)), f"{key}: {value!r}")
    check((metadata.get("date") is None) == (metadata.get("timestamp") is None), "date/timestamp pairing")
    nullable(metadata.get("timestamp"), int, "timestamp")

    content = email.get("content") or {}
    for key in ("rawFull", "html", "text", "clean", "forAI"):
        nullable(content.get(key), str, key)
    encoding = content.get("rawFullEncoding")
    check(encoding in ("utf8", "base64", None), f"rawFullEncoding: {encoding!r}")
    if octets is not None and content.get("rawFull") is not None:
        if encoding == "base64":
            check(base64.b64decode(content["rawFull"]) == octets, "rawFull base64 is not the octets")
        else:
            check(content["rawFull"].encode("utf-8") == octets, "rawFull utf8 is not the octets")
    for key in ("clean", "forAI"):
        if content.get(key):
            check(not TAG.search(content[key]), f"{key} keeps Tag characters")
    processing = email.get("processing") or {}
    text, clean = content.get("text"), content.get("clean")
    # §4.3.1 rule 6. Text made only of characters §4.3.4 requires removing has nothing visible
    # to keep; there the invisible-character MUST prevails and clean may be empty.
    from aecs import remove_invisible
    if text and remove_invisible(text).strip():
        check(clean is not None and clean.strip() != "", "non-empty text gave an empty clean")
    segments = content.get("segments")
    if segments is not None:
        check(isinstance(segments, list), "segments not a list")
        check(not processing.get("cleanFallback"), "segments with cleanFallback")
        for index, segment in enumerate(segments):
            check(segment.get("id") == f"s{index}", f"segment id {segment.get('id')!r}")
            check(isinstance(segment.get("kind"), str) and segment["kind"], "segment kind")
            check(isinstance(segment.get("text"), str), "segment text")
        if clean is not None and all(isinstance(s.get("text"), str) for s in segments):
            check("\n".join(s["text"] for s in segments) == clean or (clean == "" and segments == []),
                  "segments do not partition clean")

    thread = email.get("thread") or {}
    check(thread.get("position") is None, "position must be null for one message")
    check(thread.get("threadIdSource") in ("references", "in-reply-to", "message-id", "fallback", None),
          "threadIdSource")
    nullable(thread.get("inReplyTo"), str, "inReplyTo")
    if "references" in thread:
        check(isinstance(thread["references"], list), "references not a list")

    for attachment in email.get("attachments") or []:
        check(isinstance(attachment.get("filename"), str), "attachment filename")
        check(isinstance(attachment.get("contentType"), str) and attachment["contentType"], "contentType")
        check(isinstance(attachment.get("size"), int) and attachment["size"] >= 0, "size")
        nullable(attachment.get("cid"), str, "cid")
        nullable(attachment.get("id"), str, "id")

    if email.get("processing") is not None:
        check(isinstance(processing.get("specVersion"), str)
              and re.fullmatch(r"\d+\.\d+", processing["specVersion"]), "specVersion")
        check(INSTANT.fullmatch(processing.get("processedAt") or ""), "processedAt")
        for key in ("cleanFallback", "forAITruncated"):
            if key in processing:
                check(isinstance(processing[key], bool), key)
        check(processing.get("textSource") in ("text/plain", "text/html", None), "textSource")
        warnings = processing.get("warnings")
        check(isinstance(warnings, list), "warnings")
        for warning in warnings or []:
            check(warning in WARNINGS or warning.startswith("x_"), f"unregistered warning {warning!r}")
    if _VALIDATOR is not None:
        found.extend(f"schema: {error.json_path}: {error.message}"
                     for error in _VALIDATOR.iter_errors(email))
    return found
