#!/usr/bin/env python3
"""Lint skills for hardcoded residue and contract basics.

Scans a skills root (one directory per skill) or a single skill directory:
  frontmatter  name must match the folder; description must be present.
  hardcode     built-in pattern rules with severity ERROR/WARN/INFO
               (IPv4, emails, credential-like assignments, personal
               /home or C:\\Users paths, absolute /data paths, known
               over-fitted filenames).
  whitespace   trailing whitespace in text files.
  links        relative markdown links must resolve; when scanning a
               skills root, links must also stay inside that root
               (cross-skill links included).

Placeholders such as /home/<user> are allowed. Output: human report plus
optional --out JSON. Exit 0 = no findings at/above threshold, 1 = findings
at/above threshold, 2 = usage/IO error. --strict raises the threshold from
ERROR to WARN. Python 3.8+ standard library only.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

TEXT_SUFFIXES = {".md", ".py", ".sh", ".yaml", ".yml", ".json", ".tsv",
                 ".txt", ".example"}
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache"}

RULES = [
    {"id": "ipv4", "severity": "ERROR",
     "pattern": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
     "message": "IPv4 address"},
    {"id": "email", "severity": "ERROR",
     "pattern": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
     "message": "email / user@host address"},
    {"id": "credential", "severity": "ERROR",
     "pattern": re.compile(
         r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\s*[:=]"),
     "message": "credential-like assignment"},
    {"id": "win-user-path", "severity": "WARN",
     "pattern": re.compile(r"C:(?:\\|/)Users(?:\\|/)[A-Za-z0-9_.-]+"),
     "message": "personal Windows user path"},
    {"id": "home-path", "severity": "WARN",
     "pattern": re.compile(r"/home/(?!<)[A-Za-z0-9_.-]+"),
     "message": "personal /home path (placeholder <user> is allowed)"},
    {"id": "data-path", "severity": "INFO",
     "pattern": re.compile(r"/data/[A-Za-z0-9_./-]+"),
     "message": "absolute /data path; verify it is a documented example"},
    {"id": "fixed-filename", "severity": "WARN",
     "pattern": re.compile(r"\b(run_fun_test\.sh|test_list\.txt)\b"),
     "message": "known over-fitted filename; keep discovery-based"},
]

LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iter_files(root):
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if os.path.splitext(name)[1] not in {".pyc", ".pyo"}:
                yield os.path.join(current, name)


def parse_frontmatter(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    match = re.match(r"\A---\r?\n(.*?)\r?\n---", text, re.S)
    if not match:
        return None
    fields = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip().strip("\"'")
    return fields


def check_frontmatter(skill_dir, findings):
    skill = os.path.basename(os.path.normpath(skill_dir))
    fields = parse_frontmatter(os.path.join(skill_dir, "SKILL.md"))
    if fields is None:
        findings.append({"file": "SKILL.md", "line": 1,
                         "rule": "frontmatter", "severity": "ERROR",
                         "message": "SKILL.md frontmatter missing/unparsable"})
        return
    if fields.get("name") != skill:
        findings.append({"file": "SKILL.md", "line": 1,
                         "rule": "name-mismatch", "severity": "ERROR",
                         "message": "name '%s' != folder '%s'"
                                    % (fields.get("name"), skill)})
    if not fields.get("description"):
        findings.append({"file": "SKILL.md", "line": 1,
                         "rule": "description", "severity": "ERROR",
                         "message": "frontmatter description empty"})


def inside(path, root):
    rel = os.path.relpath(path, root)
    return not rel.startswith("..") and not os.path.isabs(rel)


def check_text_rules(path, findings, contain_root):
    rel = os.path.relpath(path, contain_root if contain_root
                          else os.path.dirname(path)).replace(os.sep, "/")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        findings.append({"file": rel, "line": 0, "rule": "unreadable",
                         "severity": "ERROR", "message": "cannot read file"})
        return
    for idx, line in enumerate(lines, 1):
        if line != line.rstrip():
            findings.append({"file": rel, "line": idx, "rule": "trailing-ws",
                             "severity": "WARN",
                             "message": "trailing whitespace"})
        for rule in RULES:
            if rule["pattern"].search(line):
                findings.append({"file": rel, "line": idx,
                                 "rule": rule["id"],
                                 "severity": rule["severity"],
                                 "message": rule["message"]})
        if os.path.splitext(path)[1] != ".md":
            continue
        for link in LINK_RE.findall(line):
            if "://" in link or link.startswith("#"):
                continue
            raw = link.split("#")[0]
            if not raw:
                continue
            resolved = os.path.normpath(
                os.path.join(os.path.dirname(path), raw))
            if not os.path.isfile(resolved):
                findings.append({"file": rel, "line": idx,
                                 "rule": "broken-link", "severity": "ERROR",
                                 "message": "link target missing: %s" % link})
            elif contain_root and not inside(resolved, contain_root):
                findings.append({"file": rel, "line": idx,
                                 "rule": "link-escape", "severity": "WARN",
                                 "message": "link escapes scanned root: %s"
                                            % link})


def lint_skill(skill_dir, contain_root):
    findings = []
    check_frontmatter(skill_dir, findings)
    for path in iter_files(skill_dir):
        if os.path.splitext(path)[1] in TEXT_SUFFIXES:
            check_text_rules(path, findings, contain_root)
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="skills root or a single skill dir")
    parser.add_argument("--out", help="write JSON report to this path")
    parser.add_argument("--strict", action="store_true",
                        help="WARN findings also cause exit 1")
    parser.add_argument("--rules", action="store_true",
                        help="list built-in rules and exit")
    args = parser.parse_args(argv)
    if args.rules:
        for rule in RULES:
            print("%-14s %-6s %s" % (rule["id"], rule["severity"],
                                      rule["message"]))
        return 0
    target = args.target.rstrip(os.sep)
    if not os.path.isdir(target):
        print("target dir not found: %s" % target, file=sys.stderr)
        return 2
    contain_root = None
    if os.path.isfile(os.path.join(target, "SKILL.md")):
        skill_dirs = [target]
    else:
        contain_root = os.path.abspath(target)
        skill_dirs = sorted(
            os.path.join(target, e) for e in os.listdir(target)
            if os.path.isdir(os.path.join(target, e))
            and e not in SKIP_DIRS)
        if not skill_dirs:
            print("no skill directories under %s" % target, file=sys.stderr)
            return 2
    report = {"generated_at": now_iso(), "target": os.path.abspath(target),
              "skills": []}
    error_total = 0
    warn_total = 0
    for skill_dir in skill_dirs:
        findings = lint_skill(skill_dir, contain_root)
        errors = [f for f in findings if f["severity"] == "ERROR"]
        warns = [f for f in findings if f["severity"] == "WARN"]
        error_total += len(errors)
        warn_total += len(warns)
        report["skills"].append({
            "skill": os.path.basename(os.path.normpath(skill_dir)),
            "errors": len(errors), "warnings": len(warns),
            "findings": findings,
        })
        for f in findings:
            print("%-6s %-32s L%-4s %-14s %s"
                  % (f["severity"], f["file"], f["line"], f["rule"],
                     f["message"]))
    report["summary"] = {"skills": len(skill_dirs), "errors": error_total,
                         "warnings": warn_total}
    print("summary: skills=%d errors=%d warnings=%d"
          % (len(skill_dirs), error_total, warn_total))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("report: %s" % args.out)
    if args.strict:
        return 1 if (error_total + warn_total) else 0
    return 1 if error_total else 0


if __name__ == "__main__":
    raise SystemExit(main())
