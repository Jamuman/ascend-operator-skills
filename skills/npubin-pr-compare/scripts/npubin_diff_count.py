#!/usr/bin/env python3
"""Compare two npubin cache trees and return a compact verdict.

Usage:
  python3 npubin_diff_count.py A=/cache/a B=/cache/b

Prints one line:
  variants=<n> same=<n> diff=<n> partial=<n> changed=<n> result=<SAME|DIFF>

Exit code: 0 = SAME, 1 = DIFF, 2 = usage/scan error.

Identity and status rules are shared with npubin_compare.py:
  identity = (kernel name, sha256 of normalized .ttir)
  per-cache value = set of npubin md5s
"""

import sys

from npubin_compare import classify, merge_variants, scan_cache


def main(argv):
    if len(argv) != 3 or "=" not in argv[1] or "=" not in argv[2]:
        sys.stderr.write("usage: npubin_diff_count.py A=cache_a B=cache_b\n")
        return 2
    scans = []
    labels = []
    for item in argv[1:]:
        label, path = item.split("=", 1)
        labels.append(label)
        entries, _stats = scan_cache(path)
        scans.append((label, entries))
    ordered, data = merge_variants(scans)
    counts = {"SAME": 0, "DIFF": 0, "PARTIAL": 0}
    for key in ordered:
        status, _ = classify(data[key], labels)
        counts[status] = counts.get(status, 0) + 1
    changed = counts["DIFF"] + counts["PARTIAL"]
    result = "SAME" if changed == 0 else "DIFF"
    print("variants=%d same=%d diff=%d partial=%d changed=%d result=%s" % (
        len(ordered), counts["SAME"], counts["DIFF"], counts["PARTIAL"],
        changed, result))
    return 0 if result == "SAME" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
