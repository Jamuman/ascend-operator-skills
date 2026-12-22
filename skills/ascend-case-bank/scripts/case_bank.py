#!/usr/bin/env python3
"""Optimization case bank: L2/L3 knowledge pipeline (stdlib only).

Subcommands:
  template  [--out case.json]                emit blank case template
  add       --bank DIR --file case.json [--force]   validate and store
  list      --bank DIR [--source S] [--confidence C]
  show      --bank DIR --case-id ID
  query     --bank DIR --text "words" [--operator O] [--version V]
            [--top-k N]
  backfill  --bank DIR --round-dir DIR [--force]

Bank layout: <bank>/cases/<case_id>.json plus <bank>/index.json (rebuilt on
every add). Case schema mirrors assets/case.template.json: case_id,
symptom, context {operator, shape, dtype, version}, root_cause, attempts
[{approach, outcome, why}], solution {ir_change, commit}, validation
{gain, accuracy}, applicability, source (expert|wiki|loop_archive),
confidence (high|medium|low), timestamp.

Backfill assembles a case from round artifacts when present: verdict.json
(validation + auto confidence: PASS -> high, else medium), localization.md
(root_cause from first non-empty line), proposal.json (attempts/solution),
manifest.json (case id and symptom fallback). Query scores substring token
overlap over symptom + root_cause + attempt approaches + applicability,
with optional operator (exact) and version (dot-prefix) filters.
Exit 0 ok, 2 usage/IO/validation error. Python 3.8+ stdlib only.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

SOURCES = ("expert", "wiki", "loop_archive")
CONFIDENCES = ("high", "medium", "low")
REQUIRED_KEYS = ("case_id", "symptom", "context", "attempts", "source",
                 "confidence")


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def validate_case(case):
    if not isinstance(case, dict):
        return "case must be an object"
    for key in REQUIRED_KEYS:
        if not case.get(key):
            return "missing key: %s" % key
    if case["source"] not in SOURCES:
        return "source must be one of %s" % (SOURCES,)
    if case["confidence"] not in CONFIDENCES:
        return "confidence must be one of %s" % (CONFIDENCES,)
    if not isinstance(case.get("context"), dict) \
            or not isinstance(case["context"].get("operator"), str):
        return "context.operator (string) is required"
    if not isinstance(case.get("attempts"), list):
        return "attempts must be a list"
    if re.search(r"[^A-Za-z0-9_.-]", str(case["case_id"])):
        return "case_id limited to [A-Za-z0-9_.-]"
    return None


def bank_cases_dir(bank):
    return os.path.join(bank, "cases")


def rebuild_index(bank):
    cases = []
    for name in sorted(os.listdir(bank_cases_dir(bank))):
        if not name.endswith(".json"):
            continue
        try:
            case = read_json(os.path.join(bank_cases_dir(bank), name))
        except (OSError, ValueError):
            continue
        cases.append({
            "case_id": case.get("case_id"),
            "symptom": case.get("symptom"),
            "source": case.get("source"),
            "confidence": case.get("confidence"),
            "context": case.get("context"),
        })
    write_json(os.path.join(bank, "index.json"),
               {"generated_at": now_iso(), "count": len(cases),
                "cases": cases})
    return len(cases)


def ensure_bank(bank):
    if not os.path.isdir(bank_cases_dir(bank)):
        os.makedirs(bank_cases_dir(bank))


def store_case(bank, case, force):
    path = os.path.join(bank_cases_dir(bank),
                        case["case_id"] + ".json")
    if os.path.exists(path) and not force:
        return "case_id already exists (use --force to overwrite)"
    write_json(path, case)
    return None


def score_tokens(tokens, haystack):
    score = 0
    for token in tokens:
        if len(token) >= 2 and token in haystack:
            score += 1
    return score


def case_haystack(case):
    parts = [case.get("symptom") or "", case.get("root_cause") or "",
             case.get("applicability") or ""]
    for attempt in case.get("attempts", []):
        if isinstance(attempt, dict):
            parts.append(str(attempt.get("approach") or ""))
    return "\n".join(parts)


def version_matches(case_version, query_version):
    if not query_version:
        return True
    if not case_version:
        return True
    left = str(query_version).split(".")
    right = str(case_version).split(".")
    depth = min(len(left), len(right))
    return left[:depth] == right[:depth]


def cmd_template(args):
    case = {
        "case_id": "<unique-id>",
        "symptom": "性能症状，如 Cube 空闲率>60%、流水断流",
        "context": {"operator": "", "shape": "", "dtype": "",
                    "version": ""},
        "root_cause": "根因与证据位置（流水事件/IR 段）",
        "attempts": [{"approach": "", "outcome": "failed|effective",
                      "why": ""}],
        "solution": {"ir_change": "", "commit": ""},
        "validation": {"gain": "", "accuracy": ""},
        "applicability": "适用条件与边界",
        "source": "expert",
        "confidence": "low",
        "timestamp": now_iso(),
    }
    if args.out:
        write_json(args.out, case)
        print("template written: %s" % args.out)
    else:
        sys.stdout.write(json.dumps(case, ensure_ascii=False, indent=2)
                         + "\n")
    return 0


def cmd_add(args):
    try:
        case = read_json(args.file)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    problem = validate_case(case)
    if problem:
        print("invalid case (%s): %s" % (args.file, problem),
              file=sys.stderr)
        return 2
    case.setdefault("timestamp", now_iso())
    ensure_bank(args.bank)
    problem = store_case(args.bank, case, args.force)
    if problem:
        print("error: %s" % problem, file=sys.stderr)
        return 2
    total = rebuild_index(args.bank)
    print("stored %s (bank now %d cases)" % (case["case_id"], total))
    return 0


def cmd_list(args):
    index_path = os.path.join(args.bank, "index.json")
    if not os.path.isfile(index_path):
        print("error: bank index missing: %s" % index_path, file=sys.stderr)
        return 2
    rows = read_json(index_path)["cases"]
    rows = [r for r in rows
            if (not args.source or r.get("source") == args.source)
            and (not args.confidence
                 or r.get("confidence") == args.confidence)]
    print("case_id           source         conf     symptom")
    for row in rows:
        print("%-16s %-13s %-7s %s" % (row.get("case_id", ""),
                                        row.get("source", ""),
                                        row.get("confidence", ""),
                                        (row.get("symptom") or "")[:48]))
    print("total: %d" % len(rows))
    return 0


def cmd_show(args):
    path = os.path.join(bank_cases_dir(args.bank), args.case_id + ".json")
    if not os.path.isfile(path):
        print("error: case not found: %s" % args.case_id, file=sys.stderr)
        return 2
    sys.stdout.write(json.dumps(read_json(path), ensure_ascii=False,
                                indent=2) + "\n")
    return 0


def cmd_query(args):
    index_path = os.path.join(args.bank, "index.json")
    if not os.path.isfile(index_path):
        print("error: bank index missing: %s" % index_path,
              file=sys.stderr)
        return 2
    tokens = [t for t in re.split(r"[^0-9A-Za-z]+", args.text) if t]
    hits = []
    for name in sorted(os.listdir(bank_cases_dir(args.bank))):
        if not name.endswith(".json"):
            continue
        try:
            case = read_json(os.path.join(bank_cases_dir(args.bank), name))
        except (OSError, ValueError):
            continue
        if args.operator and str(
                (case.get("context") or {}).get("operator") or "") \
                != args.operator:
            continue
        if not version_matches(
                (case.get("context") or {}).get("version"), args.version):
            continue
        score = score_tokens(tokens, case_haystack(case).lower())
        if score > 0:
            hits.append((score, case))
    hits.sort(key=lambda pair: (-pair[0], pair[1].get("case_id", "")))
    top = hits[:args.top_k]
    for score, case in top:
        print("[%d] %-16s (%s/%s) %s"
              % (score, case.get("case_id", ""),
                 case.get("source", ""), case.get("confidence", ""),
                 (case.get("symptom") or "")[:60]))
        attempts = case.get("attempts") or []
        for attempt in attempts[:3]:
            if isinstance(attempt, dict) and attempt.get("approach"):
                print("      - %s (%s)"
                      % (attempt.get("approach", ""),
                         attempt.get("outcome", "")))
    if not top:
        print("no matching cases")
    print("matched: %d (top %d shown)" % (len(hits), len(top)))
    return 0


def cmd_backfill(args):
    round_dir = args.round_dir
    verdict = None
    proposal = None
    manifest = None
    root_cause = ""
    paths = {
        "verdict.json": "r",
        "proposal.json": "r",
        "manifest.json": "r",
        "localization.md": "t",
    }
    for name, mode in paths.items():
        path = os.path.join(round_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            if mode == "r":
                value = read_json(path)
                if name == "verdict.json":
                    verdict = value
                elif name == "proposal.json":
                    proposal = value
                else:
                    manifest = value
            else:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            root_cause = line.lstrip("# ").strip()
                            break
        except (OSError, ValueError):
            pass
    summary = (verdict or {}).get("summary", {}) if isinstance(
        verdict, dict) else {}
    first_case = ""
    if isinstance(verdict, dict) and verdict.get("cases"):
        first_case = str(verdict["cases"][0].get("case") or "")
    case_id = (manifest or {}).get("case") or first_case \
        or os.path.basename(os.path.normpath(round_dir))
    symptom = (manifest or {}).get("symptom") \
        or ("perf delta: compared=%s fail=%s"
            % (summary.get("compared"), summary.get("fail")))
    attempts = []
    if isinstance(proposal, dict):
        raw = proposal.get("attempts")
        if isinstance(raw, list):
            attempts = [a for a in raw if isinstance(a, dict)]
        elif proposal.get("approach"):
            attempts = [{"approach": str(proposal["approach"]),
                         "outcome": "effective",
                         "why": ""}]
    case = {
        "case_id": "%s@%s" % (re.sub(r"[^A-Za-z0-9_.-]", "_",
                                      str(case_id))[:60],
                               now_iso()),
        "symptom": str(symptom),
        "context": {"operator": str((manifest or {}).get("operator", "")),
                    "shape": "", "dtype": "",
                    "version": str((manifest or {}).get("version", ""))},
        "root_cause": root_cause,
        "attempts": attempts,
        "solution": {"ir_change": str(((proposal or {})
                                       .get("ir_change", ""))),
                     "commit": str(((manifest or {}).get("commit", "")))},
        "validation": {
            "gain": str(summary.get("compared", "")) + " compared, "
                    + str(summary.get("fail", "")) + " fail",
            "accuracy": str((verdict or {}).get("accuracy", ""))},
        "applicability": "",
        "source": "loop_archive",
        "confidence": "high" if isinstance(verdict, dict)
        and verdict.get("verdict") == "PASS" else "medium",
        "timestamp": now_iso(),
    }
    ensure_bank(args.bank)
    problem = store_case(args.bank, case, args.force)
    if problem:
        print("error: %s" % problem, file=sys.stderr)
        return 2
    total = rebuild_index(args.bank)
    print("backfilled %s (confidence %s, bank now %d)"
          % (case["case_id"], case["confidence"], total))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("template")
    p.add_argument("--out")
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("add")
    p.add_argument("--bank", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list")
    p.add_argument("--bank", required=True)
    p.add_argument("--source")
    p.add_argument("--confidence")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show")
    p.add_argument("--bank", required=True)
    p.add_argument("--case-id", required=True)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("query")
    p.add_argument("--bank", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--operator")
    p.add_argument("--version")
    p.add_argument("--top-k", type=int, default=5)
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("backfill")
    p.add_argument("--bank", required=True)
    p.add_argument("--round-dir", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_backfill)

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
