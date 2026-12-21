#!/usr/bin/env python3
"""Concise npubin change report across a sequence of PR wheels.

The input order defines the "process": wheel[0] is the baseline, and for every
following wheel we report how many (kernel, normalized .ttir) identities
changed relative to the previous wheel.

Pairing rules and statuses are the same as npubin_compare.py:
  identity = (kernel name, sha256 of normalized .ttir)
  per-wheel value = set of npubin md5s for that identity

Usage:
  python3 npubin_change_report.py \
      wheel_a=/cache/a wheel_b=/cache/b wheel_c=/cache/c \
      --meta wheels.csv --md report.md --csv report.csv

`--meta` is optional: CSV/TSV with at least `tag` and `prs` (and optionally
`commit`).  Without it the label itself is shown.
"""

import argparse
import csv
import os
import sys

from npubin_compare import classify, md5_display, merge_variants, scan_cache


def load_meta(path):
    meta = {}
    if not path:
        return meta
    with open(path, newline="", encoding="utf-8") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = "\t" if "\t" in sample else ","
        reader = csv.DictReader(f, delimiter=delim)
        for row in reader:
            tag = (row.get("tag") or "").strip()
            if not tag or tag.startswith("#"):
                continue
            meta[tag] = row
    return meta


def groups_for(statuses, labels):
    """Group labels that share the exact same md5 set, keeping input order."""
    groups = []
    for label in labels:
        if not statuses.get(label):
            continue
        key = tuple(statuses[label])
        for group in groups:
            if group["key"] == key:
                group["labels"].append(label)
                break
        else:
            groups.append({"key": key, "labels": [label]})
    return groups


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caches", nargs="+", help="label=cache_dir, in PR order")
    parser.add_argument("--meta", help="CSV/TSV with tag,prs,commit")
    parser.add_argument("--md", help="markdown report output")
    parser.add_argument("--csv", help="concise CSV output")
    parser.add_argument("--title", default="npubin 变化报告")
    parser.add_argument("--test-id", default="")
    args = parser.parse_args(argv)

    scans = []
    labels = []
    for item in args.caches:
        if "=" not in item:
            raise SystemExit("expected label=cache_dir, got: %s" % item)
        label, path = item.split("=", 1)
        labels.append(label)
        entries, _stats = scan_cache(path)
        scans.append((label, entries))

    meta = load_meta(args.meta)
    ordered, data = merge_variants(scans)

    def meta_row(label):
        row = meta.get(label)
        if row is None and label.startswith("wheel_"):
            row = meta.get(label[len("wheel_"):])
        return row or {}

    def pr_of(label):
        return (meta_row(label).get("prs") or "").strip()

    def commit_of(label):
        return (meta_row(label).get("commit") or "").strip()

    # statuses[id] = {label: [md5, ...]}
    per_variant = []
    for key in ordered:
        kernel, ir_sha = key
        status, statuses = classify(data[key], labels)
        per_variant.append({
            "kernel": kernel,
            "ir_sha": ir_sha,
            "status": status,
            "statuses": statuses,
        })

    # Per-step change counts: compare wheel[i] to wheel[i-1].
    steps = []
    for i in range(1, len(labels)):
        prev, cur = labels[i - 1], labels[i]
        changed = 0
        for item in per_variant:
            if item["statuses"].get(prev) != item["statuses"].get(cur):
                changed += 1
        steps.append({"label": cur, "prev": prev, "changed": changed,
                      "total": len(per_variant),
                      "prs": pr_of(cur), "commit": commit_of(cur)})

    changed_steps = [s for s in steps if s["changed"]]

    lines = ["# %s" % args.title, ""]
    if args.test_id:
        lines.append("- 用例: `%s`" % args.test_id)
    lines.append("- wheel 顺序: %s" % " → ".join(labels))
    lines.append("- 身份数 (kernel + normalized `.ttir`): %d" % len(per_variant))
    if changed_steps:
        parts = []
        for s in changed_steps:
            parts.append("%s%s 变化 %d/%d" % (
                ("[%s] " % s["prs"]) if s["prs"] else "",
                s["label"], s["changed"], s["total"]))
        lines.append("- 变化点: " + "；".join(parts))
    else:
        lines.append("- 变化点: 无，所有 wheel 的 npubin 一致")
    lines.append("")

    lines.append("## 变化过程（相邻 wheel 对比）")
    lines.append("")
    lines.append("| 顺序 | wheel | PR | commit | 相对前一 wheel 变化的身份数 |")
    lines.append("|---|---|---|---|---|")
    for i, label in enumerate(labels):
        if i == 0:
            lines.append("| %d | `%s` | %s | %s | 基线 |" % (
                i + 1, label, pr_of(label), commit_of(label)[:8]))
            continue
        s = steps[i - 1]
        lines.append("| %d | `%s` | %s | %s | %d/%d |" % (
            i + 1, label, s["prs"], s["commit"][:8], s["changed"], s["total"]))
    lines.append("")

    lines.append("## 按身份分组（md5 集合相同的 wheel 合并）")
    lines.append("")
    lines.append("| kernel | variant_id | status | 分组 |")
    lines.append("|---|---|---|---|")
    for item in per_variant:
        groups = groups_for(item["statuses"], labels)
        text = " || ".join("[%s]" % ", ".join(g["labels"]) for g in groups)
        if not text:
            text = "-"
        lines.append("| %s | %s | %s | %s |" % (
            item["kernel"], item["ir_sha"][:12], item["status"], text))
    lines.append("")

    report = "\n".join(lines) + "\n"
    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(report)

    csv_rows = []
    for item in per_variant:
        groups = groups_for(item["statuses"], labels)
        group_text = " || ".join(";".join(g["labels"]) for g in groups)
        change_after = ";".join(
            s["label"] for s in steps if s["changed"] and _identity_changed(
                item, s["prev"], s["label"]))
        csv_rows.append([item["kernel"], item["ir_sha"][:12], item["status"],
                         len(groups), group_text, change_after])
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["kernel", "variant_id", "status", "n_groups",
                             "groups", "change_after"])
            writer.writerows(csv_rows)

    print(report, end="")
    return 0


def _identity_changed(item, prev, cur):
    return item["statuses"].get(prev) != item["statuses"].get(cur)


if __name__ == "__main__":
    sys.exit(main())
