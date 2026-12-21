#!/usr/bin/env python3
"""Merge npubin change state and measured performance into one CSV table.

Inputs:
  --wheels      wheels.csv produced by run_pr_wheels.sh
                (tag,prs,commit,whl_md5,whl_path)
  --cache-root  directory containing cache_<tag> per wheel
  --perf-root   directory containing <tag>/**/kernel_details.csv
  --out         output CSV (the single combined result table)

Columns:
  order,tag,prs,commit,whl_md5,npubin_group,npubin_vs_baseline,
  npubin_changed_vs_prev,duration_us_mean,duration_us_min,duration_us_max,
  duration_vs_baseline_pct,aiv_vec_ratio,aiv_mte2_ratio,aic_mte2_ratio,samples

npubin identity = (kernel, normalized .ttir); per-wheel value is the md5 set.
Performance is the mean over profiler `Duration(us)` rows of the kernel.
"""

import argparse
import csv
import glob
import os

from npubin_compare import merge_variants, scan_cache


def read_wheels(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            tag = (row.get("tag") or "").strip()
            if not tag:
                continue
            rows.append(row)
    return rows


def load_perf(perf_root, tag):
    pattern = os.path.join(perf_root, tag, "**", "kernel_details.csv")
    files = glob.glob(pattern, recursive=True)
    durations = []
    metrics = {"aiv_vec_ratio": [], "aiv_mte2_ratio": [],
               "aic_mte2_ratio": [], "aic_mac_ratio": []}
    for path in files:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                name = (row.get("Name") or "")
                if name.startswith("acln"):
                    continue
                raw = row.get("Duration(us)")
                if raw is None:
                    continue
                try:
                    durations.append(float(raw.strip()))
                except ValueError:
                    continue
                for col in metrics:
                    raw = row.get(col)
                    if raw is None:
                        continue
                    try:
                        metrics[col].append(float(raw.strip()))
                    except ValueError:
                        pass
    if not durations:
        return None

    def mean(values):
        return sum(values) / len(values) if values else None

    return {
        "duration_us_mean": mean(durations),
        "duration_us_min": min(durations),
        "duration_us_max": max(durations),
        "aiv_vec_ratio": mean(metrics["aiv_vec_ratio"]),
        "aiv_mte2_ratio": mean(metrics["aiv_mte2_ratio"]),
        "aic_mte2_ratio": mean(metrics["aic_mte2_ratio"]),
        "samples": len(durations),
        "files": len(files),
    }


def fmt(value, digits=3):
    if value is None:
        return ""
    if isinstance(value, float):
        return ("%%.%df" % digits) % value
    return str(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", required=True)
    parser.add_argument("--cache-root", required=True)
    parser.add_argument("--perf-root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    wheels = read_wheels(args.wheels)
    labels = [w["tag"] for w in wheels]

    scans = []
    for tag in labels:
        cache = os.path.join(args.cache_root, "cache_" + tag)
        if not os.path.isdir(cache):
            scans.append((tag, {}))
            continue
        entries, _stats = scan_cache(cache)
        scans.append((tag, entries))
    ordered, data = merge_variants(scans)

    # Per-wheel state = tuple of md5 sets over all identities.
    state = {}
    for tag in labels:
        values = []
        for key in ordered:
            items = data[key].get(tag, [])
            values.append(tuple(sorted({e["npubin_md5"] for e in items})))
        state[tag] = tuple(values)

    group_of = {}
    groups = []
    for tag in labels:
        if not ordered:
            st = tuple()
        else:
            st = state[tag]
        if st not in groups:
            groups.append(st)
        group_of[tag] = groups.index(st) + 1

    rows = []
    baseline_perf = None
    prev_tag = None
    for i, w in enumerate(wheels):
        tag = w["tag"]
        cache = os.path.join(args.cache_root, "cache_" + tag)
        has_cache = os.path.isdir(cache)

        if not has_cache:
            vs_baseline = "NO_CACHE"
            changed_prev = ""
        else:
            vs_baseline = "SAME" if group_of[tag] == group_of[labels[0]] else "DIFF"
            if prev_tag is None or not os.path.isdir(
                    os.path.join(args.cache_root, "cache_" + prev_tag)):
                changed_prev = ""
            else:
                changed_prev = sum(
                    1 for a, b in zip(state[prev_tag], state[tag]) if a != b)

        perf = load_perf(args.perf_root, tag)
        if perf:
            if baseline_perf is None and i == 0:
                baseline_perf = perf["duration_us_mean"]
            duration = perf["duration_us_mean"]
            if baseline_perf:
                delta = (duration - baseline_perf) / baseline_perf * 100.0
                delta_text = "%+.2f" % delta
            else:
                delta_text = ""
            rows.append([
                i + 1, tag, w.get("prs", ""), (w.get("commit", "") or "")[:12],
                w.get("whl_md5", ""), group_of[tag], vs_baseline, changed_prev,
                fmt(perf["duration_us_mean"]), fmt(perf["duration_us_min"]),
                fmt(perf["duration_us_max"]), delta_text,
                fmt(perf["aiv_vec_ratio"]), fmt(perf["aiv_mte2_ratio"]),
                fmt(perf["aic_mte2_ratio"]), perf["samples"],
            ])
        else:
            rows.append([
                i + 1, tag, w.get("prs", ""), (w.get("commit", "") or "")[:12],
                w.get("whl_md5", ""), group_of[tag], vs_baseline, changed_prev,
                "", "", "", "", "", "", "", 0,
            ])
        prev_tag = tag

    header = ["order", "tag", "prs", "commit", "whl_md5", "npubin_group",
              "npubin_vs_baseline", "npubin_changed_vs_prev",
              "duration_us_mean", "duration_us_min", "duration_us_max",
              "duration_vs_baseline_pct", "aiv_vec_ratio", "aiv_mte2_ratio",
              "aic_mte2_ratio", "samples"]
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

    # Compact human-readable table on stdout.
    print("| # | tag | PR | npubin | group | duration(us) | vs base |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print("| %s | `%s` | %s | %s | %s | %s | %s%% |" % (
            r[0], r[1], r[2], r[7] if r[7] != "" else r[6],
            r[5], r[8], r[11]))
    print("\ncombined table: %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
