#!/usr/bin/env python3
"""Validate evidence.json files against the ascend-operator-workflow contract.

Structural gate for the evidence template (assets/templates/evidence.json):
required keys, group fields, and list fields. Python 3.8+ standard library only.

Exit codes: 0 = all files valid; 1 = at least one file failed; 2 = usage error.

In loop-orchestration scenarios every stage's evidence entry must pass this
check before the orchestrator consumes its outputs. Ad-hoc single tasks are
not required to run it.

Usage:
  python scripts/validate_evidence.py evidence1.json [evidence2.json ...]
"""

import json
import sys

REQUIRED_TOP = [
    "template_version", "task", "attempt", "intent", "identity", "scope",
    "outcome", "raw_artifacts", "observations", "inferences", "unknowns",
    "next_decision", "cost",
]
LIST_FIELDS = ["raw_artifacts", "observations", "inferences", "unknowns"]
STRING_FIELDS = ["task", "attempt", "intent", "next_decision"]
GROUP_FIELDS = {
    "identity": ["source_and_input", "effective_options",
                  "tools_and_binary", "runtime_and_launch"],
    "scope": ["hardware_or_simulation", "grid_and_work",
              "measurement_window_and_units"],
    "outcome": ["target_executed", "numerical", "parse", "child_exit",
                "cleanup"],
    "cost": ["wall_seconds", "peak_RAM_bytes",
             "peak_output_bytes_and_metric", "model_calls_or_tokens"],
}


def check(path):
    errors = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        return ["cannot read/parse JSON: %s" % exc]
    if not isinstance(data, dict):
        return ["top-level value must be an object"]
    for key in REQUIRED_TOP:
        if key not in data:
            errors.append("missing key: %s" % key)
    if "template_version" in data and data["template_version"] != 1:
        errors.append("template_version must be 1, got %r"
                      % (data["template_version"],))
    for key in STRING_FIELDS:
        if key in data and not isinstance(data[key], str):
            errors.append("%s must be a string" % key)
    if "task" in data and isinstance(data["task"], str) \
            and not data["task"].strip():
        errors.append("task must be filled in (non-empty)")
    for key in LIST_FIELDS:
        if key in data and not isinstance(data[key], list):
            errors.append("%s must be a list" % key)
    for group, fields in GROUP_FIELDS.items():
        value = data.get(group)
        if value is None:
            continue  # already reported as a missing key
        if not isinstance(value, dict):
            errors.append("%s must be an object" % group)
            continue
        for field in fields:
            if field not in value:
                errors.append("%s.%s missing" % (group, field))
    return errors


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    failed = 0
    for path in argv:
        errors = check(path)
        if errors:
            failed += 1
            print("FAIL %s" % path)
            for err in errors:
                print("  - %s" % err)
        else:
            print("PASS %s" % path)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
