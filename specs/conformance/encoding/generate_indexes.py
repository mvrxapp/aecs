#!/usr/bin/env python3
"""
Build whatwg-indexes.json from the WHATWG Encoding Standard's index files.

The index files are the normative data of the Encoding Standard, published at
https://encoding.spec.whatwg.org/index-<name>.txt and kept in the standard's repository,
https://github.com/whatwg/encoding. Each data line is "pointer<TAB>0xCODEPOINT<TAB>..."; lines
starting with "#" are comments, and the header names the file's Identifier and Date.

whatwg-indexes.json was generated from that repository at commit
45c90d7e46727d282aaf7794fbae60973831749b (committed 2026-12-10), retrieved 2026-12-15.
To regenerate it, check that repository out and run:

    python3 specs/conformance/encoding/generate_indexes.py /path/to/whatwg/encoding COMMIT

Output format (one JSON object):

    source        where and when the data was taken from
    indexes       one entry per index, keyed by the index name in the file name
                  ("jis0208" for index-jis0208.txt):
                    identifier, date   copied from the file's header
                    codePoints         a list whose position is the pointer and whose value
                                       is the code point, or null where the index has none
                  "gb18030-ranges" has "ranges" instead: a list of [pointer, code point]
                  pairs in pointer order, as the file lists them.

Standard library only.
"""

import glob
import json
import os
import re
import sys

# index-iso-2022-jp-katakana.txt is used only by an encoder, so it is left out.
SKIP = {"iso-2022-jp-katakana"}


def read_index(path):
    identifier = date = None
    pairs = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("#"):
                match = re.match(r"# (Identifier|Date): (\S+)", line)
                if match:
                    if match.group(1) == "Identifier":
                        identifier = match.group(2)
                    else:
                        date = match.group(2)
                continue
            fields = line.split("\t")
            if len(fields) < 2 or not fields[0].strip():
                continue
            pairs.append((int(fields[0].strip()), int(fields[1].strip(), 16)))
    return identifier, date, pairs


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    repository, commit = argv[1], argv[2]
    indexes = {}
    for path in sorted(glob.glob(os.path.join(repository, "index-*.txt"))):
        name = os.path.basename(path)[len("index-"):-len(".txt")]
        if name in SKIP:
            continue
        identifier, date, pairs = read_index(path)
        entry = {"identifier": identifier, "date": date}
        if name == "gb18030-ranges":
            entry["ranges"] = [list(pair) for pair in pairs]
        else:
            points = [None] * (max(pointer for pointer, _ in pairs) + 1)
            for pointer, code_point in pairs:
                points[pointer] = code_point
            entry["codePoints"] = points
        indexes[name] = entry
    data = {
        "source": ("WHATWG Encoding Standard index files (https://encoding.spec.whatwg.org/), "
                   f"from https://github.com/whatwg/encoding at commit {commit}, "
                   "committed 2026-12-10, retrieved 2026-12-15"),
        "indexes": indexes,
    }
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatwg-indexes.json")
    with open(out, "w", encoding="utf-8") as handle:
        handle.write("{\n")
        handle.write(f'"source": {json.dumps(data["source"])},\n"indexes": {{\n')
        names = list(indexes)
        for i, name in enumerate(names):
            body = json.dumps(indexes[name], separators=(",", ":"))
            handle.write(f"{json.dumps(name)}: {body}{',' if i < len(names) - 1 else ''}\n")
        handle.write("}\n}\n")
    print(f"wrote {out}: {len(indexes)} indexes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
