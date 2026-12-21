#!/usr/bin/env python3
"""Compare triton-ascend *.npubin sets produced in one or more TRITON_CACHE_DIR trees.

Why not compare cache directory names?
  Triton's cache key is
      sha256(triton_key + src.hash() + backend.hash() + options.hash() + env)
  and triton_key fingerprints every compiler/backend/language python file plus
  libtriton.  Two wheels therefore give the *same* kernel+config a *different*
  cache directory.  Comparing by directory name across wheels is wrong.

What is compared instead?
  Identity of a compiled variant = (kernel name, normalized .ttir content).
  The .ttir is the IR handed to the Ascend backend: it already contains the
  autotune constexpr values, so every autotune config becomes its own variant.
  Source-file paths inside `loc(...)` are reduced to basenames so moving the
  test repo does not change the identity.  npubin md5 is compared per identity.

Usage:
  python3 npubin_compare.py CACHE_A CACHE_B
  python3 npubin_compare.py A=dir_a B=dir_b C=dir_c -o npubin_compare.csv
  python3 npubin_compare.py dir_a dir_b --summary-csv summary.csv --strict

Outputs (all optional except stdout summary):
  -o/--out            wide table: one row per variant, one md5 column per wheel
  --long-csv          long table: one row per (wheel, variant)
  --summary-csv       per-kernel aggregate
  --pairwise-csv      per-(baseline, wheel) change counts
  --strict            exit 1 when any variant is not identical everywhere
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import defaultdict

LOC_RE = re.compile(r'loc\("([^"]*)"')
UNKNOWN = "unknown"

# option fields worth printing; missing ones stay empty
OPTION_FIELDS = ("num_warps", "num_stages", "num_ctas", "multibuffer",
                 "target_arch", "backend_name")

# Options that can change the generated binary without changing .ttir.  They are
# part of the variant identity so equal IR under different launch/compile
# options is not merged into one row.
IDENTITY_OPTION_FIELDS = ("num_warps", "num_stages", "num_ctas", "cluster_dims")

# Metadata is part of the variant identity: two npubin can share the exact same
# .ttir yet differ because of a backend option (e.g. multibuffer true/false).
# These fields are excluded because they cannot change the binary:
#   hash              - includes triton_key, absolute paths and grid
#   grid_num_tiles    - launch grid, not codegen
#   name/kernel_name  - already in the identity
#   triton/llvm ver   - wheel-level metadata; excluded so different builds pair
# `bisheng_options` keeps its compiler flags but drops absolute paths.
META_IGNORED_FIELDS = {"hash", "grid_num_tiles", "name", "kernel_name",
                       "triton_version", "llvm_version"}
ABS_PATH_RE = re.compile(r"(?:/[^\s:]+)+/([A-Za-z0-9_.+-]+)")


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def normalize_ttir(data):
    """Replace absolute paths inside loc("...") with the last two components."""
    text = data.decode("utf-8", "replace")

    def _repl(match):
        path = match.group(1)
        if path == UNKNOWN or "/" not in path and "\\" not in path:
            return match.group(0)
        parts = path.replace("\\", "/").split("/")
        return 'loc("' + "/".join(parts[-2:]) + '"'

    return LOC_RE.sub(_repl, text).encode("utf-8")


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def load_meta(json_path):
    data = read_bytes(json_path)
    if data is None:
        return {}
    try:
        return json.loads(data.decode("utf-8", "replace"))
    except (ValueError, TypeError):
        return {}


def meta_signature(meta):
    """Stable hash of the compile options that can affect the binary."""
    cleaned = {}
    for key, value in meta.items():
        if key in META_IGNORED_FIELDS:
            continue
        if key == "bisheng_options" and isinstance(value, str):
            value = ABS_PATH_RE.sub(r"\1", value)
        cleaned[key] = value
    encoded = json.dumps(cleaned, sort_keys=True, default=str).encode("utf-8")
    return sha256_hex(encoded)


def scan_cache(cache_dir):
    """Return {(kernel, ttir_sha): entry} plus scan statistics for one cache tree."""
    entries = defaultdict(list)
    stats = {"npubin": 0, "without_ir": 0, "json": 0}
    root_dir = os.path.abspath(cache_dir)
    for root, _dirs, files in os.walk(root_dir):
        for filename in files:
            if not filename.endswith(".npubin"):
                continue
            stats["npubin"] += 1
            kernel = filename[: -len(".npubin")]
            npubin_path = os.path.join(root, filename)
            stem = os.path.join(root, kernel)

            ttir = read_bytes(stem + ".ttir")
            ir_kind = "ttir"
            if ttir is None:
                ttir = read_bytes(stem + ".source")
                ir_kind = "source"
            if ttir is None:
                # No IR to key on; fall back to kernel name + file size.
                size = os.path.getsize(npubin_path)
                ir_sha = "noir-" + sha256_hex(("%s:%d" % (kernel, size)).encode())[:40]
                ir_kind = "none"
                stats["without_ir"] += 1
            else:
                ir_sha = sha256_hex(normalize_ttir(ttir))

            meta = load_meta(stem + ".json")
            if meta:
                stats["json"] += 1

            md5_path = npubin_path
            md5 = hashlib.md5(read_bytes(md5_path) or b"").hexdigest()
            entry = {
                "kernel": kernel,
                "ir_sha": ir_sha,
                "ir_kind": ir_kind,
                "npubin_md5": md5,
                "size": os.path.getsize(npubin_path),
                "cache_key": os.path.basename(root),
                "rel_dir": os.path.relpath(root, root_dir),
            }
            for field in OPTION_FIELDS:
                entry[field] = meta.get(field, "")
            sem_opts = tuple(str(meta.get(f, "")) for f in IDENTITY_OPTION_FIELDS)
            entry["sem_opts"] = sem_opts
            entry["opt_sig"] = meta_signature(meta)
            # Pair across wheels by (kernel, IR); one IR may still yield several
            # npubin (different backend options, e.g. multibuffer on/off), so the
            # per-cache value is the *set* of md5s.  Option signatures can change
            # between wheels and must not prevent pairing.
            entries[(kernel, ir_sha)].append(entry)
    return entries, stats


def resolve_inputs(raw_inputs):
    """Accept `label=dir`, bare `dir`, or a trailing label via --labels."""
    resolved = []
    for item in raw_inputs:
        if "=" in item and not os.path.isdir(item):
            label, path = item.split("=", 1)
        else:
            label, path = None, item
        if not os.path.isdir(path):
            raise SystemExit("cache directory not found: %s" % path)
        resolved.append((label, os.path.abspath(path)))
    # labels: explicit, else basename, de-duplicated
    used = {}
    out = []
    for label, path in resolved:
        if not label:
            label = os.path.basename(path.rstrip("/\\")) or "cache"
        candidate = label
        n = 2
        while candidate in used:
            candidate = "%s_%d" % (label, n)
            n += 1
        used[candidate] = True
        out.append((candidate, path))
    return out


def merge_variants(scans):
    """Union variants across caches; returns ordered identity list and data map."""
    identities = {}
    for _label, entries in scans:
        for key, items in entries.items():
            identities.setdefault(key, None)
    ordered = sorted(identities, key=lambda k: (k[0], k[1]))
    data = {}
    for key in ordered:
        per_cache = {}
        for label, entries in scans:
            per_cache[label] = entries.get(key, [])
        data[key] = per_cache
    return ordered, data


def classify(per_cache, labels):
    """Compare the per-cache set of npubin md5s for one (kernel, IR) variant."""
    statuses = {}
    for label in labels:
        items = per_cache.get(label, [])
        statuses[label] = sorted({e["npubin_md5"] for e in items})
    present = [l for l in labels if statuses[l]]
    if len(present) == len(labels) and len({tuple(statuses[l]) for l in labels}) == 1:
        status = "SAME"
    elif len(present) == len(labels):
        status = "DIFF"
    else:
        status = "PARTIAL"
    return status, statuses


def md5_display(md5s):
    if not md5s:
        return ""
    return ";".join(md5s)


def first_present(per_cache, labels):
    for label in labels:
        items = per_cache.get(label, [])
        if items:
            return items[0]
    return {}


def variant_id(ir_sha, opt_sig=""):
    if opt_sig:
        return "%s-%s" % (ir_sha[:12], opt_sig[:8])
    return ir_sha[:12]


def variant_label(kernel, ir_sha, sem_opts):
    opts = ",".join(x for x in sem_opts if x)
    return "%s@%s[%s]" % (kernel, ir_sha[:12], opts or "-")


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare triton-ascend npubin outputs across cache dirs/wheels.")
    parser.add_argument("caches", nargs="+",
                        help="cache dirs; optional `label=dir` form")
    parser.add_argument("-o", "--out", help="wide comparison CSV")
    parser.add_argument("--long-csv", help="long per-(cache,variant) CSV")
    parser.add_argument("--summary-csv", help="per-kernel summary CSV")
    parser.add_argument("--pairwise-csv", help="per-(baseline,wheel) change CSV")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 if any variant differs anywhere")
    parser.add_argument("--quiet", action="store_true", help="only write files")
    args = parser.parse_args(argv)

    inputs = resolve_inputs(args.caches)
    labels = [label for label, _ in inputs]

    scans = []
    for label, path in inputs:
        entries, stats = scan_cache(path)
        scans.append((label, entries))
        if not args.quiet:
            print("[scan] %-12s npubin=%d variants=%d json=%d no_ir=%d  %s" % (
                label, stats["npubin"], len(entries), stats["json"],
                stats["without_ir"], path))

    ordered, data = merge_variants(scans)

    wide_rows = []
    long_rows = []
    per_kernel = defaultdict(lambda: defaultdict(int))
    status_counts = defaultdict(int)
    diffs = []

    pair_labels = labels[1:]
    pair_counts = {l: defaultdict(int) for l in pair_labels}

    for key in ordered:
        kernel, ir_sha = key
        per_cache = data[key]
        meta = first_present(per_cache, labels)
        _sem_opts = meta.get("sem_opts", ())
        status, statuses = classify(per_cache, labels)
        status_counts[status] += 1
        per_kernel[kernel]["variants"] += 1
        per_kernel[kernel][status] += 1
        size = meta.get("size", "")

        # Cross-wheel pairing is (kernel, normalized IR): option signatures can
        # change between wheels, so each cell shows the set of npubin md5s.
        row = [kernel, ir_sha[:12], size]
        for field in OPTION_FIELDS:
            row.append(meta.get(field, ""))
        for label in labels:
            row.append(md5_display(statuses[label]))
        for label in labels:
            row.append(len(statuses[label]))
        row.append(status)
        wide_rows.append(row)

        if status in ("DIFF", "CONFLICT", "PARTIAL"):
            diffs.append((variant_label(kernel, ir_sha, _sem_opts), status,
                          {l: md5_display(statuses[l]) for l in labels}))

        for label in labels:
            for item in per_cache.get(label, []):
                long_rows.append([label, kernel, variant_id(ir_sha, item.get("opt_sig", "")),
                                  item["npubin_md5"],
                                  item["size"], item["cache_key"], item["rel_dir"],
                                  item["ir_kind"]] + [item.get(f, "") for f in OPTION_FIELDS])

        base_md5s = statuses.get(labels[0], [])
        for label in pair_labels:
            other = statuses.get(label, [])
            if not base_md5s and not other:
                pair_counts[label]["absent"] += 1
            elif not base_md5s:
                pair_counts[label]["only_" + label] += 1
            elif not other:
                pair_counts[label]["only_" + labels[0]] += 1
            elif base_md5s == other:
                pair_counts[label]["same"] += 1
            else:
                pair_counts[label]["changed"] += 1

    wide_header = (["kernel", "variant_id", "size_bytes"]
                   + list(OPTION_FIELDS)
                   + ["%s_md5" % l for l in labels]
                   + ["%s_n" % l for l in labels]
                   + ["status"])
    if args.out:
        write_csv(args.out, wide_header, wide_rows)

    if args.long_csv:
        write_csv(args.long_csv,
                  ["cache", "kernel", "variant_id", "npubin_md5", "size_bytes",
                   "cache_key", "rel_dir", "ir_kind"] + list(OPTION_FIELDS),
                  long_rows)

    summary_rows = []
    for kernel in sorted(per_kernel):
        counts = per_kernel[kernel]
        summary_rows.append([kernel, counts["variants"], counts["SAME"],
                             counts["DIFF"], counts["PARTIAL"], counts["CONFLICT"]])
    if args.summary_csv:
        write_csv(args.summary_csv,
                  ["kernel", "variants", "same", "diff", "partial", "conflict"],
                  summary_rows)

    pair_rows = []
    for label in pair_labels:
        counts = pair_counts[label]
        pair_rows.append([labels[0], label, counts["same"], counts["changed"],
                          counts["only_" + labels[0]], counts["only_" + label],
                          counts["absent"]])
    if args.pairwise_csv:
        write_csv(args.pairwise_csv,
                  ["baseline", "cache", "same", "changed", "only_baseline",
                   "only_cache", "absent"],
                  pair_rows)

    if not args.quiet:
        print("\n== summary ==")
        print("caches     : %s" % ", ".join(labels))
        print("variants   : %d   (identity = kernel + normalized .ttir)" % len(ordered))
        for status in ("SAME", "DIFF", "PARTIAL", "CONFLICT"):
            if status_counts[status]:
                print("%-10s : %d" % (status, status_counts[status]))
        if pair_labels:
            print("\n== pairwise vs %s ==" % labels[0])
            for row in pair_rows:
                print("%-12s same=%-4d changed=%-3d only_%-8s=%-3d only_%-8s=%-3d" % (
                    row[1], row[2], row[3], labels[0], row[4], row[1], row[5]))
        if diffs:
            print("\n== differences (first 30) ==")
            for name, status, by_cache in diffs[:30]:
                detail = "  ".join("%s=%s" % (l, by_cache[l] or "-") for l in labels)
                print("%-10s %s  %s" % (status, name, detail))
            if len(diffs) > 30:
                print("... %d more" % (len(diffs) - 30))
        if args.out:
            print("\nwide table  : %s" % args.out)
        if args.long_csv:
            print("long table  : %s" % args.long_csv)
        if args.summary_csv:
            print("kernel agg  : %s" % args.summary_csv)
        if args.pairwise_csv:
            print("pairwise    : %s" % args.pairwise_csv)

    if args.strict and (status_counts["DIFF"] or status_counts["PARTIAL"]
                        or status_counts["CONFLICT"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
