#!/usr/bin/env python3
"""Collect IR/binary artifacts from a Triton cache dir into a round archive.

Walks --cache-dir, copies files whose suffix is in --suffixes (default
.mlir,.npubin,.ttir) into <out>/cache/ preserving relative structure, and
writes <out>/cache_index.json with path/size/sha256 for each copied file.
--dry-run lists candidates without copying; --limit caps the file count.
Exit 0 on success (including an empty collection, which still writes an
index with count 0), 2 on usage/IO error. Python 3.8+ stdlib only.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(cache_dir, out_dir, suffixes, limit, dry_run):
    found = []
    for root, _dirs, files in os.walk(cache_dir):
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext in suffixes:
                found.append(os.path.join(root, name))
    found.sort()
    if limit > 0:
        found = found[:limit]
    entries = []
    copied = 0
    for path in found:
        rel = os.path.relpath(path, cache_dir).replace(os.sep, "/")
        entry = {"path": rel, "suffix": os.path.splitext(rel)[1].lower()}
        try:
            entry["size"] = os.path.getsize(path)
        except OSError:
            entry["size"] = None
        if dry_run:
            entries.append(entry)
            continue
        dest = os.path.join(out_dir, "cache", rel.replace("/", os.sep))
        dest_dir = os.path.dirname(dest)
        if not os.path.isdir(dest_dir):
            os.makedirs(dest_dir)
        shutil.copy2(path, dest)
        entry["sha256"] = sha256_of(dest)
        entry["copied_to"] = "cache/" + rel
        entries.append(entry)
        copied += 1
    index = {
        "generated_at": now_iso(),
        "cache_dir": os.path.abspath(cache_dir),
        "count": len(entries),
        "copied": copied,
        "files": entries,
    }
    if not dry_run:
        index_path = os.path.join(out_dir, "cache_index.json")
        with open(index_path, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("collected %d/%d artifacts -> %s (index: %s)"
              % (copied, len(entries), os.path.join(out_dir, "cache"),
                 index_path))
    else:
        print("dry-run: %d candidate artifacts" % len(entries))
        for entry in entries:
            print("  %s (%s bytes)" % (entry["path"], entry["size"]))
    if not entries:
        print("warning: no artifacts matched suffixes %s under %s"
              % (sorted(suffixes), cache_dir), file=sys.stderr)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", required=True,
                        help="TRITON_CACHE_DIR of the finished run")
    parser.add_argument("--out", required=True,
                        help="round directory to place cache/ and index")
    parser.add_argument("--suffixes", default=".mlir,.npubin,.ttir",
                        help="comma-separated file suffixes to collect")
    parser.add_argument("--limit", type=int, default=0,
                        help="cap number of files (0 = no cap)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.cache_dir):
        print("cache dir not found: %s" % args.cache_dir, file=sys.stderr)
        return 2
    suffixes = set(s.strip().lower() for s in args.suffixes.split(",")
                   if s.strip())
    if not suffixes:
        print("no suffixes given", file=sys.stderr)
        return 2
    if not args.dry_run and not os.path.isdir(args.out):
        os.makedirs(args.out)
    return collect(args.cache_dir, args.out, suffixes, args.limit,
                   args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
