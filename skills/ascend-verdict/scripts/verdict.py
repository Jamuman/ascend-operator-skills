#!/usr/bin/env python3
"""Gate: compare this run's perf CSV against a baseline and emit a verdict.

Subcommands:
  judge    compare --current CSV vs --baseline CSV (or registry) and write
           verdict JSON; exit 0 = PASS, 1 = FAIL, 2 = usage/IO error.
  baseline register a baseline CSV for a case in the registry (with sha256,
           capture date and optional per-case threshold).
  show     print the registry.

Python 3.8+ standard library only. CSV may carry a UTF-8 BOM; adapt column
names via --case-col/--kernel-col/--dur-col (defaults: case, kernel,
duration_us). Keys are the case column value, or "case::kernel" when the
kernel column is present and non-empty; each key's duration is averaged over
its rows. Duration is lower-is-better: improvement_pct = (base - current) /
base * 100 and a key passes when improvement_pct >= threshold_pct (default
5.0). Threshold lookup falls back key -> key's case part -> registry default
-> --threshold. Accuracy gate: --accuracy accepts a JSON file mapping case ->
status string, or a list of {"case": ..., "status": ...}; any status other
than pass/passed/ok forces the verdict to FAIL.
"""

import argparse
import csv
import hashlib
import json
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


def read_avg(path, case_col, kernel_col, dur_col):
    buckets = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            case = (row.get(case_col) or "").strip()
            if not case:
                continue
            key = case
            if kernel_col:
                kernel = (row.get(kernel_col) or "").strip()
                if kernel:
                    key = case + "::" + kernel
            raw = row.get(dur_col)
            if raw is None or str(raw).strip() == "":
                continue
            try:
                value = float(str(raw).strip())
            except ValueError:
                continue
            buckets.setdefault(key, []).append(value)
    return {k: sum(v) / len(v) for k, v in buckets.items()}


def load_registry(path):
    if not path:
        return {"cases": {}}
    with open(path, encoding="utf-8") as f:
        reg = json.load(f)
    if not isinstance(reg, dict) or not isinstance(reg.get("cases", {}), dict):
        raise ValueError("registry must be an object with a 'cases' object")
    reg.setdefault("cases", {})
    return reg


def save_registry(path, reg):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read_accuracy(path):
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    result = {}
    items = []
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, str):
                result[str(key)] = value.strip().lower()
        if isinstance(data.get("cases"), list):
            items = data["cases"]
    elif isinstance(data, list):
        items = data
    for item in items:
        if isinstance(item, dict) and item.get("case") is not None:
            status = str(item.get("status") or item.get("result") or "")
            result[str(item["case"])] = status.strip().lower()
    return result


def load_baselines(reg, fallback_csv, case_col, kernel_col, dur_col):
    csvs = {}
    thresholds = {}
    if isinstance(reg.get("default_csv"), str):
        csvs["*"] = reg["default_csv"]
    if isinstance(reg.get("default_threshold"), (int, float)):
        thresholds["*"] = float(reg["default_threshold"])
    for case, entry in reg.get("cases", {}).items():
        if isinstance(entry, dict):
            if isinstance(entry.get("csv"), str):
                csvs[case] = entry["csv"]
            if isinstance(entry.get("threshold"), (int, float)):
                thresholds[case] = float(entry["threshold"])
    if fallback_csv and "*" not in csvs:
        csvs["*"] = fallback_csv
    base = {}
    for case in sorted(csvs):
        for key, value in read_avg(csvs[case], case_col, kernel_col,
                                   dur_col).items():
            base.setdefault(key, value)
    return base, thresholds


def cmd_judge(args):
    reg = load_registry(args.registry)
    current = read_avg(args.current, args.case_col, args.kernel_col,
                       args.dur_col)
    if not current:
        print("no usable rows in --current CSV", file=sys.stderr)
        return 2
    base, thresholds = load_baselines(reg, args.baseline, args.case_col,
                                      args.kernel_col, args.dur_col)
    accuracy = read_accuracy(args.accuracy)
    rows = []
    notes = []
    pass_count = 0
    fail_count = 0
    no_baseline = 0
    for key in sorted(current):
        value = current[key]
        if key in thresholds:
            threshold = thresholds[key]
        elif key.split("::", 1)[0] in thresholds:
            threshold = thresholds[key.split("::", 1)[0]]
        elif "*" in thresholds:
            threshold = thresholds["*"]
        else:
            threshold = args.threshold
        if key not in base:
            no_baseline += 1
            rows.append({"case": key, "baseline_us": None,
                         "current_us": round(value, 6),
                         "improvement_pct": None,
                         "threshold_pct": threshold,
                         "status": "NO_BASELINE"})
            if args.require_baseline:
                fail_count += 1
                notes.append("no baseline row for %s" % key)
            continue
        b = base[key]
        if b > 0:
            improvement = (b - value) / b * 100.0
        else:
            improvement = 0.0
            notes.append("baseline non-positive for %s" % key)
        ok = improvement >= threshold
        if ok:
            pass_count += 1
        else:
            fail_count += 1
        rows.append({"case": key, "baseline_us": round(b, 6),
                     "current_us": round(value, 6),
                     "improvement_pct": round(improvement, 4),
                     "threshold_pct": threshold,
                     "status": "PASS" if ok else "FAIL"})
    accuracy_fail = [{"case": case, "status": status}
                      for case, status in sorted(accuracy.items())
                      if status not in ("pass", "passed", "ok")]
    verdict = "FAIL" if (fail_count or accuracy_fail) else "PASS"
    out = {
        "generated_at": now_iso(),
        "verdict": verdict,
        "threshold_pct": args.threshold,
        "cases": rows,
        "summary": {"compared": len(rows), "pass": pass_count,
                    "fail": fail_count, "no_baseline": no_baseline},
        "accuracy": accuracy_fail,
        "notes": notes,
    }
    text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if args.out and args.out != "-":
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    print("verdict=%s pass=%d fail=%d no_baseline=%d accuracy_fail=%d"
          % (verdict, pass_count, fail_count, no_baseline, len(accuracy_fail)))
    return 0 if verdict == "PASS" else 1


def cmd_baseline(args):
    reg = load_registry(args.registry)
    entry = {
        "csv": args.csv,
        "sha256": sha256_of(args.csv),
        "captured_at": now_iso(),
    }
    if args.threshold is not None:
        entry["threshold"] = args.threshold
    reg["cases"][args.case] = entry
    save_registry(args.registry, reg)
    print("registered %s <- %s (sha256 %s)" % (args.case, args.csv,
                                               entry["sha256"]))
    return 0


def cmd_show(args):
    reg = load_registry(args.registry)
    sys.stdout.write(json.dumps(reg, ensure_ascii=False, indent=2) + "\n")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("judge")
    p.add_argument("--current", required=True)
    p.add_argument("--baseline")
    p.add_argument("--registry")
    p.add_argument("--threshold", type=float, default=5.0,
                   help="default required improvement percent")
    p.add_argument("--case-col", default="case")
    p.add_argument("--kernel-col", default="kernel")
    p.add_argument("--dur-col", default="duration_us")
    p.add_argument("--accuracy")
    p.add_argument("--require-baseline", action="store_true")
    p.add_argument("--out", default="-")
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("baseline")
    p.add_argument("--registry", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--csv", required=True)
    p.add_argument("--threshold", type=float)
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("show")
    p.add_argument("--registry", required=True)
    p.set_defaults(func=cmd_show)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
