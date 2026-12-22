#!/usr/bin/env python3
"""Run a declared step pipeline with a run ledger (white-box harness).

Reads a pipeline JSON: {"workdir": optional, "steps": [{"name", "cmd",
"timeout_s"?, "expect_rc"?, "expect_contains"?, "artifacts"?}]}.
Executes steps sequentially via the shell, records for each step
{name, cmd, rc, wall_seconds, expect_ok, artifacts: [{path, size, sha256}]}
into ledger.json (rewritten after every step, crash-safe). A step fails when
its exit code != expect_rc (default 0), its output lacks expect_contains, or
a declared artifact is missing after the step; execution then stops.
--dry-run prints the plan without executing. Exit 0 = all steps ok, 1 = a
step failed, 2 = usage/IO error. Python 3.8+ standard library only.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pipeline(path):
    with open(path, encoding="utf-8") as f:
        pipeline = json.load(f)
    if not isinstance(pipeline, dict) or not isinstance(
            pipeline.get("steps"), list) or not pipeline["steps"]:
        raise ValueError("pipeline must be an object with non-empty steps")
    for step in pipeline["steps"]:
        if not isinstance(step, dict) or not step.get("cmd"):
            raise ValueError("each step needs at least a 'cmd'")
        step.setdefault("name", "step-%d" % (pipeline["steps"].index(step) + 1))
    return pipeline


def write_ledger(path, ledger):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=2)
        f.write("\n")


def run_pipeline(pipeline, ledger_path, dry_run):
    workdir = pipeline.get("workdir") or os.getcwd()
    ledger = {"generated_at": now_iso(), "workdir": workdir,
              "steps": [], "status": "PLANNED"}
    if dry_run:
        for step in pipeline["steps"]:
            print("DRY  %-18s %s" % (step["name"], step["cmd"]))
            ledger["steps"].append({"name": step["name"], "cmd": step["cmd"],
                                    "status": "DRY"})
        write_ledger(ledger_path, ledger)
        print("dry-run: %d steps planned" % len(ledger["steps"]))
        return 0
    ledger["status"] = "RUNNING"
    write_ledger(ledger_path, ledger)
    for step in pipeline["steps"]:
        cmd = step["cmd"]
        timeout = float(step.get("timeout_s") or 600)
        started = time.monotonic()
        timed_out = False
        output = ""
        rc = None
        try:
            proc = subprocess.run(cmd, shell=True, cwd=workdir,
                                   timeout=timeout, capture_output=True,
                                   text=True)
            rc = proc.returncode
            output = (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            output = (exc.stdout or "") + (exc.stderr or "")
        wall = round(time.monotonic() - started, 3)
        expect_ok = not timed_out
        expect_rc = step.get("expect_rc", 0)
        if expect_ok and rc != expect_rc:
            expect_ok = False
        contains = step.get("expect_contains")
        if contains is not None and contains not in output:
            expect_ok = False
        artifacts = []
        for art in step.get("artifacts", []):
            art_path = os.path.join(workdir, art)
            entry = {"path": art}
            if os.path.isfile(art_path):
                entry["size"] = os.path.getsize(art_path)
                entry["sha256"] = sha256_of(art_path)
            else:
                entry["missing"] = True
                expect_ok = False
            artifacts.append(entry)
        record = {"name": step["name"], "cmd": cmd,
                  "rc": rc, "wall_seconds": wall,
                  "timed_out": timed_out,
                  "expect_ok": expect_ok,
                  "artifacts": artifacts}
        ledger["steps"].append(record)
        write_ledger(ledger_path, ledger)
        status = "OK" if expect_ok else "FAIL"
        print("%-4s %-18s rc=%s wall=%ss" % (status, step["name"], rc, wall))
        if not expect_ok:
            ledger["status"] = "FAIL"
            ledger["failed_step"] = step["name"]
            write_ledger(ledger_path, ledger)
            print("pipeline stopped at step '%s'" % step["name"],
                  file=sys.stderr)
            return 1
    ledger["status"] = "OK"
    write_ledger(ledger_path, ledger)
    print("pipeline OK: %d steps, ledger: %s"
          % (len(ledger["steps"]), ledger_path))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True,
                        help="pipeline JSON (see assets/pipeline.example.json)")
    parser.add_argument("--ledger", default="ir_verify_ledger.json",
                        help="run ledger output path")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        pipeline = load_pipeline(args.pipeline)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return run_pipeline(pipeline, args.ledger, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
