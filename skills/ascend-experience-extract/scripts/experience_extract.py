#!/usr/bin/env python3
"""Extract portable optimization experience from local agent memories (stdlib only).

Subcommands:
  scan             --memory-root DIR [--json]
  extract          --memory-root DIR | --session-file FILE
                   [--out candidates.jsonl] [--report FILE] [--min-score N]
                   [--keywords FILE] [--tz-hours N] [--json]
  package          --candidates FILE | --memory-root DIR [--out DIR]
                   [--bank DIR] [--skip-dups] [--json]
  validate-package --package DIR [--json]

Inputs read: Trae session memory JSONL files (session_memory_*.jsonl, one
entry per line with intent/actions/outcome/learned/message_summary_time/
message_id) plus each project's project_memory.md (its Lessons Learned
bullets are listed as manual harvest candidates, not auto-transformed --
those follow ascend-case-bank collection-guide instead).

Pipeline: scan -> domain relevance filter (keyword tiers) -> outcome
classification (failed/effective) -> case schema transform
(source=agent_memory, confidence<=medium, unknowns for missing fields)
-> privacy redaction -> portable package (cases.jsonl + package.json
manifest + wiki_md/<case_id>.md articles + README.md ingestion guide).

Case schema mirrors ascend-case-bank; the authoritative ingest gate stays
`case_bank.py import --dry-run`. Exit 0 ok, 2 usage/IO/validation error.
Python 3.8+ stdlib only.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

SCHEMA_VERSION = 1
SOURCE = "agent_memory"
CONFIDENCES = ("high", "medium", "low")
OUTCOMES = ("failed", "effective")
REQUIRED_KEYS = ("case_id", "symptom", "context", "attempts", "source",
                 "confidence")
CASE_ID_RE = re.compile(r"[A-Za-z0-9_.@-]+")
TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
DEFAULT_TZ_HOURS = 8
MIN_SCORE_DEFAULT = 4

DEFAULT_KEYWORDS = {
    "strong": [
        "npu-ir", "npuir", "npubin", "npbin", "mlir", "ttir", "triton",
        "cann", "ascend", "npu", "aicore", "aiv", "pmu", "cube", "昇腾",
    ],
    "medium": [
        "算子", "优化", "双缓冲", "流水", "断流", "空闲", "精度", "编译",
        "仿真", "基线", "benchmark", "tile", "tiling", "matmul", "softmax",
        "conv", "flash", "wheel", "合入", "性能", "dtype", "溢出", "对齐",
        "npuir", "layout", "寄存器", "同步",
    ],
    "weak": [
        "版本", "环境", "构建", "测试", "提交", "脚本", "文档", "配置",
        "仓库", "manifest",
    ],
}
KEYWORD_WEIGHT = {"strong": 3, "medium": 2, "weak": 1}

FAILURE_RE = re.compile(
    r"失败|未通过|不通过|无效|不生效|报错|错误|异常|不收敛|回归|无法|"
    r"阻塞|超时|崩溃|不匹配|损坏|残留问题|fail(?:ed|ure)?\b|error\b|blocked\b")
SUCCESS_RE = re.compile(
    r"(?<![未不])通过|完成|达标|收益|加速|提升|降低|解决|修复|生效|"
    r"全量通过|测试通过|冒烟|校验通过|通过校验|pass(?:ed)?\b|smoke\b")
PROBLEM_RE = re.compile(
    r"慢|空闲|断流|失败|错误|报错|异常|不支持|缺失|无法|阻塞|超时|"
    r"不收敛|溢出|残留|损坏|下降|未注册|不一致|不通过|不生效|无效|"
    r"不匹配|报异常")
CAUSE_RE = re.compile(r"根因|原因|因为|由于|定位到|发现|在于|导致")
APPLICABILITY_RE = re.compile(
    r"适用|不适用|边界|约束|限制|前提|仅当|条件下")
EVIDENCE_RE = re.compile(
    r"实测|实测通过|基准|benchmark|冒烟|单元测试|全量通过|测试通过|"
    r"耗时|毫秒|秒|加速|收益|提升|profile|profiler|性能数据")
GAIN_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|倍)")
GAIN_CONTEXT_RE = re.compile(r"加速|提升|收益|降低|优化后|空闲率|耗时|延迟")
COMMIT_NEAR_RE = re.compile(
    r"\b(?:commit|提交|哈希|hash)\D{0,24}([0-9a-f]{7,40})\b|"
    r"\b([0-9a-f]{7,40})\D{0,12}(?:commit|提交)\b")
SUMMARY_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})$")
LESSONS_HEADING_RE = re.compile(r"^#+\s*(.{0,40}lessons learned.{0,40})\s*$",
                                re.IGNORECASE)

OPERATOR_PATTERNS = [
    (re.compile(r"flash[ \-_]?attention|fpa\b", re.IGNORECASE),
     "flash_attention"),
    (re.compile(r"\bmatmul\b|\bgemm\b|\bbmm\b|矩阵乘", re.IGNORECASE),
     "matmul"),
    (re.compile(r"\bsoftmax\b", re.IGNORECASE), "softmax"),
    (re.compile(r"\blayernorm\b|\blayer[ _-]?norm\b|\brmsnorm\b|"
                r"\brms[ _-]?norm\b", re.IGNORECASE), "layernorm"),
    (re.compile(r"\bconv|卷积", re.IGNORECASE), "conv"),
    (re.compile(r"\belement[ _-]?wise\b|\belementwise\b", re.IGNORECASE),
     "elementwise"),
    (re.compile(r"\breduction\b|\breduce[ _-]?sum\b|\bcumsum\b|"
                r"\bargmax\b|\bargmin\b", re.IGNORECASE), "reduction"),
    (re.compile(r"\btrans(?:pose)?\b|\bpermute\b|\breshape\b|\bconcat\b|"
                r"\bsplit\b|\bgather\b|\bscatter\b|\bslice\b",
                re.IGNORECASE), "transform"),
    (re.compile(r"\brelu\b|\bgelu\b|\bsigmoid\b|\btanh\b|\bsilu\b",
                re.IGNORECASE), "activation"),
    (re.compile(r"\blstm\b|\bgru\b|\brnn\b", re.IGNORECASE), "rnn"),
    (re.compile(r"\bmoe\b|\bexpert\b", re.IGNORECASE), "moe"),
    (re.compile(r"\battention\b|\bsdpa\b", re.IGNORECASE), "attention"),
    (re.compile(r"\badd\b|\baddmm\b|\bbias[ _-]*add\b", re.IGNORECASE),
     "add"),
]
DTYPE_RE = re.compile(
    r"\b(fp16|float16|bf16|bfloat16|fp32|float32|fp64|float64|fp8|"
    r"int8|uint8|int16|int32|int64)\b", re.IGNORECASE)
SHAPE_RE = re.compile(
    r"\b(\d{2,6})\s*[xX×]\s*(\d{2,6})(?:\s*[xX×]\s*(\d{1,6}))?\b")
VERSION_TAGGED_RE = re.compile(
    r"(?:triton[ \-_]?ascend|triton|cann|torch|driver|firmware)"
    r"[ /_-]{0,3}v?(\d+\.\d+(?:\.\d+){1,2}[0-9a-zA-Z.]{0,6})",
    re.IGNORECASE)
VERSION_GENERIC_RE = re.compile(
    r"\bv?(\d+\.\d+\.\d+(?:\.\d+)?[0-9a-zA-Z.]{0,6})\b")

REDACTION_RULES = [
    ("credential",
     re.compile(r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|"
                r"credential)s?)\b(\s*[\"']?[:=]\s*)([A-Za-z0-9_\-./+=]{6,})"),
     r"\1\2<redacted>", True),
    ("win-user-path",
     re.compile(r"(?i)\b([a-z]):[/\\]users[/\\]([A-Za-z0-9_.-]+)"),
     r"\1:/Users/<user>", False),
    ("mnt-user-path",
     re.compile(r"(?i)(/mnt/[a-z])/users/([A-Za-z0-9_.-]+)"),
     r"\1/Users/<user>", False),
    ("home-path",
     re.compile(r"/home/([A-Za-z0-9_.-]+)"),
     r"/home/<user>", False),
    ("path-slug",
     re.compile(r"(-[a-z])-Users-([A-Za-z0-9_.]{2,})(?=-)"),
     r"\1-Users-<user>", False),
    ("email",
     re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
     "<email>", False),
    ("ipv4",
     re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
                r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"),
     "<ip>", False),
]


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_compact():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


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


def truncate(text, limit=300):
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[:limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def is_session_file(name):
    return name.startswith("session_memory_") and name.endswith(".jsonl")


def find_session_files(memory_root):
    """Yield (project_dir, date_dir, path) for every session memory file."""
    if not os.path.isdir(memory_root):
        return
    projects = os.path.join(memory_root, "projects")
    roots = [projects] if os.path.isdir(projects) else []
    if not roots:
        # Tolerate a project memory dir passed directly as memory-root.
        roots = [memory_root]
    for project in sorted(os.listdir(roots[0])):
        project_dir = os.path.join(roots[0], project)
        if not os.path.isdir(project_dir):
            continue
        for date in sorted(os.listdir(project_dir)):
            date_dir = os.path.join(project_dir, date)
            if not os.path.isdir(date_dir):
                continue
            for name in sorted(os.listdir(date_dir)):
                if is_session_file(name):
                    yield project_dir, date_dir, os.path.join(date_dir, name)


def load_session_entries(path):
    entries = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                entries.append({"_parse_error": True, "_line": number,
                                "_raw": line})
                continue
            if isinstance(value, dict):
                value["_line"] = number
                value["_raw_sha256"] = sha256_bytes(line.encode("utf-8"))
                entries.append(value)
    return entries


def entry_text(entry):
    parts = [entry.get("intent") or ""]
    actions = entry.get("actions")
    if isinstance(actions, list):
        parts.extend(str(item) for item in actions)
    elif actions:
        parts.append(str(actions))
    parts.append(entry.get("outcome") or "")
    learned = entry.get("learned")
    if isinstance(learned, list):
        parts.extend(str(item) for item in learned)
    elif learned:
        parts.append(str(learned))
    return "\n".join(str(part) for part in parts if part)


def entry_strings(entry, key):
    value = entry.get(key)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def keyword_score(text, keywords):
    lowered = text.lower()
    matched = {}
    for tier, words in keywords.items():
        weight = KEYWORD_WEIGHT.get(tier, 1)
        for word in words:
            word_text = str(word).lower()
            if not word_text:
                continue
            if re.fullmatch(r"[a-z0-9-]+", word_text):
                found = re.search(r"(?<![a-z0-9-])" + re.escape(word_text) +
                                  r"(?![a-z0-9-])", lowered) is not None
            else:
                found = word_text in lowered
            if found:
                matched[word_text] = weight
    return sum(matched.values()), sorted(matched)


def load_keywords(path):
    if not path:
        return {tier: list(words) for tier, words in DEFAULT_KEYWORDS.items()}
    with open(path, encoding="utf-8") as handle:
        custom = json.load(handle)
    keywords = {}
    for tier in ("strong", "medium", "weak"):
        words = custom.get(tier)
        if isinstance(words, list) and words:
            keywords[tier] = [str(item) for item in words]
        else:
            keywords[tier] = list(DEFAULT_KEYWORDS.get(tier, []))
    return keywords


# ---------------------------------------------------------------------------
# Schema transform
# ---------------------------------------------------------------------------

def match_first(pattern, strings):
    for value in strings:
        found = pattern.search(value)
        if found:
            return found
    return None


def extract_operator(text):
    for pattern, operator in OPERATOR_PATTERNS:
        if pattern.search(text):
            return operator
    return "general"


def extract_context(text):
    dtype_match = DTYPE_RE.search(text)
    shape_match = SHAPE_RE.search(text)
    version_match = VERSION_TAGGED_RE.search(text)
    if not version_match:
        version_match = VERSION_GENERIC_RE.search(text)
    shape = ""
    if shape_match:
        shape = "x".join(group for group in shape_match.groups()
                         if group is not None)
    return {
        "operator": extract_operator(text),
        "shape": shape,
        "dtype": dtype_match.group(1).lower() if dtype_match else "",
        "version": version_match.group(1) if version_match else "",
    }


def extract_gain(text):
    for match in GAIN_RE.finditer(text):
        window = text[max(0, match.start() - 40):match.start()]
        if GAIN_CONTEXT_RE.search(window):
            return match.group(0)
    return ""


def extract_commit(text):
    match = COMMIT_NEAR_RE.search(text)
    if not match:
        return ""
    return match.group(1) or match.group(2) or ""


def entry_timestamp(entry, tz_hours):
    raw = str(entry.get("message_summary_time") or "")
    match = SUMMARY_TIME_RE.match(raw.strip())
    if not match:
        return ""
    try:
        local = datetime.strptime(match.group(1) + " " + match.group(2),
                                   "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    utc = local - timedelta(hours=tz_hours)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_case_id(entry):
    message_id = str(entry.get("message_id") or "").strip()
    if message_id and CASE_ID_RE.fullmatch(
            "agentmem-" + message_id.lower()):
        return "agentmem-" + message_id.lower()
    digest = entry.get("_raw_sha256") or sha256_bytes(
        entry_text(entry).encode("utf-8"))
    return "agentmem-" + digest[:16]


def classify_entry(entry):
    action_strings = entry_strings(entry, "actions")
    learned_strings = entry_strings(entry, "learned")
    outcome_string = str(entry.get("outcome") or "")
    pool = action_strings + learned_strings + [outcome_string]

    failed_actions = [s for s in action_strings if FAILURE_RE.search(s)]
    failed_learned = [s for s in learned_strings if FAILURE_RE.search(s)]
    success_actions = [s for s in action_strings if SUCCESS_RE.search(s)]
    success_learned = [s for s in learned_strings if SUCCESS_RE.search(s)]

    has_failed = bool(failed_actions or failed_learned or
                      FAILURE_RE.search(outcome_string))
    has_effective = bool(success_actions or success_learned or
                        SUCCESS_RE.search(outcome_string))
    return {
        "actions": action_strings,
        "learned": learned_strings,
        "outcome": outcome_string,
        "pool": pool,
        "failed_actions": failed_actions,
        "failed_learned": failed_learned,
        "success_actions": success_actions,
        "success_learned": success_learned,
        "has_failed": has_failed,
        "has_effective": has_effective,
    }


def transform_entry(entry, source_rel, tz_hours):
    """Map one session memory entry to a candidate case dict.

    Returns (case, meta) where meta carries score/unknowns/review flags;
    returns (None, meta) when the entry yields no usable attempt.
    """
    text = entry_text(entry)
    cls = classify_entry(entry)
    intent = truncate(str(entry.get("intent") or ""), 200)

    attempts = []
    if cls["has_failed"]:
        approach = cls["failed_actions"][0] if cls["failed_actions"] \
            else intent
        why = cls["failed_learned"][0] if cls["failed_learned"] else ""
        attempts.append({"approach": truncate(approach, 300),
                         "outcome": "failed",
                         "why": truncate(why, 300) if why else ""})
    if cls["has_effective"]:
        if cls["success_actions"]:
            approach = max(cls["success_actions"], key=len)
        elif cls["actions"]:
            approach = max(cls["actions"], key=len)
        else:
            approach = intent
        why = cls["success_learned"][0] if cls["success_learned"] else ""
        attempts.append({"approach": truncate(approach, 300),
                         "outcome": "effective",
                         "why": truncate(why, 300) if why else ""})
    if not attempts:
        return None, {"reason": "no_outcome_markers"}

    context = extract_context(text)
    symptom_source = None
    for learned in cls["learned"]:
        if PROBLEM_RE.search(learned):
            symptom_source = learned
            break
    symptom = truncate(symptom_source or intent, 300)

    root_cause = ""
    for learned in cls["learned"]:
        if CAUSE_RE.search(learned):
            root_cause = truncate(learned, 300)
            break
    applicability = ""
    for learned in cls["learned"]:
        if APPLICABILITY_RE.search(learned):
            applicability = truncate(learned, 300)
            break

    case = {
        "case_id": make_case_id(entry),
        "symptom": symptom,
        "context": context,
        "attempts": attempts,
        "source": SOURCE,
        "confidence": "low",
    }
    if root_cause:
        case["root_cause"] = root_cause
    if applicability:
        case["applicability"] = applicability

    if cls["has_effective"]:
        solution = {"ir_change": truncate(attempts[-1]["approach"], 300),
                    "commit": ""}
        commit = extract_commit(text)
        if commit:
            solution["commit"] = commit
        case["solution"] = solution
    gain = extract_gain(text)
    if gain:
        accuracy = "pass" if (EVIDENCE_RE.search(text) and
                               "通过" in text) else ""
        case["validation"] = {"gain": gain, "accuracy": accuracy}

    timestamp = entry_timestamp(entry, tz_hours)
    if timestamp:
        case["timestamp"] = timestamp

    if cls["has_effective"] and EVIDENCE_RE.search(text):
        case["confidence"] = "medium"

    unknowns = []
    if not root_cause:
        unknowns.append("root_cause")
    for field in ("shape", "dtype", "version"):
        if not context[field]:
            unknowns.append("context." + field)
    if context["operator"] == "general":
        unknowns.append("context.operator(general)")
    for field in ("solution", "validation", "applicability"):
        if field not in case:
            unknowns.append(field)
    if unknowns:
        case["unknowns"] = unknowns

    case["provenance"] = {
        "source": SOURCE,
        "source_file": source_rel,
        "message_id": str(entry.get("message_id") or ""),
        "entry_sha256": entry.get("_raw_sha256") or "",
        "extracted_at": utc_now(),
        "extractor": "ascend-experience-extract",
    }
    return case, {}


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------

def redact_text(text, stats):
    for name, pattern, replacement, is_credential in REDACTION_RULES:
        def _sub(match):
            stats[name] = stats.get(name, 0) + 1
            if is_credential:
                stats["credential_found"] = True
            return match.expand(replacement)
        text = pattern.sub(_sub, text)
    return text


def redact_value(value, stats):
    if isinstance(value, str):
        return redact_text(value, stats)
    if isinstance(value, list):
        return [redact_value(item, stats) for item in value]
    if isinstance(value, dict):
        return {key: redact_value(item, stats)
                for key, item in value.items()}
    return value


def redact_case(case):
    stats = {}
    redacted = redact_value(case, stats)
    provenance = dict(redacted.get("provenance") or {})
    provenance["redacted_fields"] = sorted(
        key for key in stats if key != "credential_found")
    if stats.get("credential_found"):
        provenance["review_required"] = True
    redacted["provenance"] = provenance
    review = bool(stats.get("credential_found"))
    return redacted, {"redactions": sum(value for key, value in stats.items()
                                       if key != "credential_found"),
                      "review_required": review}


# ---------------------------------------------------------------------------
# Validation (mirrors ascend-case-bank validate_case for this source)
# ---------------------------------------------------------------------------

def validate_case(case):
    if not isinstance(case, dict):
        return "case must be an object"
    for key in REQUIRED_KEYS:
        if key not in case or case[key] in (None, "", {}):
            return "missing key: %s" % key
    if not isinstance(case["case_id"], str) or not CASE_ID_RE.fullmatch(
            case["case_id"]):
        return "case_id limited to [A-Za-z0-9_.@-]"
    if not isinstance(case["symptom"], str) or not case["symptom"].strip():
        return "symptom must be a non-empty string"
    if case["source"] != SOURCE:
        return "source must be %s" % SOURCE
    if case["confidence"] not in CONFIDENCES:
        return "confidence must be one of %s" % (CONFIDENCES,)
    if case["confidence"] == "high":
        return "agent_memory cases require validation evidence: " \
               "confidence <= medium"
    context = case["context"]
    if not isinstance(context, dict):
        return "context must be an object"
    operator = context.get("operator")
    if not isinstance(operator, str) or not operator.strip():
        return "context.operator (string) is required"
    for field in ("shape", "dtype", "version"):
        if context.get(field) is not None and \
                not isinstance(context[field], str):
            return "context.%s must be a string" % field
    attempts = case["attempts"]
    if not isinstance(attempts, list) or not attempts:
        return "attempts must be a non-empty list"
    for index, attempt in enumerate(attempts):
        if not isinstance(attempt, dict):
            return "attempts[%d] must be an object" % index
        if not str(attempt.get("approach") or "").strip():
            return "attempts[%d].approach is required" % index
        if attempt.get("outcome") not in OUTCOMES:
            return "attempts[%d].outcome must be one of %s" % (
                index, OUTCOMES)
    for key in ("solution", "validation"):
        if case.get(key) is not None and not isinstance(case[key], dict):
            return "%s must be an object" % key
    for key in ("root_cause", "applicability"):
        if case.get(key) is not None and not isinstance(case[key], str):
            return "%s must be a string" % key
    timestamp = case.get("timestamp")
    if timestamp is not None and not TIMESTAMP_RE.match(str(timestamp)):
        return "timestamp must be ISO8601 like 2026-01-01T00:00:00Z"
    return None


def residual_hardcode(text):
    """Post-redaction residue check mirroring skill-lint ERROR rules."""
    problems = []
    if re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text):
        problems.append("ipv4-like residue")
    if re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text):
        problems.append("email residue")
    if re.search(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b"
                 r"\s*[\"']?[:=]\s*(?!<)[A-Za-z0-9]{4,}", text):
        problems.append("credential-like residue")
    if re.search(r"(?i)\b[a-z]:[/\\]users[/\\](?!<)", text):
        problems.append("personal windows path residue")
    if re.search(r"/home/(?!<)", text):
        problems.append("personal home path residue")
    if re.search(r"-[a-z]-Users-[A-Za-z0-9_.-]{3,}", text):
        problems.append("project-path slug residue")
    return problems


def residue_free(case):
    problems = residual_hardcode(json.dumps(case, ensure_ascii=False))
    return problems


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_scan(args):
    root = args.memory_root
    if not root:
        return fail("scan", "--memory-root is required", args.json)
    projects = {}
    total_entries = 0
    for project_dir, date_dir, path in find_session_files(root):
        entries = load_session_entries(path)
        total_entries += len(entries)
        project = os.path.basename(project_dir)
        record = projects.setdefault(project, {
            "session_files": 0, "entries": 0, "project_memory": os.path.isfile(
                os.path.join(project_dir, "project_memory.md"))})
        record["session_files"] += 1
        record["entries"] += len(entries)
    lines = ["memory root: %s" % root,
             "projects: %d" % len(projects),
             "session files: %d" % sum(p["session_files"] for p in
                                       projects.values()),
             "entries: %d" % total_entries]
    return emit("scan", {"memory_root": root, "projects": projects,
                        "total_entries": total_entries},
                args.json, lines)


def iter_project_lessons(memory_root, max_bullets=50):
    """List Lessons Learned bullets as manual harvest candidates.

    Project directory names embed local workspace paths; they are aliased
    to a short hash so packaged reports stay portable.
    """
    projects_root = os.path.join(memory_root, "projects")
    if not os.path.isdir(projects_root):
        return []
    candidates = []
    for project in sorted(os.listdir(projects_root)):
        path = os.path.join(projects_root, project, "project_memory.md")
        if not os.path.isfile(path):
            continue
        alias = "project-" + sha256_bytes(
            project.encode("utf-8"))[:8]
        with open(path, encoding="utf-8") as handle:
            capturing = False
            for line in handle:
                if line.startswith("#"):
                    capturing = bool(LESSONS_HEADING_RE.match(line.strip()))
                    continue
                stripped = line.strip()
                if capturing and stripped.startswith("- ") and \
                        len(candidates) < max_bullets:
                    candidates.append({"project": alias,
                                       "bullet": stripped[2:].strip()})
    return candidates


def collect_candidates(args, keywords, report):
    """Shared extraction core for extract/package commands."""
    sources = []
    if args.session_file:
        sources.append((os.path.dirname(os.path.abspath(
            args.session_file)) or ".", os.path.abspath(args.session_file)))
    elif args.memory_root:
        for project_dir, date_dir, path in find_session_files(
                args.memory_root):
            rel = os.path.join(os.path.basename(date_dir),
                               os.path.basename(path))
            sources.append((rel, path))
    else:
        return None, fail("extract",
                         "provide --memory-root or --session-file",
                         args.json)

    cases = []
    per_entry = []
    for source_rel, path in sources:
        try:
            entries = load_session_entries(path)
        except OSError as error:
            per_entry.append({"file": source_rel,
                              "decision": "skipped",
                              "reason": "read_error: %s" % error})
            continue
        for entry in entries:
            if entry.get("_parse_error"):
                per_entry.append({"file": source_rel,
                                  "decision": "skipped",
                                  "reason": "parse_error line %d" %
                                  entry.get("_line")})
                continue
            text = entry_text(entry)
            score, matched = keyword_score(text, keywords)
            if score < args.min_score:
                per_entry.append({
                    "message_id": str(entry.get("message_id") or ""),
                    "file": source_rel, "score": score,
                    "decision": "skipped", "reason": "low_score"})
                continue
            case, meta = transform_entry(entry, source_rel, args.tz_hours)
            if case is None:
                per_entry.append({
                    "message_id": str(entry.get("message_id") or ""),
                    "file": source_rel, "score": score,
                    "decision": "skipped",
                    "reason": meta.get("reason", "no_case")})
                continue
            case, redaction = redact_case(case)
            problems = residue_free(case)
            if problems:
                per_entry.append({
                    "message_id": case["provenance"].get("message_id"),
                    "file": source_rel, "score": score,
                    "decision": "skipped",
                    "reason": "redaction residue: %s" % "; ".join(problems)})
                continue
            error = validate_case(case)
            if error:
                per_entry.append({
                    "message_id": case["provenance"].get("message_id"),
                    "file": source_rel, "score": score,
                    "decision": "skipped",
                    "reason": "schema: %s" % error})
                continue
            unknowns = case.get("unknowns") or []
            record = {
                "message_id": case["provenance"].get("message_id"),
                "file": source_rel, "score": score,
                "matched_keywords": matched,
                "decision": "extracted",
                "case_id": case["case_id"],
                "confidence": case["confidence"],
                "unknowns": unknowns,
                "redactions": redaction["redactions"],
                "review_required": redaction["review_required"],
            }
            per_entry.append(record)
            cases.append(case)
            report["extracted"] += 1
            if redaction["review_required"]:
                report["review_queue"].append(case["case_id"])
            report["unknowns_entries"] += len(unknowns)
    report["entries"] = len(per_entry)
    report["per_entry"] = per_entry
    return cases, None


def cmd_extract(args):
    keywords = load_keywords(args.keywords)
    report = {"extracted": 0, "entries": 0, "unknowns_entries": 0,
              "review_queue": [], "min_score": args.min_score,
              "tz_hours": args.tz_hours}
    cases, error = collect_candidates(args, keywords, report)
    if error:
        return error
    out_path = args.out or "candidates.jsonl"
    with open(out_path, "w", encoding="utf-8") as handle:
        for case in cases:
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")
    report_path = args.report or os.path.splitext(out_path)[0] + \
        "_report.json"
    lessons = iter_project_lessons(args.memory_root) \
        if args.memory_root else []
    report["project_memory_candidates"] = lessons
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    lines = ["entries scanned: %d" % report["entries"],
             "cases extracted: %d" % len(cases),
             "review queue: %d" % len(report["review_queue"]),
             "candidates file: %s" % out_path,
             "report file: %s" % report_path]
    return emit("extract", {"out": out_path, "report": report_path,
                            "extracted": len(cases),
                            "entries": report["entries"],
                            "review_queue": report["review_queue"],
                            "project_memory_candidates": len(lessons)},
                args.json, lines)


def load_bank_cases(bank):
    cases = []
    directory = os.path.join(bank, "cases") if bank else ""
    if not directory or not os.path.isdir(directory):
        return cases
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name),
                      encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(value, dict):
            cases.append(value)
    return cases


def tokenize(text):
    lowered = str(text or "").lower()
    tokens = set(re.findall(r"[a-z0-9_]+", lowered))
    tokens.update(ch for ch in lowered if "\u4e00" <= ch <= "\u9fff")
    return tokens


def normalized_key(case):
    symptom = re.sub(r"\s+", "", str(case.get("symptom") or ""))
    root_cause = re.sub(r"\s+", "", str(case.get("root_cause") or ""))
    return symptom + "|" + root_cause


def find_duplicates(cases, bank_cases):
    """Exact symptom+root_cause match or symptom token Jaccard >= 0.6."""
    by_key = {}
    for bank_case in bank_cases:
        by_key.setdefault(normalized_key(bank_case),
                          []).append(bank_case.get("case_id"))
    bank_tokens = {str(c.get("case_id")): tokenize(c.get("symptom"))
                   for c in bank_cases}
    dup_of = {}
    for case in cases:
        key = normalized_key(case)
        if by_key.get(key):
            dup_of[case["case_id"]] = by_key[key][0]
            continue
        tokens = tokenize(case.get("symptom"))
        best_id, best_score = "", 0.0
        for case_id, other in bank_tokens.items():
            if not tokens or not other:
                continue
            score = len(tokens & other) / len(tokens | other)
            if score > best_score:
                best_id, best_score = case_id, score
        if best_score >= 0.6:
            dup_of[case["case_id"]] = best_id
    return dup_of


def wiki_article(case):
    context = case.get("context") or {}
    lines = ["# %s: %s" % (case.get("case_id"), case.get("symptom", "")), "",
             "> 来源 agent 记忆提取 | 置信度 %s | operator %s | 提取于 %s" % (
                 case.get("confidence"), context.get("operator") or "general",
                 (case.get("provenance") or {}).get("extracted_at", "")), "",
             "## 症状", "", str(case.get("symptom") or ""), ""]
    lines += ["## 环境上下文", "",
              "| 字段 | 值 |", "|---|---|"]
    for field in ("operator", "shape", "dtype", "version"):
        lines.append("| %s | %s |" % (field, context.get(field) or "-"))
    lines.append("")
    root_cause = case.get("root_cause")
    if root_cause:
        lines += ["## 根因", "", root_cause, ""]
    lines += ["## 尝试与结果", "", "| # | 方案 | 结果 | 说明 |",
              "|---|---|---|---|"]
    for index, attempt in enumerate(case.get("attempts") or [], start=1):
        lines.append("| %d | %s | %s | %s |" % (
            index, attempt.get("approach") or "", attempt.get("outcome") or "",
            attempt.get("why") or ""))
    lines.append("")
    solution = case.get("solution")
    if solution:
        lines += ["## 最终方案", "",
                  "- IR 改动: %s" % (solution.get("ir_change") or "-"),
                  "- commit: %s" % (solution.get("commit") or "-"), ""]
    validation = case.get("validation")
    if validation:
        lines += ["## 验证", "",
                  "- 收益: %s" % (validation.get("gain") or "-"),
                  "- 精度: %s" % (validation.get("accuracy") or "-"), ""]
    applicability = case.get("applicability")
    if applicability:
        lines += ["## 适用范围", "", applicability, ""]
    unknowns = case.get("unknowns")
    if unknowns:
        lines += ["## 未知项", "", ", ".join(unknowns), ""]
    provenance = case.get("provenance") or {}
    lines += ["## 溯源", "",
              "- message_id: %s" % provenance.get("message_id", ""),
              "- 源文件: %s" % provenance.get("source_file", ""),
              "- 条目 sha256: %s" % provenance.get("entry_sha256", ""),
              "- 提取器: %s" % provenance.get("extractor", "")]
    return "\n".join(lines) + "\n"


def package_readme(name, cases, dup_of, review_queue, created_at):
    confidence = {}
    for case in cases:
        confidence[case["confidence"]] = confidence.get(
            case["confidence"], 0) + 1
    lines = ["# 可移植经验包 %s" % name, "",
             "生成时间 %s；来源 agent 记忆提取（source=agent_memory）；"
             "案例 %d 条。" % (created_at, len(cases)), "",
             "置信度分布: %s" % json.dumps(confidence, ensure_ascii=False), "",
             "## 内容", "",
             "- `cases.jsonl` 统一案例 schema（与 ascend-case-bank 一致），"
             "机器可读，可被案例库 `import` 摄取",
             "- `wiki_md/<case_id>.md` 每案例一篇人读文章，"
             "可直接粘贴或 PR 到 wiki/线上知识库",
             "- `extract_report.json` 提取明细、跳过原因与复核队列", "",
             "## 本地案例库导入", "",
             "```bash", "python3 <case_bank.py 路径> import --bank <bank> "
             "--file cases.jsonl --dry-run",
             "python3 <case_bank.py 路径> import --bank <bank> "
             "--file cases.jsonl", "```", "",
             "导入前先对同症状案例跑 `query`/`merge`，避免重复入库。", ""]
    if review_queue:
        lines += ["## 复核队列（含凭据样值，提交线上前必须人工确认）", ""]
        lines += ["- %s" % case_id for case_id in review_queue]
        lines.append("")
    if dup_of:
        lines += ["## 与本地库疑似重复（建议 merge 而非 add）", ""]
        for case_id, bank_id in sorted(dup_of.items()):
            lines.append("- %s -> %s" % (case_id, bank_id))
        lines.append("")
    lines += ["## 线上知识库提交", "",
              "KG 当前只有检索接口；线上扩充走人工通道：",
              "把 `wiki_md/` 文章提交到 wiki 站点（或以 PR 方式入库），"
              "`cases.jsonl` 供知识库维护者批量摄取。", "",
              "提交前完成人工抽检（建议每批 10%）并处理复核队列。"]
    return "\n".join(lines) + "\n"


def cmd_package(args):
    cases = []
    if args.candidates:
        with open(args.candidates, encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except ValueError:
                    return fail("package",
                                "bad JSON on line %d of %s" % (
                                    number, args.candidates), args.json)
                error = validate_case(value)
                if error:
                    return fail("package",
                                "case line %d invalid: %s" % (
                                    number, error), args.json)
                cases.append(value)
    elif args.memory_root:
        keywords = load_keywords(args.keywords)
        report = {"extracted": 0, "entries": 0, "unknowns_entries": 0,
                  "review_queue": [], "min_score": args.min_score,
                  "tz_hours": args.tz_hours}
        cases, error = collect_candidates(args, keywords, report)
        if error:
            return error
        report["project_memory_candidates"] = \
            iter_project_lessons(args.memory_root)
        if not args.report:
            args.report = "extract_report.json"
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    else:
        return fail("package",
                    "provide --candidates or --memory-root", args.json)

    if not cases:
        return fail("package", "no cases to package", args.json)

    bank_cases = load_bank_cases(args.bank) if args.bank else []
    dup_of = find_duplicates(cases, bank_cases) if bank_cases else {}
    total = len(cases)
    if args.skip_dups:
        cases = [case for case in cases
                 if case["case_id"] not in dup_of]

    created_at = utc_now()
    name = "experience_package_" + utc_compact()
    out_dir = args.out or name
    os.makedirs(out_dir, exist_ok=True)
    wiki_dir = os.path.join(out_dir, "wiki_md")
    os.makedirs(wiki_dir, exist_ok=True)

    cases_path = os.path.join(out_dir, "cases.jsonl")
    with open(cases_path, "w", encoding="utf-8") as handle:
        for case in cases:
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")

    report_path = os.path.join(out_dir, "extract_report.json")
    if args.report and os.path.isfile(args.report):
        with open(args.report, encoding="utf-8") as source:
            report_text = source.read()
        if residual_hardcode(report_text):
            # Defensive: drop lessons candidates (may carry local slugs),
            # then re-check; refuse packaging unredactable reports.
            try:
                report_data = json.loads(report_text)
                report_data.pop("project_memory_candidates", None)
                report_text = json.dumps(report_data, ensure_ascii=False,
                                         indent=2) + "\n"
            except ValueError:
                report_text = ""
            if residual_hardcode(report_text):
                return fail("package",
                            "extract report contains unredactable "
                            "residue; re-run extract with redaction",
                            args.json)
        with open(report_path, "w", encoding="utf-8") as target:
            target.write(report_text)
    else:
        with open(report_path, "w", encoding="utf-8") as handle:
            json.dump({"packaged": len(cases), "dup_of": dup_of,
                       "created_at": created_at}, handle, ensure_ascii=False,
                      indent=2)
            handle.write("\n")

    wiki_files = {}
    for case in cases:
        path = os.path.join(wiki_dir, case["case_id"] + ".md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(wiki_article(case))
        wiki_files["wiki_md/%s.md" % case["case_id"]] = \
            sha256_file(path)

    review_queue = [case["case_id"] for case in cases
                    if (case.get("provenance") or {}).get("review_required")]
    readme_path = os.path.join(out_dir, "README.md")
    with open(readme_path, "w", encoding="utf-8") as handle:
        handle.write(package_readme(name, cases, dup_of, review_queue,
                                    created_at))

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "kind": "experience_package",
        "generator": "ascend-experience-extract",
        "created_at": created_at,
        "source": SOURCE,
        "confidence_policy": "agent_memory <= medium",
        "counts": {"packaged": len(cases), "total_candidates": total,
                   "duplicates_flagged": len(dup_of),
                   "skipped_by_flag": total - len(cases)},
        "files": {
            "cases.jsonl": sha256_file(cases_path),
            "extract_report.json": sha256_file(report_path),
            "README.md": sha256_file(readme_path),
        },
        "wiki_md": wiki_files,
        "review_queue": review_queue,
        "dup_of": dup_of,
    }
    manifest_path = os.path.join(out_dir, "package.json")
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    lines = ["package: %s" % out_dir,
             "cases packaged: %d" % len(cases),
             "duplicates flagged: %d" % len(dup_of),
             "review queue: %d" % len(review_queue)]
    return emit("package", {"package": out_dir, "packaged": len(cases),
                            "duplicates_flagged": len(dup_of),
                            "review_queue": review_queue}, args.json, lines)


def cmd_validate_package(args):
    package = args.package
    if not package or not os.path.isdir(package):
        return fail("validate-package", "package dir not found: %s" %
                    package, args.json)
    manifest_path = os.path.join(package, "package.json")
    if not os.path.isfile(manifest_path):
        return fail("validate-package", "package.json missing", args.json)
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    problems = []
    files = dict(manifest.get("files") or {})
    files.update(manifest.get("wiki_md") or {})
    for rel, expected in sorted(files.items()):
        path = os.path.join(package, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            problems.append("missing file: %s" % rel)
            continue
        actual = sha256_file(path)
        if actual != expected:
            problems.append("checksum mismatch: %s" % rel)
    cases_path = os.path.join(package, "cases.jsonl")
    if not os.path.isfile(cases_path):
        problems.append("missing cases.jsonl")
    else:
        with open(cases_path, encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    case = json.loads(line)
                except ValueError:
                    problems.append("bad JSON line %d" % number)
                    continue
                error = validate_case(case)
                if error:
                    problems.append("line %d: %s" % (number, error))
                for problem in residue_free(case):
                    problems.append("line %d: %s" % (number, problem))
    if problems:
        return fail("validate-package", "; ".join(problems[:10]), args.json)
    case_lines = 0
    with open(cases_path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                case_lines += 1
    lines = ["package: %s" % package,
             "files verified: %d" % len(files),
             "cases validated: %d" % case_lines]
    return emit("validate-package", {"package": package,
                                     "files_verified": len(files),
                                     "cases_validated": case_lines},
                args.json, lines)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Extract portable experience from agent memories.")
    parser.add_argument("--json", action="store_true",
                        help="machine readable JSON envelope")
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="inventory memory sources")
    scan.add_argument("--memory-root")
    scan.set_defaults(func=cmd_scan)

    extract = sub.add_parser("extract",
                              help="scan, filter and transform memories")
    extract.add_argument("--memory-root")
    extract.add_argument("--session-file")
    extract.add_argument("--out")
    extract.add_argument("--report")
    extract.add_argument("--min-score", type=int, default=MIN_SCORE_DEFAULT)
    extract.add_argument("--keywords")
    extract.add_argument("--tz-hours", type=int, default=DEFAULT_TZ_HOURS)
    extract.set_defaults(func=cmd_extract)

    package = sub.add_parser("package", help="emit portable package")
    package.add_argument("--memory-root")
    package.add_argument("--candidates")
    package.add_argument("--out")
    package.add_argument("--bank")
    package.add_argument("--skip-dups", action="store_true")
    package.add_argument("--report")
    package.add_argument("--min-score", type=int, default=MIN_SCORE_DEFAULT)
    package.add_argument("--keywords")
    package.add_argument("--tz-hours", type=int, default=DEFAULT_TZ_HOURS)
    package.set_defaults(func=cmd_package)

    validate = sub.add_parser("validate-package", help="verify package")
    validate.add_argument("--package")
    validate.set_defaults(func=cmd_validate_package)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
