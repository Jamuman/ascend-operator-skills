#!/usr/bin/env python3
"""Optimization case bank: L2/L3 knowledge pipeline (stdlib only).

Subcommands:
  init      --bank DIR [--name NAME]
  template  [--out case.json]
  add       --bank DIR --file case.json [--force] [--dry-run] [--json]
  merge     --bank DIR --file case.json [--dry-run] [--json]
  import    --bank DIR --file cases.jsonl [--force] [--dry-run] [--json]
  export    --bank DIR [--out cases.jsonl] [--source S] [--confidence C]
            [--operator O]
  list      --bank DIR [--source S] [--confidence C] [--operator O] [--json]
  show      --bank DIR --case-id ID
  query     --bank DIR --text "words" [--operator O] [--version V]
            [--dtype D] [--shape S] [--source S] [--confidence C]
            [--top-k N] [--intent localize|verify|develop|premerge]
            [--json] [--explain] [--now ISO8601] [--stale-days N]
  backfill  --bank DIR --round-dir DIR [--force] [--dry-run] [--json]
  validate  --bank DIR [--fix] [--json]
  reindex   --bank DIR [--json]

Bank layout: <bank>/bank.json (metadata), <bank>/cases/<case_id>.json,
<bank>/index.json (rebuilt on every write) and <bank>/anti_patterns.json
(failed attempts indexed separately for pre-merge checks). Case schema
mirrors assets/case.template.json; optional governance fields `provenance`
and `unknowns` may be present.

Retrieval is lexical BM25 over field-weighted tokens (ASCII words plus CJK
character bigrams) with structured filters, confidence weighting and
recency decay. Exit 0 ok (including explicit no-match), 2 usage/IO/validation
error. Python 3.8+ stdlib only.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime, timezone

SCHEMA_VERSION = 1
SOURCES = ("expert", "wiki", "loop_archive", "agent_memory")
CONFIDENCES = ("high", "medium", "low")
OUTCOMES = ("failed", "effective")
INTENTS = ("localize", "verify", "develop", "premerge")
REQUIRED_KEYS = ("case_id", "symptom", "context", "attempts", "source",
                 "confidence")
CONFIDENCE_WEIGHT = {"high": 1.0, "medium": 0.85, "low": 0.65}
CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}
SOURCE_RANK = {"loop_archive": 2, "expert": 3, "wiki": 1, "agent_memory": 0}
BM25_K1 = 1.5
BM25_B = 0.75
DEFAULT_STALE_DAYS = 180
STALE_DECAY = 0.9
ROUND_ARTIFACTS = ("verdict.json", "proposal.json", "manifest.json",
                   "localization.md", "ir_verify_ledger.json",
                   "cache_index.json")
TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")
TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
CASE_ID_RE = re.compile(r"[A-Za-z0-9_.@-]+")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def load_json(path):
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def emit(command, payload, as_json, lines, status="ok"):
    if as_json:
        envelope = {"schema_version": SCHEMA_VERSION, "command": command,
                    "status": status}
        envelope.update(payload)
        print(json.dumps(envelope, ensure_ascii=False, indent=2))
    else:
        for line in lines:
            print(line)


def fail(command, message, as_json):
    if as_json:
        emit(command, {"error": message}, True, [], status="error")
    else:
        print("error: %s" % message, file=sys.stderr)
    return 2


def cases_dir(bank):
    return os.path.join(bank, "cases")


def ensure_bank(bank):
    os.makedirs(cases_dir(bank), exist_ok=True)


def case_files(bank):
    directory = cases_dir(bank)
    if not os.path.isdir(directory):
        return []
    return [os.path.join(directory, name)
            for name in sorted(os.listdir(directory))
            if name.endswith(".json")]


def load_cases(bank):
    cases = []
    for path in case_files(bank):
        value = load_json(path)
        if isinstance(value, dict):
            cases.append(value)
    return cases


def read_bank_meta(bank):
    meta = load_json(os.path.join(bank, "bank.json"))
    if not isinstance(meta, dict):
        meta = {"schema_version": SCHEMA_VERSION,
                "name": os.path.basename(os.path.normpath(bank)) or "bank",
                "created_at": utc_now()}
    return meta


def save_bank_meta(bank, meta):
    meta = dict(meta)
    meta["schema_version"] = SCHEMA_VERSION
    meta.setdefault("name", os.path.basename(os.path.normpath(bank))
                    or "bank")
    meta.setdefault("created_at", utc_now())
    meta["updated_at"] = utc_now()
    write_json(os.path.join(bank, "bank.json"), meta)


def validate_case(case):
    if not isinstance(case, dict):
        return "case must be an object"
    for key in REQUIRED_KEYS:
        value = case.get(key)
        if key not in case or value is None or value == "" or value == {}:
            return "missing key: %s" % key
    if not isinstance(case["case_id"], str) or not CASE_ID_RE.fullmatch(
            case["case_id"]):
        return "case_id limited to [A-Za-z0-9_.@-]"
    if not isinstance(case["symptom"], str):
        return "symptom must be a string"
    source = case["source"]
    confidence = case["confidence"]
    if source not in SOURCES:
        return "source must be one of %s" % (SOURCES,)
    if confidence not in CONFIDENCES:
        return "confidence must be one of %s" % (CONFIDENCES,)
    if source in ("wiki", "agent_memory") and confidence == "high":
        return "wiki/agent_memory cases require human sampling: " \
               "confidence <= medium"
    context = case["context"]
    if not isinstance(context, dict):
        return "context must be an object"
    operator = context.get("operator")
    if not isinstance(operator, str) or not operator.strip():
        return "context.operator (string) is required"
    for field in ("shape", "dtype", "version"):
        value = context.get(field)
        if value is not None and not isinstance(value, str):
            return "context.%s must be a string" % field
    attempts = case["attempts"]
    if not isinstance(attempts, list):
        return "attempts must be a list"
    for index, attempt in enumerate(attempts):
        if not isinstance(attempt, dict):
            return "attempts[%d] must be an object" % index
        if not str(attempt.get("approach") or "").strip():
            return "attempts[%d].approach is required" % index
        if attempt.get("outcome") not in OUTCOMES:
            return "attempts[%d].outcome must be one of %s" % (
                index, OUTCOMES)
        if "why" in attempt and attempt["why"] is not None and not isinstance(
                attempt["why"], str):
            return "attempts[%d].why must be a string" % index
    for key in ("solution", "validation"):
        value = case.get(key)
        if value is not None and not isinstance(value, dict):
            return "%s must be an object" % key
    for key in ("root_cause", "applicability"):
        value = case.get(key)
        if value is not None and not isinstance(value, str):
            return "%s must be a string" % key
    timestamp = case.get("timestamp")
    if timestamp is not None and not TIMESTAMP_RE.match(str(timestamp)):
        return "timestamp must be ISO8601 like 2026-01-01T00:00:00Z"
    return None


def case_context(case):
    context = case.get("context")
    return context if isinstance(context, dict) else {}


def case_solution(case):
    solution = case.get("solution")
    return solution if isinstance(solution, dict) else {}


def case_validation(case):
    validation = case.get("validation")
    return validation if isinstance(validation, dict) else {}


def case_attempts(case):
    attempts = case.get("attempts")
    if not isinstance(attempts, list):
        return []
    return [item for item in attempts if isinstance(item, dict)]


def rebuild_anti_patterns(bank, cases=None):
    if cases is None:
        cases = load_cases(bank)
    entries = []
    for case in cases:
        context = case_context(case)
        for attempt in case_attempts(case):
            if attempt.get("outcome") != "failed":
                continue
            entries.append({
                "case_id": case.get("case_id"),
                "approach": str(attempt.get("approach") or ""),
                "why": str(attempt.get("why") or ""),
                "operator": str(context.get("operator") or ""),
                "version": str(context.get("version") or ""),
                "source": case.get("source"),
                "confidence": case.get("confidence"),
            })
    entries.sort(key=lambda item: (str(item.get("case_id") or ""),
                                   str(item.get("approach") or "")))
    write_json(os.path.join(bank, "anti_patterns.json"),
               {"schema_version": SCHEMA_VERSION,
                "generated_at": utc_now(), "count": len(entries),
                "entries": entries})
    return len(entries)


def rebuild_index(bank):
    cases = load_cases(bank)
    rows = []
    stats = {"by_source": {}, "by_confidence": {}, "by_operator": {},
             "failed_attempts": 0}
    for case in cases:
        context = case_context(case)
        rows.append({
            "case_id": case.get("case_id"),
            "symptom": case.get("symptom"),
            "source": case.get("source"),
            "confidence": case.get("confidence"),
            "context": context,
            "timestamp": case.get("timestamp"),
        })
        source = str(case.get("source") or "")
        confidence = str(case.get("confidence") or "")
        stats["by_source"][source] = stats["by_source"].get(source, 0) + 1
        stats["by_confidence"][confidence] = \
            stats["by_confidence"].get(confidence, 0) + 1
        operator = str(context.get("operator") or "")
        stats["by_operator"][operator] = \
            stats["by_operator"].get(operator, 0) + 1
        for attempt in case_attempts(case):
            if attempt.get("outcome") == "failed":
                stats["failed_attempts"] += 1
    rows.sort(key=lambda row: str(row.get("case_id") or ""))
    write_json(os.path.join(bank, "index.json"),
               {"schema_version": SCHEMA_VERSION, "generated_at": utc_now(),
                "count": len(rows), "stats": stats, "cases": rows})
    anti_count = rebuild_anti_patterns(bank, cases)
    return len(rows), anti_count


def store_case(bank, case, force):
    path = os.path.join(cases_dir(bank), case["case_id"] + ".json")
    if os.path.exists(path) and not force:
        return "case_id already exists (use --force to overwrite)"
    write_json(path, case)
    return None


def tokenize(text):
    tokens = []
    for chunk in TOKEN_RE.findall(str(text or "").lower()):
        if "\u4e00" <= chunk[0] <= "\u9fff":
            if len(chunk) == 1:
                tokens.append(chunk)
            else:
                for index in range(len(chunk) - 1):
                    tokens.append(chunk[index:index + 2])
        else:
            tokens.append(chunk)
    return tokens


def unique_tokens(text):
    return list(dict.fromkeys(tokenize(text)))


def case_weighted_terms(case):
    terms = {}

    def add(value, weight):
        for token in tokenize(value):
            terms[token] = terms.get(token, 0.0) + weight

    add(case.get("symptom"), 3.0)
    add(case.get("root_cause"), 2.0)
    add(case.get("applicability"), 1.0)
    add(case_solution(case).get("ir_change"), 1.5)
    add(case_validation(case).get("gain"), 1.0)
    context = case_context(case)
    add(context.get("operator"), 1.0)
    add(context.get("shape"), 1.0)
    add(context.get("dtype"), 0.5)
    for attempt in case_attempts(case):
        add(attempt.get("approach"), 2.0)
        add(attempt.get("why"), 1.0)
    return terms


def bm25_score(query_tokens, terms, doc_len, avg_len, df, doc_count):
    score = 0.0
    explain = {}
    for token in query_tokens:
        tf = terms.get(token, 0.0)
        if tf <= 0:
            continue
        freq = df.get(token, 0)
        idf = math.log(1.0 + (doc_count - freq + 0.5) / (freq + 0.5))
        if avg_len > 0:
            norm = BM25_K1 * (1.0 - BM25_B + BM25_B * doc_len / avg_len)
        else:
            norm = BM25_K1
        contrib = idf * (tf * (BM25_K1 + 1.0)) / (tf + norm)
        score += contrib
        explain[token] = round(contrib, 4)
    return score, explain


def version_matches(case_version, query_version):
    if not query_version:
        return True
    if not case_version:
        return True
    left = str(query_version).split(".")
    right = str(case_version).split(".")
    depth = min(len(left), len(right))
    return left[:depth] == right[:depth]


def parse_timestamp(value):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def recency_weight(case, now, stale_days):
    if now is None or stale_days <= 0:
        return 1.0
    timestamp = parse_timestamp(case.get("timestamp"))
    if timestamp is None:
        return 1.0
    age_days = (now - timestamp).days
    return STALE_DECAY if age_days > stale_days else 1.0


def filter_case(case, args):
    context = case_context(case)
    operator = getattr(args, "operator", None)
    if operator and str(context.get("operator") or "").strip().lower() \
            != operator.strip().lower():
        return False
    if getattr(args, "version", None) and not version_matches(
            context.get("version"), args.version):
        return False
    dtype = getattr(args, "dtype", None)
    if dtype:
        value = str(context.get("dtype") or "").strip()
        if value and value.lower() != dtype.strip().lower():
            return False
    shape = getattr(args, "shape", None)
    if shape:
        value = str(context.get("shape") or "").replace(" ", "").lower()
        if value and value != shape.replace(" ", "").lower():
            return False
    if getattr(args, "source", None) and case.get("source") != args.source:
        return False
    if getattr(args, "confidence", None) \
            and case.get("confidence") != args.confidence:
        return False
    return True


def has_effective_attempt(case):
    return any(attempt.get("approach") and attempt.get("outcome")
               == "effective" for attempt in case_attempts(case))


def intent_allows(case, intent):
    if intent == "verify":
        return has_effective_attempt(case) or bool(
            str(case_solution(case).get("ir_change") or "").strip())
    if intent == "develop":
        solution = case_solution(case)
        return bool(str(solution.get("commit") or "").strip()) or bool(
            str(solution.get("ir_change") or "").strip())
    return True


def load_anti_patterns(bank, cases):
    data = load_json(os.path.join(bank, "anti_patterns.json"))
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        return [entry for entry in data["entries"] if isinstance(entry, dict)]
    entries = []
    for case in cases:
        context = case_context(case)
        for attempt in case_attempts(case):
            if attempt.get("outcome") == "failed":
                entries.append({
                    "case_id": case.get("case_id"),
                    "approach": str(attempt.get("approach") or ""),
                    "why": str(attempt.get("why") or ""),
                    "operator": str(context.get("operator") or ""),
                    "version": str(context.get("version") or ""),
                    "source": case.get("source"),
                    "confidence": case.get("confidence"),
                })
    return entries


def search_anti_patterns(entries, tokens, operator, version, top_k):
    hits = []
    operator_norm = (operator or "").strip().lower()
    for entry in entries:
        if operator_norm and str(entry.get("operator") or "").strip() \
                .lower() != operator_norm:
            continue
        if version and not version_matches(entry.get("version"), version):
            continue
        approach_tokens = set(tokenize(entry.get("approach")))
        why_tokens = set(tokenize(entry.get("why")))
        score = 0.0
        for token in tokens:
            if token in approach_tokens:
                score += 2.0
            if token in why_tokens:
                score += 1.0
        if score <= 0:
            continue
        weight = CONFIDENCE_WEIGHT.get(entry.get("confidence"), 0.85)
        enriched = dict(entry)
        enriched["score"] = round(score * weight, 4)
        hits.append(enriched)
    hits.sort(key=lambda item: (-item["score"],
                                str(item.get("case_id") or ""),
                                str(item.get("approach") or "")))
    return hits[:top_k], len(hits)


def cmd_init(args):
    os.makedirs(cases_dir(args.bank), exist_ok=True)
    meta = read_bank_meta(args.bank)
    if args.name:
        meta["name"] = args.name
    save_bank_meta(args.bank, meta)
    total, anti = rebuild_index(args.bank)
    payload = {"bank": args.bank, "name": meta.get("name"),
               "cases": total, "anti_patterns": anti}
    emit("init", payload, args.json,
         ["initialized bank %s (name=%s, cases=%d, anti_patterns=%d)"
          % (args.bank, meta.get("name"), total, anti)])
    return 0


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
        "timestamp": utc_now(),
    }
    if args.out:
        write_json(args.out, case)
        print("template written: %s" % args.out)
    else:
        sys.stdout.write(json.dumps(case, ensure_ascii=False, indent=2)
                         + "\n")
    return 0


def cmd_add(args):
    case = load_json(args.file)
    if case is None:
        return fail("add", "cannot read JSON file: %s" % args.file, args.json)
    problem = validate_case(case)
    if problem:
        return fail("add", "invalid case (%s): %s" % (args.file, problem),
                    args.json)
    case.setdefault("timestamp", utc_now())
    exists = os.path.exists(
        os.path.join(cases_dir(args.bank), case["case_id"] + ".json"))
    if exists and not args.force:
        return fail("add", "case_id already exists (use --force to overwrite)",
                    args.json)
    if args.dry_run:
        payload = {"valid": True, "case_id": case["case_id"],
                   "exists": exists, "dry_run": True}
        emit("add", payload, args.json,
             ["dry-run: case %s valid (exists=%s), not written"
              % (case["case_id"], exists)])
        return 0
    ensure_bank(args.bank)
    problem = store_case(args.bank, case, True)
    if problem:
        return fail("add", problem, args.json)
    meta = read_bank_meta(args.bank)
    save_bank_meta(args.bank, meta)
    total, anti = rebuild_index(args.bank)
    payload = {"case_id": case["case_id"], "bank_count": total,
               "anti_patterns": anti}
    emit("add", payload, args.json,
         ["stored %s (bank now %d cases, %d anti-patterns)"
          % (case["case_id"], total, anti)])
    return 0


def normalize_text(value):
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def merge_attempts(existing, incoming):
    merged = []
    index = {}
    for attempt in list(existing) + list(incoming):
        if not isinstance(attempt, dict):
            continue
        approach = str(attempt.get("approach") or "").strip()
        if not approach:
            continue
        key = (approach.lower(), attempt.get("outcome"))
        why = str(attempt.get("why") or "")
        if key in index:
            target = merged[index[key]]
            if not str(target.get("why") or "").strip() and why.strip():
                target["why"] = why
            continue
        item = {"approach": approach, "outcome": attempt.get("outcome"),
                "why": why}
        index[key] = len(merged)
        merged.append(item)
    return merged


def merge_cases(existing, incoming):
    merged = dict(existing)
    for key in ("symptom", "root_cause"):
        if not str(merged.get(key) or "").strip() \
                and str(incoming.get(key) or "").strip():
            merged[key] = incoming[key]
    merged["attempts"] = merge_attempts(case_attempts(existing),
                                        case_attempts(incoming))
    solution = dict(case_solution(existing))
    for key, value in case_solution(incoming).items():
        if not str(solution.get(key) or "").strip() and str(value).strip():
            solution[key] = value
    merged["solution"] = solution
    validation = dict(case_validation(existing))
    for key, value in case_validation(incoming).items():
        if not str(validation.get(key) or "").strip() and str(value).strip():
            validation[key] = value
    merged["validation"] = validation
    applicability = str(merged.get("applicability") or "").strip()
    incoming_app = str(incoming.get("applicability") or "").strip()
    if incoming_app and incoming_app not in applicability:
        applicability = (applicability + "; " + incoming_app).strip("; ")
    merged["applicability"] = applicability
    if CONFIDENCE_RANK.get(incoming.get("confidence"), 0) \
            > CONFIDENCE_RANK.get(merged.get("confidence"), 0):
        merged["confidence"] = incoming["confidence"]
    if SOURCE_RANK.get(incoming.get("source"), 0) \
            > SOURCE_RANK.get(merged.get("source"), 0):
        merged["source"] = incoming["source"]
    if isinstance(incoming.get("provenance"), dict):
        provenance = dict(merged.get("provenance") or {})
        if isinstance(provenance.get("artifacts"), dict) \
                and isinstance(incoming["provenance"].get("artifacts"), dict):
            artifacts = dict(provenance["artifacts"])
            artifacts.update(incoming["provenance"]["artifacts"])
            provenance["artifacts"] = artifacts
            provenance.update({k: v for k, v in incoming["provenance"].items()
                               if k != "artifacts"})
        else:
            provenance.update(incoming["provenance"])
        merged["provenance"] = provenance
    if isinstance(incoming.get("unknowns"), list):
        unknowns = list(dict.fromkeys(
            list(merged.get("unknowns") or []) + incoming["unknowns"]))
        merged["unknowns"] = unknowns
    merged["timestamp"] = utc_now()
    return merged


def cmd_merge(args):
    incoming = load_json(args.file)
    if incoming is None:
        return fail("merge", "cannot read JSON file: %s" % args.file,
                    args.json)
    problem = validate_case(incoming)
    if problem:
        return fail("merge", "invalid case (%s): %s" % (args.file, problem),
                    args.json)
    existing = None
    existing_path = os.path.join(cases_dir(args.bank),
                                 incoming["case_id"] + ".json")
    if os.path.isfile(existing_path):
        loaded = load_json(existing_path)
        if isinstance(loaded, dict):
            existing = loaded
    if existing is None:
        symptom = normalize_text(incoming.get("symptom"))
        root_cause = normalize_text(incoming.get("root_cause"))
        if symptom and root_cause:
            for case in load_cases(args.bank):
                if normalize_text(case.get("symptom")) == symptom \
                        and normalize_text(case.get("root_cause")) \
                        == root_cause:
                    existing = case
                    break
    if existing is None:
        result = dict(incoming)
        result.setdefault("timestamp", utc_now())
        action = "added"
        case_id = result["case_id"]
    else:
        result = merge_cases(existing, incoming)
        action = "merged"
        case_id = existing["case_id"]
    if args.dry_run:
        payload = {"action": action, "case_id": case_id, "dry_run": True,
                   "case": result}
        emit("merge", payload, args.json,
             ["dry-run: would %s case %s" % (action, case_id)])
        return 0
    ensure_bank(args.bank)
    problem = store_case(args.bank, result, True)
    if problem:
        return fail("merge", problem, args.json)
    save_bank_meta(args.bank, read_bank_meta(args.bank))
    total, anti = rebuild_index(args.bank)
    payload = {"action": action, "case_id": case_id, "bank_count": total,
               "anti_patterns": anti}
    emit("merge", payload, args.json,
         ["%s %s (bank now %d cases, %d anti-patterns)"
          % (action, case_id, total, anti)])
    return 0


def cmd_import(args):
    if not os.path.isfile(args.file):
        return fail("import", "file not found: %s" % args.file, args.json)
    imported = []
    errors = []
    try:
        with open(args.file, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        return fail("import", str(exc), args.json)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except ValueError as exc:
            errors.append("line %d: invalid JSON (%s)" % (number, exc))
            continue
        problem = validate_case(case)
        if problem:
            errors.append("line %d: %s" % (number, problem))
            continue
        case.setdefault("timestamp", utc_now())
        exists = os.path.exists(
            os.path.join(cases_dir(args.bank), case["case_id"] + ".json"))
        if exists and not args.force:
            errors.append("line %d: case_id already exists: %s"
                          % (number, case["case_id"]))
            continue
        imported.append(case)
    if not args.dry_run and imported:
        ensure_bank(args.bank)
        for case in imported:
            store_case(args.bank, case, True)
        save_bank_meta(args.bank, read_bank_meta(args.bank))
        total, anti = rebuild_index(args.bank)
    else:
        total = len(load_cases(args.bank))
        anti = len(load_anti_patterns(args.bank, load_cases(args.bank)))
    payload = {"imported": len(imported), "failed": len(errors),
               "errors": errors, "bank_count": total,
               "anti_patterns": anti, "dry_run": bool(args.dry_run)}
    lines_out = ["imported %d case(s), failed %d (bank now %d cases)"
                 % (len(imported), len(errors), total)]
    lines_out.extend("  error: " + item for item in errors)
    status = "ok" if not errors else "error"
    emit("import", payload, args.json, lines_out, status=status)
    return 0 if not errors else 2


def cmd_export(args):
    cases = [case for case in load_cases(args.bank)
             if filter_case(case, args)]
    cases.sort(key=lambda case: str(case.get("case_id") or ""))
    lines = [json.dumps(case, ensure_ascii=False) for case in cases]
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            for line in lines:
                handle.write(line + "\n")
        print("exported %d case(s): %s" % (len(cases), args.out))
    else:
        for line in lines:
            print(line)
    return 0


def cmd_list(args):
    index_path = os.path.join(args.bank, "index.json")
    if not os.path.isfile(index_path):
        return fail("list", "bank index missing: %s" % index_path, args.json)
    index = read_json(index_path)
    rows = index.get("cases") if isinstance(index, dict) else None
    if not isinstance(rows, list):
        return fail("list", "bank index is malformed: %s" % index_path,
                    args.json)
    rows = [row for row in rows if isinstance(row, dict)
            and (not args.source or row.get("source") == args.source)
            and (not args.confidence
                 or row.get("confidence") == args.confidence)
            and (not args.operator or str(
                (row.get("context") or {}).get("operator") or "").strip()
                .lower() == args.operator.strip().lower())]
    if args.json:
        payload = {"count": len(rows), "cases": rows,
                   "stats": index.get("stats")}
        emit("list", payload, True, [])
        return 0
    print("case_id           source         conf     symptom")
    for row in rows:
        print("%-16s %-13s %-7s %s" % (row.get("case_id", ""),
                                        row.get("source", ""),
                                        row.get("confidence", ""),
                                        (row.get("symptom") or "")[:48]))
    print("total: %d" % len(rows))
    return 0


def cmd_show(args):
    if not CASE_ID_RE.fullmatch(args.case_id):
        print("error: invalid case_id: %s" % args.case_id, file=sys.stderr)
        return 2
    path = os.path.join(cases_dir(args.bank), args.case_id + ".json")
    if not os.path.isfile(path):
        print("error: case not found: %s" % args.case_id, file=sys.stderr)
        return 2
    sys.stdout.write(json.dumps(read_json(path), ensure_ascii=False,
                                indent=2) + "\n")
    return 0


def cmd_query(args):
    tokens = unique_tokens(args.text)
    if not tokens:
        return fail("query", "no searchable tokens in --text", args.json)
    now = datetime.now(timezone.utc)
    if args.now:
        parsed = parse_timestamp(args.now)
        if parsed is None:
            return fail("query", "invalid ISO8601 --now: %s" % args.now,
                        args.json)
        now = parsed
    if not os.path.isdir(cases_dir(args.bank)):
        return fail("query", "bank not initialized (missing cases dir): %s"
                    % args.bank, args.json)
    cases = load_cases(args.bank)
    warnings = []
    index_path = os.path.join(args.bank, "index.json")
    if not os.path.isfile(index_path):
        warnings.append("index.json missing; run reindex for listing/filtering")
    else:
        index = load_json(index_path)
        indexed = set()
        if isinstance(index, dict) and isinstance(index.get("cases"), list):
            indexed = set(str(row.get("case_id"))
                          for row in index["cases"] if isinstance(row, dict))
        actual = set(str(case.get("case_id")) for case in cases)
        if indexed != actual:
            warnings.append("index.json stale; run reindex to refresh")
    anti_entries = load_anti_patterns(args.bank, cases)

    if args.intent == "premerge":
        hits, matched = search_anti_patterns(anti_entries, tokens,
                                             args.operator, args.version,
                                             args.top_k)
        status = "ok" if hits else "no_match"
        payload = {
            "command": "query",
            "kind": "case_bank_query",
            "queried_at_utc": utc_now(),
            "bank": args.bank,
            "intent": args.intent,
            "request": {"text": args.text, "operator": args.operator,
                        "version": args.version, "top_k": args.top_k},
            "status": status,
            "matched": matched,
            "results": hits,
            "anti_pattern_hits": hits,
            "warnings": warnings,
            "evidence_kind": "local_case_bank_not_local_execution",
        }
        if args.json:
            print(json.dumps({"schema_version": SCHEMA_VERSION,
                              **payload}, ensure_ascii=False, indent=2))
            return 0
        print("[premerge] matched=%d top=%d" % (matched, len(hits)))
        for hit in hits:
            print("[%.2f] %s: %s (%s/%s)"
                  % (hit["score"], hit.get("case_id", ""),
                     hit.get("approach", ""), hit.get("source", ""),
                     hit.get("confidence", "")))
            if hit.get("why"):
                print("      why: %s" % hit["why"])
        for line in warnings:
            print("warning: %s" % line)
        if not hits:
            print("no matching anti-patterns")
        return 0

    eligible = [case for case in cases
                if filter_case(case, args)
                and intent_allows(case, args.intent)]
    weighted = []
    df = {}
    for case in eligible:
        terms = case_weighted_terms(case)
        doc_len = sum(terms.values())
        for token in terms:
            df[token] = df.get(token, 0) + 1
        weighted.append((case, terms, doc_len))
    doc_count = len(weighted)
    avg_len = (sum(item[2] for item in weighted) / doc_count
               if doc_count else 0.0)
    hits = []
    for case, terms, doc_len in weighted:
        raw, explain = bm25_score(tokens, terms, doc_len, avg_len, df,
                                  doc_count)
        if raw <= 0:
            continue
        conf_weight = CONFIDENCE_WEIGHT.get(case.get("confidence"), 0.85)
        rec_weight = recency_weight(case, now, args.stale_days)
        score = raw * conf_weight * rec_weight
        result = dict(case)
        result["score"] = round(score, 4)
        result["score_raw"] = round(raw, 4)
        result["confidence_weight"] = conf_weight
        result["recency_weight"] = rec_weight
        if args.explain:
            result["explain"] = explain
        hits.append((score, case.get("case_id") or "", result))
    hits.sort(key=lambda item: (-item[0], item[1]))
    top = [item[2] for item in hits[:args.top_k]]
    anti_hits, anti_matched = search_anti_patterns(
        anti_entries, tokens, args.operator, args.version,
        min(3, max(1, args.top_k)))
    anti_warnings = ["anti-pattern: %s: %s"
                     % (hit.get("case_id", ""), hit.get("approach", ""))
                     for hit in anti_hits]
    status = "ok" if top else "no_match"
    payload = {
        "command": "query",
        "kind": "case_bank_query",
        "queried_at_utc": utc_now(),
        "bank": args.bank,
        "intent": args.intent,
        "request": {"text": args.text, "operator": args.operator,
                    "version": args.version, "dtype": args.dtype,
                    "shape": args.shape, "source": args.source,
                    "confidence": args.confidence, "top_k": args.top_k},
        "status": status,
        "matched": len(hits),
        "results": top,
        "anti_pattern_hits": anti_hits,
        "warnings": warnings + anti_warnings,
        "evidence_kind": "local_case_bank_not_local_execution",
    }
    if args.json:
        print(json.dumps({"schema_version": SCHEMA_VERSION, **payload},
                         ensure_ascii=False, indent=2))
        return 0
    print("[%s] matched=%d top=%d" % (args.intent, len(hits), len(top)))
    for item in top:
        print("[%.2f] %-18s (%s/%s) %s"
              % (item["score"], item.get("case_id", ""),
                 item.get("source", ""), item.get("confidence", ""),
                 (item.get("symptom") or "")[:60]))
        if args.intent in ("localize", "verify", "develop"):
            if item.get("root_cause"):
                print("      root_cause: %s" % item["root_cause"])
            for attempt in case_attempts(item)[:3]:
                print("      %s: %s (%s)"
                      % ("attempt", attempt.get("approach", ""),
                         attempt.get("outcome", "")))
        if args.intent in ("verify", "develop"):
            solution = case_solution(item)
            if solution.get("ir_change"):
                print("      ir_change: %s" % solution["ir_change"])
            if solution.get("commit"):
                print("      commit: %s" % solution["commit"])
        if args.intent == "localize":
            solution = case_solution(item)
            if solution.get("ir_change"):
                print("      ir_change: %s" % solution["ir_change"])
            validation = case_validation(item)
            if validation.get("gain"):
                print("      gain: %s (accuracy=%s)"
                      % (validation["gain"],
                         validation.get("accuracy", "")))
        if args.explain:
            print("      score=%s raw=%s conf_w=%s recency_w=%s"
                  % (item["score"], item["score_raw"],
                     item["confidence_weight"], item["recency_weight"]))
    for line in anti_warnings:
        print("warning: %s" % line)
    for line in warnings:
        print("warning: %s" % line)
    if not top:
        print("no matching cases")
    return 0


def first_nonempty_line(path):
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped:
                    return stripped.lstrip("#").strip()
    except OSError:
        return ""
    return ""


def verdict_gain(verdict):
    summary = verdict.get("summary") if isinstance(
        verdict.get("summary"), dict) else {}
    parts = []
    if summary:
        parts.append("pass %s/%s" % (summary.get("pass", "?"),
                                     summary.get("compared", "?")))
    threshold = verdict.get("threshold_pct")
    if threshold is not None:
        parts.append("threshold %s%%" % threshold)
    improvements = []
    for item in verdict.get("cases") or []:
        if isinstance(item, dict) and isinstance(
                item.get("improvement_pct"), (int, float)):
            improvements.append(float(item["improvement_pct"]))
    if improvements:
        parts.append("mean improvement %.2f%%"
                     % (sum(improvements) / len(improvements)))
    return "; ".join(parts)


def verdict_accuracy(verdict):
    if "accuracy" not in verdict or verdict.get("accuracy") is None:
        return "untested"
    value = verdict.get("accuracy")
    if isinstance(value, list):
        return "fail" if value else "pass"
    if isinstance(value, str) and value.strip():
        return value.strip()
    return "untested"


def build_backfill_case(round_dir):
    verdict_path = os.path.join(round_dir, "verdict.json")
    if not os.path.isfile(verdict_path):
        return None, "verdict.json not found: backfill gate requires M2 verdict"
    verdict = load_json(verdict_path)
    if not isinstance(verdict, dict):
        return None, "verdict.json is not a valid JSON object"
    proposal = load_json(os.path.join(round_dir, "proposal.json"))
    manifest = load_json(os.path.join(round_dir, "manifest.json"))
    proposal = proposal if isinstance(proposal, dict) else {}
    manifest = manifest if isinstance(manifest, dict) else {}
    root_cause = first_nonempty_line(
        os.path.join(round_dir, "localization.md"))
    cases = verdict.get("cases") if isinstance(verdict.get("cases"),
                                              list) else []
    first_case = ""
    if cases and isinstance(cases[0], dict):
        first_case = str(cases[0].get("case") or "")
    round_name = os.path.basename(os.path.normpath(round_dir))
    source_id = str(manifest.get("case") or first_case or "")
    if source_id:
        raw_id = "%s-%s" % (round_name, source_id)
    else:
        raw_id = round_name
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(raw_id))[:60] or "round"
    timestamp = utc_now()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    case_id = "%s@%s" % (safe_id, stamp)
    summary = verdict.get("summary") if isinstance(
        verdict.get("summary"), dict) else {}
    symptom = str(manifest.get("symptom") or "").strip()
    if not symptom:
        failed_cases = [str(item.get("case") or "")
                        for item in cases
                        if isinstance(item, dict)
                        and item.get("status") == "FAIL"]
        failed_cases = [name for name in failed_cases if name]
        if failed_cases:
            suffix = ", ..." if len(failed_cases) > 3 else ""
            symptom = "perf gap: " + ", ".join(failed_cases[:3]) + suffix
        elif summary:
            symptom = ("perf check: pass %s/%s (threshold %s%%)"
                       % (summary.get("pass", "?"),
                          summary.get("compared", "?"),
                          verdict.get("threshold_pct", "?")))
        else:
            symptom = ("perf delta: compared=%s fail=%s"
                       % (summary.get("compared"), summary.get("fail")))
    attempts = []
    raw_attempts = proposal.get("attempts")
    if isinstance(raw_attempts, list):
        attempts = [item for item in raw_attempts
                    if isinstance(item, dict) and item.get("approach")
                    and item.get("outcome") in OUTCOMES]
    elif proposal.get("approach"):
        outcome = proposal.get("outcome")
        if outcome not in OUTCOMES:
            outcome = "effective"
        attempts = [{"approach": str(proposal["approach"]),
                     "outcome": outcome,
                     "why": str(proposal.get("why") or "")}]
    solution_in = proposal.get("solution") if isinstance(
        proposal.get("solution"), dict) else {}
    ir_change = proposal.get("ir_change") or solution_in.get("ir_change") \
        or ""
    commit = manifest.get("commit") or proposal.get("commit") or ""
    gain = verdict_gain(verdict)
    accuracy = verdict_accuracy(verdict)
    provenance = {"kind": "loop_archive",
                  "round": os.path.basename(os.path.normpath(round_dir)),
                  "verdict": verdict.get("verdict"),
                  "artifacts": {}}
    for name in ROUND_ARTIFACTS:
        path = os.path.join(round_dir, name)
        if os.path.isfile(path):
            provenance["artifacts"][name] = sha256_file(path)
    context_manifest = manifest.get("context") if isinstance(
        manifest.get("context"), dict) else {}
    context = {
        "operator": str(manifest.get("operator")
                        or context_manifest.get("operator") or ""),
        "shape": str(manifest.get("shape")
                     or context_manifest.get("shape") or ""),
        "dtype": str(manifest.get("dtype")
                     or context_manifest.get("dtype") or ""),
        "version": str(manifest.get("version")
                       or context_manifest.get("version") or ""),
    }
    case = {
        "case_id": case_id,
        "symptom": symptom,
        "context": context,
        "root_cause": root_cause,
        "attempts": attempts,
        "solution": {"ir_change": str(ir_change), "commit": str(commit)},
        "validation": {"gain": gain, "accuracy": accuracy},
        "applicability": "",
        "source": "loop_archive",
        "confidence": "high" if verdict.get("verdict") == "PASS"
        else "medium",
        "timestamp": timestamp,
        "provenance": provenance,
    }
    unknowns = []
    if not root_cause:
        unknowns.append("root_cause")
    if not attempts:
        unknowns.append("attempts")
    if not str(ir_change).strip():
        unknowns.append("solution.ir_change")
    if not str(commit).strip():
        unknowns.append("solution.commit")
    if not gain:
        unknowns.append("validation.gain")
    if accuracy not in ("pass", "fail"):
        unknowns.append("validation.accuracy")
    unknowns.append("applicability")
    case["unknowns"] = unknowns
    return case, None


def cmd_backfill(args):
    if not os.path.isdir(args.round_dir):
        return fail("backfill", "round dir not found: %s" % args.round_dir,
                    args.json)
    case, error = build_backfill_case(args.round_dir)
    if error:
        return fail("backfill", error, args.json)
    if args.dry_run:
        payload = {"case_id": case["case_id"], "case": case,
                   "confidence": case["confidence"], "dry_run": True}
        emit("backfill", payload, args.json,
             ["dry-run: would backfill %s (confidence %s)"
              % (case["case_id"], case["confidence"])])
        return 0
    ensure_bank(args.bank)
    problem = store_case(args.bank, case, args.force)
    if problem:
        return fail("backfill", problem, args.json)
    save_bank_meta(args.bank, read_bank_meta(args.bank))
    total, anti = rebuild_index(args.bank)
    payload = {"case_id": case["case_id"], "confidence": case["confidence"],
               "unknowns": case.get("unknowns", []), "bank_count": total,
               "anti_patterns": anti}
    emit("backfill", payload, args.json,
         ["backfilled %s (confidence %s, bank now %d cases, %d anti-patterns)"
          % (case["case_id"], case["confidence"], total, anti)])
    return 0


def cmd_validate(args):
    if not os.path.isdir(cases_dir(args.bank)):
        return fail("validate", "bank not initialized (missing cases dir): %s"
                    % args.bank, args.json)
    errors = []
    warnings = []
    seen = {}
    count = 0
    for path in case_files(args.bank):
        count += 1
        name = os.path.basename(path)
        case = load_json(path)
        if not isinstance(case, dict):
            errors.append("%s: invalid JSON object" % name)
            continue
        problem = validate_case(case)
        if problem:
            errors.append("%s: %s" % (name, problem))
        case_id = str(case.get("case_id") or "")
        if case_id and name != case_id + ".json":
            errors.append("%s: file name does not match case_id %s"
                          % (name, case_id))
        if case_id in seen:
            errors.append("%s: duplicate case_id also in %s"
                          % (name, seen[case_id]))
        else:
            seen[case_id] = name
    index = load_json(os.path.join(args.bank, "index.json"))
    indexed = set()
    if isinstance(index, dict) and isinstance(index.get("cases"), list):
        indexed = set(str(row.get("case_id"))
                      for row in index["cases"] if isinstance(row, dict))
    elif not os.path.isfile(os.path.join(args.bank, "index.json")):
        warnings.append("index.json missing")
    loaded_cases = load_cases(args.bank)
    actual = set(str(case.get("case_id")) for case in loaded_cases)
    if indexed != actual:
        warnings.append("index.json out of sync with cases/")
    anti = load_json(os.path.join(args.bank, "anti_patterns.json"))
    expected_anti = sum(1 for case in loaded_cases
                        for attempt in case_attempts(case)
                        if attempt.get("outcome") == "failed")
    if not isinstance(anti, dict) or anti.get("count") != expected_anti:
        warnings.append("anti_patterns.json missing or out of sync")
    reindexed = False
    if args.fix:
        save_bank_meta(args.bank, read_bank_meta(args.bank))
        rebuild_index(args.bank)
        reindexed = True
        warnings.append("derived indexes rebuilt")
    status = "ok" if not errors else "error"
    payload = {"bank": args.bank, "cases": count,
               "errors": errors, "warnings": warnings,
               "reindexed": reindexed}
    if args.json:
        envelope = {"schema_version": SCHEMA_VERSION, "command": "validate",
                    "status": status}
        envelope.update(payload)
        print(json.dumps(envelope, ensure_ascii=False, indent=2))
    else:
        print("validated %s: cases=%d errors=%d warnings=%d"
              % (args.bank, count, len(errors), len(warnings)))
        for item in errors:
            print("  error: %s" % item)
        for item in warnings:
            print("  warning: %s" % item)
    return 0 if not errors else 2


def cmd_reindex(args):
    if not os.path.isdir(cases_dir(args.bank)):
        return fail("reindex", "bank not initialized (missing cases dir): %s"
                    % args.bank, args.json)
    save_bank_meta(args.bank, read_bank_meta(args.bank))
    total, anti = rebuild_index(args.bank)
    payload = {"bank": args.bank, "cases": total, "anti_patterns": anti}
    emit("reindex", payload, args.json,
         ["reindexed %s: %d cases, %d anti-patterns"
          % (args.bank, total, anti)])
    return 0


def add_json_flag(parser):
    parser.add_argument("--json", action="store_true",
                        help="emit a machine-readable JSON envelope")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("init")
    p.add_argument("--bank", required=True)
    p.add_argument("--name")
    add_json_flag(p)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("template")
    p.add_argument("--out")
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("add")
    p.add_argument("--bank", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    add_json_flag(p)
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("merge")
    p.add_argument("--bank", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--dry-run", action="store_true")
    add_json_flag(p)
    p.set_defaults(func=cmd_merge)

    p = sub.add_parser("import")
    p.add_argument("--bank", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    add_json_flag(p)
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("export")
    p.add_argument("--bank", required=True)
    p.add_argument("--out")
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--confidence", choices=CONFIDENCES)
    p.add_argument("--operator")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("list")
    p.add_argument("--bank", required=True)
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--confidence", choices=CONFIDENCES)
    p.add_argument("--operator")
    add_json_flag(p)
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
    p.add_argument("--dtype")
    p.add_argument("--shape")
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--confidence", choices=CONFIDENCES)
    p.add_argument("--top-k", type=positive_int, default=5)
    p.add_argument("--intent", choices=INTENTS, default="localize")
    p.add_argument("--explain", action="store_true")
    p.add_argument("--now")
    p.add_argument("--stale-days", type=non_negative_int,
                   default=DEFAULT_STALE_DAYS)
    add_json_flag(p)
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("backfill")
    p.add_argument("--bank", required=True)
    p.add_argument("--round-dir", required=True)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    add_json_flag(p)
    p.set_defaults(func=cmd_backfill)

    p = sub.add_parser("validate")
    p.add_argument("--bank", required=True)
    p.add_argument("--fix", action="store_true")
    add_json_flag(p)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("reindex")
    p.add_argument("--bank", required=True)
    add_json_flag(p)
    p.set_defaults(func=cmd_reindex)

    return parser


def positive_int(value):
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def non_negative_int(value):
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        as_json = bool(getattr(args, "json", False))
        return fail(getattr(args, "cmd", "case_bank"), str(exc), as_json)


if __name__ == "__main__":
    raise SystemExit(main())
