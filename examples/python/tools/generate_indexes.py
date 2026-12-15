#!/usr/bin/env python3
"""Build aecs/whatwg_indexes.json, the example's compact copy of the WHATWG Encoding indexes.

The index files are the normative data of the WHATWG Encoding Standard, published at
https://encoding.spec.whatwg.org/index-<name>.txt and kept in https://github.com/whatwg/encoding.
Each data line is "pointer<TAB>0xCODEPOINT<TAB>..."; lines starting with "#" are comments,
and the header names the file's Identifier and Date. AECS-1 pins the Encoding snapshot at
commit 45c90d7e46727d282aaf7794fbae60973831749b (committed 2026-12-10); the checked-in file
was generated from that commit, retrieved 2026-12-15, with:

    git clone https://github.com/whatwg/encoding /tmp/encoding
    git -C /tmp/encoding checkout 45c90d7e46727d282aaf7794fbae60973831749b
    python3 examples/python/tools/generate_indexes.py /tmp/encoding \\
        45c90d7e46727d282aaf7794fbae60973831749b 2026-12-10 2026-12-15

Output (one JSON object): "source", "commit", "committed" and "retrieved" say where the data
came from; "indexes" has one entry per index, keyed by the name in the file name ("jis0208"
for index-jis0208.txt), with the file's "identifier" and "date". index-iso-2022-jp-katakana.txt
is used only by an encoder and is left out. "gb18030-ranges" has "ranges", the file's
[pointer, code point] pairs in pointer order. Every other index has "runs": its
(pointer, code point) pairs in pointer order, written as runs. A run is three integers
"gap,delta,length": the pointer is the previous pair's pointer plus gap plus one, the code
point is the previous pair's code point plus delta (the first pair starts from pointer -1
and code point 0), and the next length minus one pairs each add one to both. The runs are
joined with spaces, compressed with zlib and written as base64 lines. aecs/charsets.py reads
this format.

Standard library only. Never read by the package at run time; only its output is.
"""

import base64
import glob
import json
import os
import re
import sys
import zlib

SKIP = {"iso-2022-jp-katakana"}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "aecs",
                   "whatwg_indexes.json")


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
    pairs.sort()
    return identifier, date, pairs


def runs(pairs):
    out, previous_pointer, previous_point = [], -1, 0
    for pointer, point in pairs:
        if out and pointer == previous_pointer + 1 and point == previous_point + 1:
            out[-1][2] += 1
        else:
            out.append([pointer - previous_pointer - 1, point - previous_point, 1])
        previous_pointer, previous_point = pointer, point
    text = " ".join(f"{gap},{delta},{length}" for gap, delta, length in out)
    packed = base64.b64encode(zlib.compress(text.encode("ascii"), 9)).decode("ascii")
    return [packed[i:i + 96] for i in range(0, len(packed), 96)]


def main(argv):
    if len(argv) != 5:
        print(__doc__)
        return 2
    repository, commit, committed, retrieved = argv[1:]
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
            entry["runs"] = runs(pairs)
        indexes[name] = entry
    data = {
        "source": "WHATWG Encoding Standard index files (https://encoding.spec.whatwg.org/), "
                  "from https://github.com/whatwg/encoding",
        "commit": commit,
        "committed": committed,
        "retrieved": retrieved,
        "generator": "examples/python/tools/generate_indexes.py",
        "indexes": indexes,
    }
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)
        handle.write("\n")
    print(f"wrote {OUT}: {len(indexes)} indexes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
