#!/usr/bin/env python3
"""Conformance driver for the example Python implementation.

Protocol: specs/conformance/DRIVER.md. One JSON request per line on stdin, one JSON response
per line on stdout. Run from the repository root:

    node conformance/run.mjs -- python3 examples/python/driver.py
"""

import base64
import binascii
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from aecs import (  # noqa: E402
    HeaderLimitError,
    clean_text,
    derive_for_ai,
    extract_ids,
    normalize,
    parse_date,
    thread_id,
)


def _text(value):
    return value if isinstance(value, str) else None


def handle(request):
    if not isinstance(request, dict):
        return {"error": "request is not a JSON object"}
    op = request.get("op")
    if op == "threadId":
        date, _ = parse_date(_text(request.get("date")))
        # Each element is one whole References header value (DRIVER.md): extract its IDs
        # as §5.2 does and concatenate them in element order.
        references = [found for element in request.get("references") or []
                      if isinstance(element, str) for found in extract_ids(element)]
        tid, source = thread_id(_text(request.get("messageId")), _text(request.get("inReplyTo")),
                                references, _text(request.get("from")),
                                _text(request.get("subject")), date)
        return {"threadId": tid, "threadIdSource": source}
    if op == "extractIds":
        return {"ids": extract_ids(_text(request.get("value")))}
    if op == "date":
        date, timestamp = parse_date(_text(request.get("value")))
        return {"metadataDate": date, "metadataTimestamp": timestamp}
    if op == "normalize":
        try:
            octets = base64.b64decode(request.get("rawBase64") or "", validate=False)
        except (binascii.Error, ValueError) as error:
            return {"error": f"rawBase64 is not base64: {error}"}
        try:
            return {"email": normalize(octets)}
        except HeaderLimitError as error:
            # §4.3.2: no identifiers from a truncated header section, so the request fails.
            return {"error": f"normalize failed: {error}"}
    if op == "clean":
        result = clean_text(_text(request.get("text")))
        if result.clean is None or not result.clean:
            return {"clean": None, "forAI": None}
        for_ai, _ = derive_for_ai(result.clean, None if result.fallback else result.lines)
        return {"clean": result.clean, "forAI": for_ai}
    return {"unsupported": True}


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            response = handle(json.loads(line))
        except Exception as error:  # noqa: BLE001 - report, never crash the runner
            response = {"error": f"{type(error).__name__}: {error}"}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
