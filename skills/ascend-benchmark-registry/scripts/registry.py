#!/usr/bin/env python3
"""Benchmark case registry: declarative list of optimization target cases.

Subcommands: init / add / list / show / set-priority / set-baseline /
set-status / export. Store is a JSON file {"cases": [...]}.

Case fields: case_id (required, unique), test_id (pytest node id or case
name), suite (repo/path hint), priority (P0..P3, default P2), threshold_pct
(optional override), baseline ({csv, sha256, captured_at}, optional),
status (candidate|active|done|parked, default candidate), notes.

Python 3.8+ standard library only. Exit 0 on success, 2 on usage/IO error.
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone

STATUSES = ("candidate", "active", "done", "parked")
PRIORITIES = ("P0", "P1", "P2", "P3")


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_store(path):
    with open(path, encoding="utf-8") as f:
        store = json.load(f)
    if not isinstance(store, dict) or not isinstance(store.get("cases"), list):
        raise ValueError("store must be an object with a 'cases' list")
    return store


def save_store(path, store):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)
        f.write("\n")


def find_case(store, case_id):
    for case in store["cases"]:
        if case.get("case_id") == case_id:
            return case
    return None


def require_case(store, case_id):
    case = find_case(store, case_id)
    if case is None:
        raise ValueError("case not found: %s" % case_id)
    return case


def cmd_init(args):
    save_store(args.store, {"cases": []})
    print("initialized %s" % args.store)
    return 0


def cmd_add(args):
    if args.priority not in PRIORITIES:
        raise ValueError("priority must be one of %s" % (PRIORITIES,))
    try:
        store = load_store(args.store)
    except (OSError, ValueError):
        store = {"cases": []}
    if find_case(store, args.case_id) is not None:
        raise ValueError("case_id already exists: %s" % args.case_id)
    entry = {
        "case_id": args.case_id,
        "test_id": args.test_id,
        "priority": args.priority,
        "status": "candidate",
    }
    if args.suite:
        entry["suite"] = args.suite
    if args.threshold is not None:
        entry["threshold_pct"] = args.threshold
    if args.notes:
        entry["notes"] = args.notes
    store["cases"].append(entry)
    store["cases"].sort(key=lambda c: (c.get("priority", "P2"),
                                       c.get("case_id", "")))
    save_store(args.store, store)
    print("added %s (priority %s)" % (args.case_id, args.priority))
    return 0


def cmd_list(args):
    store = load_store(args.store)
    rows = [c for c in store["cases"]
            if (not args.status or c.get("status") == args.status)
            and (not args.priority or c.get("priority") == args.priority)]
    print("case_id           prio status     test_id")
    for c in rows:
        print("%-16s %-4s %-10s %s" % (c.get("case_id", ""),
                                        c.get("priority", ""),
                                        c.get("status", ""),
                                        c.get("test_id", "")))
    print("total: %d" % len(rows))
    return 0


def cmd_show(args):
    store = load_store(args.store)
    case = require_case(store, args.case_id)
    sys.stdout.write(json.dumps(case, ensure_ascii=False, indent=2) + "\n")
    return 0


def cmd_set_priority(args):
    if args.priority not in PRIORITIES:
        raise ValueError("priority must be one of %s" % (PRIORITIES,))
    store = load_store(args.store)
    case = require_case(store, args.case_id)
    case["priority"] = args.priority
    store["cases"].sort(key=lambda c: (c.get("priority", "P2"),
                                       c.get("case_id", "")))
    save_store(args.store, store)
    print("%s priority -> %s" % (args.case_id, args.priority))
    return 0


def cmd_set_baseline(args):
    store = load_store(args.store)
    case = require_case(store, args.case_id)
    case["baseline"] = {
        "csv": args.csv,
        "sha256": sha256_of(args.csv),
        "captured_at": now_iso(),
    }
    if args.threshold is not None:
        case["threshold_pct"] = args.threshold
    save_store(args.store, store)
    print("%s baseline <- %s (sha256 %s)" % (args.case_id, args.csv,
                                              case["baseline"]["sha256"]))
    return 0


def cmd_set_status(args):
    if args.status not in STATUSES:
        raise ValueError("status must be one of %s" % (STATUSES,))
    store = load_store(args.store)
    case = require_case(store, args.case_id)
    case["status"] = args.status
    save_store(args.store, store)
    print("%s status -> %s" % (args.case_id, args.status))
    return 0


def cmd_export(args):
    store = load_store(args.store)
    rows = [c for c in store["cases"]
            if (not args.status or c.get("status") == args.status)
            and (not args.priority or c.get("priority") == args.priority)]
    payload = {"exported_at": now_iso(), "count": len(rows), "cases": rows}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.out and args.out != "-":
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print("exported %d cases -> %s" % (len(rows), args.out))
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("init")
    p.add_argument("--store", required=True)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("add")
    p.add_argument("--store", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--test-id", required=True)
    p.add_argument("--suite")
    p.add_argument("--priority", default="P2")
    p.add_argument("--threshold", type=float)
    p.add_argument("--notes")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list")
    p.add_argument("--store", required=True)
    p.add_argument("--status")
    p.add_argument("--priority")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show")
    p.add_argument("--store", required=True)
    p.add_argument("--case-id", required=True)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("set-priority")
    p.add_argument("--store", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--priority", required=True)
    p.set_defaults(func=cmd_set_priority)

    p = sub.add_parser("set-baseline")
    p.add_argument("--store", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--csv", required=True)
    p.add_argument("--threshold", type=float)
    p.set_defaults(func=cmd_set_baseline)

    p = sub.add_parser("set-status")
    p.add_argument("--store", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--status", required=True)
    p.set_defaults(func=cmd_set_status)

    p = sub.add_parser("export")
    p.add_argument("--store", required=True)
    p.add_argument("--status")
    p.add_argument("--priority")
    p.add_argument("--out", default="-")
    p.set_defaults(func=cmd_export)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
