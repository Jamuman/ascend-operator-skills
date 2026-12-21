#!/usr/bin/env python3
"""repo-repro-test: reproducible test runner for arbitrary repositories.

Design goals (derived from the triton-ascend test package):
  * declare environment setup declaratively (env files, vars, setup commands)
  * pull test-code repositories and resolve a case list
  * run pytest / shell cases with per-case timeout, reruns and devices
  * persist a self-contained run directory: manifest snapshot, effective
    environment, versions, repo commits, logs, JUnit XML, summaries and a
    rerun script.

Only the Python standard library is used.  Commands are executed through a
POSIX shell (bash/sh); on Windows install Git Bash or use WSL.

Usage:
  python repro_test.py run      --manifest repro.json [--out DIR] [--only PAT]
  python repro_test.py snapshot --manifest repro.json [--out DIR]
  python repro_test.py rerun    --run-dir DIR [--failed-only]
  python repro_test.py summarize --run-dir DIR
  python repro_test.py show-schema
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as _dt
import hashlib
import json
import os
import platform
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import xml.etree.ElementTree as ET

MODULE_VERSION = "1.0.0"
DEFAULT_FAILURE_PATTERNS = [
    ("Failed to start the device", "device_unavailable"),
    ("out of memory", "out_of_memory"),
    ("Mismatched elements", "accuracy_mismatch"),
    ("ub overflow", "ub_overflow"),
    ("MLIRCompilationError", "compile_error"),
    ("RuntimeError", "runtime_error"),
    ("No such file or directory", "missing_file"),
    ("AssertionError", "assertion_error"),
    ("TypeError", "type_error"),
    ("ValueError", "value_error"),
    ("Aborted", "aborted"),
    ("性能劣化", "performance_regression"),
    ("timed out", "timeout"),
]
SECRET_KEY_RE = re.compile(
    r"(?i)(token|passwd|password|secret|api[_-]?key|access[_-]?key|"
    r"credential|private[_-]?key|auth[_-]?key)"
)
URL_CRED_RE = re.compile(r"(?P<head>[a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]+:)(?P<pw>[^@\s/]+)(?P<tail>@)")


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def log(msg: str, *args) -> None:
    if args:
        msg = msg % args
    print("[repro %s] %s" % (_dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def write_text(path: str, text: str) -> None:
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_json(path: str, obj, private: bool = False) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def read_json(path: str):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_manifest(path: str) -> dict:
    """Load JSON natively; YAML is supported when PyYAML is installed."""
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    if path.lower().endswith((".yaml", ".yml")):
        try:
            import yaml  # type: ignore
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise SystemExit("PyYAML is required for YAML manifests; use JSON instead") from exc
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise SystemExit("manifest root must be an object")
    return data


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def slugify(text: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    return text.strip("_") or "case"


def mask_value(value: str) -> str:
    return URL_CRED_RE.sub(lambda m: m.group("head") + "***" + m.group("tail"), value)


def mask_env(env: dict) -> tuple[dict, list]:
    masked, secret_keys = {}, []
    for key in sorted(env):
        value = env[key]
        if SECRET_KEY_RE.search(key):
            masked[key] = "${MASKED:%s}" % key
            secret_keys.append(key)
        else:
            masked[key] = mask_value(value)
    return masked, secret_keys


def sanitize_url(url: str) -> str:
    return URL_CRED_RE.sub(lambda m: m.group("head") + "***" + m.group("tail"), url)


class _SafeDict(dict):
    def __missing__(self, key):  # leave unknown placeholders untouched
        return "{" + key + "}"


def format_cmd(template: str, values: dict) -> str:
    return template.format_map(_SafeDict({k: str(v) for k, v in values.items()}))


def sh_path(path: str) -> str:
    """Return a path that POSIX shells accept on both Windows and Linux."""
    if os.name == "nt":
        return path.replace("\\", "/")
    return path


def find_shell(preferred: str | None = None) -> str:
    candidate = preferred or os.environ.get("REPRO_SHELL") or "bash"
    path = shutil.which(candidate)
    if path:
        return path
    if candidate != "sh":
        path = shutil.which("sh")
        if path:
            return path
    raise SystemExit(
        "a POSIX shell is required (bash or sh). On Windows install Git Bash or use WSL."
    )


def popen_kwargs_new_group() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# execution context (host or docker container)
# --------------------------------------------------------------------------- #
class ExecContext:
    def __init__(self, manifest: dict):
        self.manifest = manifest
        self.shell = find_shell(manifest.get("shell"))
        self.container = (manifest.get("container") or {}).get("name") or ""
        self.env_cfg = manifest.get("env") or {}
        self.env = dict(os.environ)
        self.secret_keys: list = []
        self.preamble = self._build_preamble()

    # -- shell / container wrapping ----------------------------------------
    def _build_preamble(self) -> str:
        lines = []
        for src in self.env_cfg.get("sources") or []:
            src = os.path.expandvars(os.path.expanduser(str(src)))
            q = shlex.quote(src)
            lines.append("if [ -f %s ]; then . %s; fi" % (q, q))
        for key, value in (self.env_cfg.get("vars") or {}).items():
            lines.append("export %s=%s" % (key, shlex.quote(str(value))))
        return "\n".join(lines)

    def wrap(self, command: str) -> str:
        """Return a shell command string, wrapped for docker when configured."""
        if self.container:
            return "docker exec -i %s bash -c %s" % (
                shlex.quote(self.container),
                shlex.quote(command),
            )
        return command

    def shell_cmd(self, command: str) -> list:
        full = command
        if self.preamble:
            full = self.preamble + "\n" + command
        return [self.shell, "-c", self.wrap(full)]

    # -- subprocess helpers ------------------------------------------------
    def capture(self, command: str, timeout: int = 120, cwd: str | None = None) -> dict:
        started = time.time()
        try:
            proc = subprocess.run(
                self.shell_cmd(command),
                cwd=cwd,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
            return {
                "command": command,
                "rc": proc.returncode,
                "seconds": round(time.time() - started, 3),
                "output": proc.stdout.decode("utf-8", "replace"),
            }
        except subprocess.TimeoutExpired as exc:
            out = exc.output or b""
            if isinstance(out, str):
                out = out.encode()
            return {
                "command": command,
                "rc": 124,
                "seconds": round(time.time() - started, 3),
                "output": out.decode("utf-8", "replace") + "\n[repro] command timed out\n",
            }
        except Exception as exc:  # missing binary, permission, ...
            return {
                "command": command,
                "rc": 127,
                "seconds": round(time.time() - started, 3),
                "output": "[repro] failed to start: %s\n" % exc,
            }

    def capture_split(self, command: str, timeout: int = 120,
                      cwd: str | None = None) -> dict:
        """Run a command keeping stdout and stderr separate (used for env -0)."""
        try:
            proc = subprocess.run(
                self.shell_cmd(command),
                cwd=cwd,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
            )
            return {
                "rc": proc.returncode,
                "stdout": proc.stdout.decode("utf-8", "replace"),
                "stderr": proc.stderr.decode("utf-8", "replace"),
            }
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or b""
            if isinstance(out, str):
                out = out.encode()
            return {"rc": 124, "stdout": out.decode("utf-8", "replace"),
                    "stderr": "[repro] env capture timed out\n"}
        except Exception as exc:
            return {"rc": 127, "stdout": "", "stderr": str(exc)}

    def stream(self, command: str, log_path: str, timeout: int | None,
               cwd: str | None, extra_env: dict | None = None) -> int:
        ensure_dir(os.path.dirname(os.path.abspath(log_path)))
        env = dict(self.env)
        if extra_env:
            env.update({k: str(v) for k, v in extra_env.items()})
        with open(log_path, "ab") as log_fh:
            log_fh.write(("\n===== [repro] %s =====\n" % utc_now()).encode())
            log_fh.write(("$ %s\n" % command).encode())
            log_fh.flush()
            proc = subprocess.Popen(
                self.shell_cmd(command),
                cwd=cwd,
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                **popen_kwargs_new_group(),
            )
            try:
                return proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(proc)
                with open(log_path, "ab") as fh:
                    fh.write(b"\n[repro] TIMEOUT, process tree terminated\n")
                return 124

    # -- environment capture ----------------------------------------------
    def capture_env(self, cwd: str | None = None) -> dict:
        if not self.preamble:
            env = dict(self.env)
        else:
            # Keep source/setup chatter on stderr so stdout is a clean env -0 stream.
            script = "{\n%s\n} 1>&2\nenv -0" % self.preamble
            result = self.capture_split(script, timeout=120, cwd=cwd)
            if result["rc"] != 0 or "\x00" not in result["stdout"]:
                log("[warn] could not capture sourced env, falling back to process env")
                env = dict(self.env)
            else:
                env = {}
                for item in result["stdout"].split("\x00"):
                    if "=" in item:
                        key, value = item.split("=", 1)
                        env[key] = value
        env.update({k: str(v) for k, v in (self.env_cfg.get("vars") or {}).items()})
        # keep the in-memory env usable for later runs (unmasked)
        self.env = env
        masked, self.secret_keys = mask_env(env)
        return masked

    def run_setup(self, run_dir: str, cwd: str | None) -> list:
        records = []
        for idx, command in enumerate(self.env_cfg.get("setup") or [], 1):
            log_path = os.path.join(run_dir, "env", "setup", "%02d.log" % idx)
            log("[setup %d] %s", idx, command)
            rc = self.stream(command, log_path, None, cwd)
            records.append({"command": command, "rc": rc, "log": log_path})
            if rc != 0 and not self.env_cfg.get("setup_continue_on_error", False):
                raise SystemExit("setup command failed (rc=%s): %s" % (rc, command))
        return records


# --------------------------------------------------------------------------- #
# environment + version snapshot
# --------------------------------------------------------------------------- #
def _capture_versions(ctx: ExecContext, run_dir: str, cwd: str | None) -> dict:
    env_dir = ensure_dir(os.path.join(run_dir, "env"))
    python = (ctx.manifest.get("env") or {}).get("python") or sys.executable

    system = {
        "captured_at": utc_now(),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_host": sys.version,
        "python_executable_host": sys.executable,
        "cwd": os.getcwd(),
        "argv": sys.argv,
        "module_version": MODULE_VERSION,
        "container": ctx.container or None,
    }
    write_json(os.path.join(env_dir, "system.json"), system)

    result = ctx.capture("%s -c %s" % (shlex.quote(python),
                                       shlex.quote("import sys,platform;print(sys.version);"
                                                   "print(sys.executable);"
                                                   "print(platform.platform())")),
                         timeout=120, cwd=cwd)
    write_text(os.path.join(env_dir, "python.txt"), result["output"])

    packages = {}
    freeze = ctx.capture("%s -m pip freeze" % shlex.quote(python), timeout=300, cwd=cwd)
    write_text(os.path.join(env_dir, "pip-freeze.txt"), freeze["output"])
    for line in freeze["output"].splitlines():
        line = line.strip()
        if "==" in line and not line.startswith("-"):
            name, version = line.split("==", 1)
            packages[name] = version
    pip_list = ctx.capture("%s -m pip list" % shlex.quote(python), timeout=300, cwd=cwd)
    write_text(os.path.join(env_dir, "pip-list.txt"), pip_list["output"])

    command_outputs = {}
    for idx, command in enumerate((ctx.manifest.get("env") or {}).get("capture_commands") or [], 1):
        name = "%02d_%s" % (idx, slugify(command)[:60])
        res = ctx.capture(command, timeout=300, cwd=cwd)
        path = os.path.join(env_dir, "commands", name + ".txt")
        write_text(path, "command: %s\nrc: %s\n\n%s" % (command, res["rc"], res["output"]))
        command_outputs[command] = {"rc": res["rc"], "file": os.path.relpath(path, run_dir)}

    versions = {
        "captured_at": utc_now(),
        "python": {
            "configured": python,
            "probe": result["output"].strip().splitlines()[:3],
        },
        "packages": packages,
        "capture_commands": command_outputs,
    }
    write_json(os.path.join(env_dir, "versions.json"), versions)
    return versions


def _write_env_files(ctx: ExecContext, run_dir: str, masked_env: dict) -> None:
    env_dir = ensure_dir(os.path.join(run_dir, "env"))
    store_raw = bool((ctx.manifest.get("env") or {}).get("store_raw", False))
    write_json(os.path.join(env_dir, "env.json"), masked_env)
    if store_raw:
        write_json(os.path.join(env_dir, "env.raw.json"), dict(ctx.env), private=True)
        log("[env] raw environment stored in env.raw.json (contains secrets, mode 600)")
    write_text(
        os.path.join(env_dir, "secret-keys.txt"),
        "\n".join(ctx.secret_keys) + ("\n" if ctx.secret_keys else ""),
    )

    lines = [
        "#!/usr/bin/env bash",
        "# Effective environment captured by repo-repro-test at %s" % utc_now(),
        "# Secret values are masked. Use env.raw.json (when present) for exact reruns.",
        "",
    ]
    for key in sorted(masked_env):
        value = masked_env[key]
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            # e.g. Windows exports such as COMMONPROGRAMFILES(X86) cannot be
            # expressed as shell variables; they stay in env.json only.
            continue
        if key in ctx.secret_keys:
            lines.append("# export %s=<masked>" % key)
        else:
            lines.append("export %s=%s" % (key, shlex.quote(value)))
    lines.append("")
    path = os.path.join(env_dir, "env.repro.sh")
    write_text(path, "\n".join(lines))
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# repository handling
# --------------------------------------------------------------------------- #
def _expand_path(path: str, base: str) -> str:
    path = os.path.expandvars(os.path.expanduser(str(path)))
    if not os.path.isabs(path):
        path = os.path.join(base, path)
    return os.path.abspath(path)


def _git(args: list, cwd: str, ssl_verify: bool = True) -> subprocess.CompletedProcess:
    cmd = ["git"]
    if not ssl_verify:
        cmd += ["-c", "http.sslVerify=false"]
    cmd += args
    return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True)


def _clone_url(repo: dict) -> str:
    url = str(repo["url"])
    token_env = repo.get("token_env", "GIT_TOKEN")
    user = repo.get("token_user", "oauth2")
    token = os.environ.get(token_env, "")
    if token and "://" in url and "@" not in url.split("://", 1)[1].split("/", 1)[0]:
        scheme, rest = url.split("://", 1)
        url = "%s://%s:%s@%s" % (scheme, user, token, rest)
    return url


def prepare_repos(manifest: dict, base_dir: str, run_dir: str) -> dict:
    repo_info = {}
    for repo in manifest.get("repos") or []:
        name = repo.get("name") or os.path.basename(str(repo.get("dir", "repo")).rstrip("/"))
        dest = _expand_path(repo.get("dir", name), base_dir)
        branch = repo.get("branch") or ""
        commit = repo.get("commit") or ""
        update = repo.get("update", "auto")
        ssl_verify = bool(repo.get("ssl_verify", False))
        depth = repo.get("depth")
        log("[repo] %s -> %s (branch=%s)", name, dest, branch or "<default>")

        if not os.path.isdir(os.path.join(dest, ".git")):
            if update == "none":
                raise SystemExit("repository missing and update=none: %s" % dest)
            if os.path.isdir(dest) and os.listdir(dest):
                raise SystemExit("destination exists but is not a git repo: %s" % dest)
            ensure_dir(os.path.dirname(dest))
            args = ["clone"]
            if branch:
                args += ["-b", branch]
            if depth:
                args += ["--depth", str(depth)]
            args += [_clone_url(repo), dest]
            res = _git(args, os.path.dirname(dest), ssl_verify)
            if res.returncode != 0:
                raise SystemExit("git clone failed for %s:\n%s" % (name, res.stdout))
        elif update in ("auto", "fetch", "reset"):
            if branch:
                _git(["fetch", "origin", branch], dest, ssl_verify)
            else:
                _git(["fetch", "origin"], dest, ssl_verify)
            if update == "reset":
                target = "origin/%s" % branch if branch else "origin/HEAD"
                res = _git(["reset", "--hard", target], dest, ssl_verify)
                if res.returncode != 0:
                    raise SystemExit("git reset failed for %s:\n%s" % (name, res.stdout))
                _git(["clean", "-dfx"], dest, ssl_verify)

        if commit:
            res = _git(["checkout", "-f", commit], dest, ssl_verify)
            if res.returncode != 0:
                raise SystemExit("git checkout %s failed for %s:\n%s" % (commit, name, res.stdout))
        elif branch and os.path.isdir(os.path.join(dest, ".git")):
            _git(["checkout", "-f", branch], dest, ssl_verify)

        head = _git(["rev-parse", "HEAD"], dest, ssl_verify).stdout.strip()
        info = {
            "name": name,
            "dir": dest,
            "url": sanitize_url(str(repo.get("url", ""))),
            "branch_requested": branch or None,
            "commit_requested": commit or None,
            "head": head,
            "head_short": _git(["rev-parse", "--short", "HEAD"], dest, ssl_verify).stdout.strip(),
            "branch": _git(["rev-parse", "--abbrev-ref", "HEAD"], dest, ssl_verify).stdout.strip(),
            "remote": sanitize_url(_git(["remote", "get-url", "origin"], dest, ssl_verify).stdout.strip()),
            "dirty": bool(_git(["status", "--porcelain"], dest, ssl_verify).stdout.strip()),
            "last_commit": _git(["log", "-1", "--format=%H%n%an%n%ad%n%s"], dest, ssl_verify).stdout.strip(),
        }
        describe = _git(["describe", "--tags", "--always", "--dirty"], dest, ssl_verify)
        info["describe"] = describe.stdout.strip() if describe.returncode == 0 else ""
        repo_info[name] = info
        log("[repo] %s HEAD=%s branch=%s dirty=%s", name, info["head_short"], info["branch"], info["dirty"])
    write_json(os.path.join(run_dir, "env", "repos.json"), repo_info)
    return repo_info


# --------------------------------------------------------------------------- #
# cases
# --------------------------------------------------------------------------- #
def _manifest_base(manifest_path: str) -> str:
    return os.path.dirname(os.path.abspath(manifest_path))


def resolve_cases(manifest: dict, base_dir: str, repo_info: dict, ctx: ExecContext,
                  run_dir: str) -> tuple[list, str, dict]:
    cases_cfg = manifest.get("cases") or {}
    repo_name = cases_cfg.get("repo")
    repo_dir = repo_info.get(repo_name, {}).get("dir") if repo_name else base_dir
    repo_dir = repo_dir or base_dir
    cwd = _expand_path(cases_cfg.get("cwd", ""), repo_dir) if cases_cfg.get("cwd") else repo_dir

    list_file = None
    candidates = []
    if cases_cfg.get("file"):
        raw = str(cases_cfg["file"])
        if os.path.isabs(raw):
            candidates = [raw]
        else:
            candidates = [os.path.join(base_dir, raw), os.path.join(cwd, raw)]
    for candidate in candidates:
        if os.path.isfile(candidate):
            list_file = os.path.abspath(candidate)
            break

    lines = []
    if cases_cfg.get("collect_command"):
        log("[cases] collect: %s", cases_cfg["collect_command"])
        res = ctx.capture(cases_cfg["collect_command"], timeout=cases_cfg.get("collect_timeout", 1800), cwd=cwd)
        write_text(os.path.join(run_dir, "cases", "collect.log"), res["output"])
        if res["rc"] != 0:
            raise SystemExit("case collection failed (rc=%s), see cases/collect.log" % res["rc"])
        lines = res["output"].splitlines()
        source = "collect_command"
    elif list_file:
        with open(list_file, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().replace("\r\n", "\n").split("\n")
        source = list_file
        log("[cases] list: %s", list_file)
    elif cases_cfg.get("inline"):
        lines = [str(x) for x in cases_cfg["inline"]]
        source = "inline"
    else:
        raise SystemExit("no case source: set cases.file, cases.collect_command or cases.inline")

    include = cases_cfg.get("include")
    exclude = cases_cfg.get("exclude")
    cases = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if include and not re.search(include, line):
            continue
        if exclude and re.search(exclude, line):
            continue
        cases.append(line)
    if not cases:
        raise SystemExit("case list is empty after filtering")
    return cases, source, {"repo_dir": repo_dir, "cwd": cwd}


def filter_cases(cases: list, only: list | None) -> list:
    if not only:
        return cases
    selected = []
    for case in cases:
        for pattern in only:
            if pattern in case or re.search(pattern, case):
                selected.append(case)
                break
    return selected


# --------------------------------------------------------------------------- #
# junit parsing
# --------------------------------------------------------------------------- #
def parse_junit(path: str) -> dict | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return None
    stats = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0,
             "time": 0.0, "cases": []}
    suites = root.findall(".//testsuite") or ([root] if root.tag == "testsuite" else [])
    for suite in suites:
        total = suite.get("tests")
        if total is None:
            testcases = suite.findall("testcase")
            total_n = len(testcases)
        else:
            total_n = int(total or 0)
        failed = int(suite.get("failures", 0) or 0)
        errors = int(suite.get("errors", 0) or 0)
        skipped = int(suite.get("skipped", 0) or 0)
        try:
            stats["time"] += float(suite.get("time", 0) or 0)
        except ValueError:
            pass
        stats["total"] += total_n
        stats["failed"] += failed
        stats["errors"] += errors
        stats["skipped"] += skipped
        for tc in suite.iter("testcase"):
            outcome = "passed"
            if tc.find("failure") is not None:
                outcome = "failed"
            elif tc.find("error") is not None:
                outcome = "error"
            elif tc.find("skipped") is not None:
                outcome = "skipped"
            stats["cases"].append({
                "classname": tc.get("classname", ""),
                "name": tc.get("name", ""),
                "outcome": outcome,
                "time": tc.get("time", ""),
            })
    stats["passed"] = max(stats["total"] - stats["failed"] - stats["errors"] - stats["skipped"], 0)
    return stats


def classify_failure(log_path: str, patterns: list) -> str:
    if not log_path or not os.path.isfile(log_path):
        return ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    hits = []
    for keyword, label in patterns:
        if keyword in text:
            hits.append(label)
    return ";".join(sorted(set(hits)))


# --------------------------------------------------------------------------- #
# case execution
# --------------------------------------------------------------------------- #
def build_case_command(manifest: dict, case: str, values: dict) -> str:
    cases_cfg = manifest.get("cases") or {}
    command = cases_cfg.get("command")
    if not command:
        python = (manifest.get("env") or {}).get("python") or sys.executable
        runner = cases_cfg.get("runner", "pytest")
        if runner == "pytest":
            command = ("%s -m pytest -v -s {case} --junitxml={junit}" % shlex.quote(python))
        else:
            # shell cases are literal commands, not argv tokens
            command = "{case_raw}"
    return format_cmd(command, values)


def run_one_case(ctx: ExecContext, manifest: dict, case: str, idx: int, total: int,
                 device, cwd: str, run_dir: str) -> dict:
    cases_cfg = manifest.get("cases") or {}
    safe = slugify(case)[:120]
    log_dir = ensure_dir(os.path.join(run_dir, "logs"))
    junit_dir = ensure_dir(os.path.join(run_dir, "junit"))
    log_path = os.path.join(log_dir, "%03d_%s.log" % (idx, safe))
    junit_path = os.path.join(junit_dir, "%03d_%s.xml" % (idx, safe))

    values = {
        "case": shlex.quote(case),
        "case_raw": case,
        "junit": shlex.quote(junit_path),
        "log": shlex.quote(log_path),
        "run_dir": run_dir,
        "cases_dir": os.path.dirname(cwd),
        "repo": cwd,
        "python": (manifest.get("env") or {}).get("python") or sys.executable,
        "idx": idx,
        "device": "" if device is None else device,
        "name": manifest.get("name", "run"),
    }
    command = build_case_command(manifest, case, values)

    extra_env = {}
    device_env = cases_cfg.get("device_env_var", "ASCEND_RT_VISIBLE_DEVICES")
    if device is not None and device_env:
        extra_env[device_env] = device
    for key, value in (cases_cfg.get("env") or {}).items():
        extra_env[key] = format_cmd(str(value), values)

    reruns = int(cases_cfg.get("reruns", 0) or 0)
    rerun_delay = float(cases_cfg.get("rerun_delay", 0) or 0)
    rerun_filter = cases_cfg.get("rerun_filter")
    timeout = cases_cfg.get("timeout")
    timeout = int(timeout) if timeout else None

    started = time.time()
    attempts = 0
    rc = 0
    while True:
        attempts += 1
        if attempts > 1:
            log("[%d/%d] rerun %d/%d %s", idx, total, attempts - 1, reruns, case)
            time.sleep(rerun_delay)
        log("[%d/%d] RUN %s%s", idx, total, case,
            "" if device is None else " (device %s)" % device)
        rc = ctx.stream(command, log_path, timeout, cwd, extra_env)
        if rc == 0 or attempts > reruns:
            break
        if rerun_filter:
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    if not re.search(rerun_filter, fh.read()):
                        break
            except OSError:
                break

    elapsed = round(time.time() - started, 3)
    junit = parse_junit(junit_path)
    if junit and junit.get("total"):
        status = "passed" if (junit["failed"] + junit["errors"]) == 0 else "failed"
        if junit["total"] == junit["skipped"]:
            status = "skipped"
    else:
        status = "passed" if rc == 0 else ("timeout" if rc == 124 else "failed")
        junit = {
            "total": 1,
            "passed": 1 if rc == 0 else 0,
            "failed": 0 if rc == 0 else 1,
            "skipped": 0,
            "errors": 0,
            "time": elapsed,
            "cases": [],
            "synthetic": True,
        }

    classification = ""
    if status in ("failed", "timeout"):
        classification = classify_failure(
            log_path, (manifest.get("failure_patterns") or DEFAULT_FAILURE_PATTERNS)
        )

    brief_match = None
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = re.findall(r"\d+ (?:passed|failed|skipped|error|errors)", line)
                if m:
                    brief_match = m[-1]
    except OSError:
        pass

    return {
        "idx": idx,
        "case": case,
        "status": status,
        "rc": rc,
        "seconds": elapsed,
        "attempts": attempts,
        "device": "" if device is None else device,
        "log": sh_path(os.path.relpath(log_path, run_dir)),
        "junit": sh_path(os.path.relpath(junit_path, run_dir)) if os.path.isfile(junit_path) else "",
        "junit_stats": junit or {},
        "failure_class": classification,
        "brief": brief_match or "",
    }


def run_cases(ctx: ExecContext, manifest: dict, cases: list, cwd: str,
              run_dir: str) -> list:
    cases_cfg = manifest.get("cases") or {}
    devices = cases_cfg.get("devices") or []
    if isinstance(devices, str):
        devices = [d.strip() for d in devices.split(",") if d.strip()]
    parallel_cfg = cases_cfg.get("parallel")
    if parallel_cfg:
        parallel = max(1, int(parallel_cfg))
    else:
        parallel = max(1, len(devices)) if devices else 1
    if devices:
        parallel = min(parallel, max(len(devices), 1))

    results: list = [None] * len(cases)
    device_pool = queue.Queue()
    for dev in devices:
        device_pool.put(dev)

    def worker(index: int) -> None:
        case = cases[index]
        device = device_pool.get() if devices else None
        try:
            results[index] = run_one_case(ctx, manifest, case, index + 1,
                                          len(cases), device, cwd, run_dir)
        except Exception as exc:  # keep the run going
            results[index] = {
                "idx": index + 1, "case": case, "status": "error",
                "rc": -1, "seconds": 0.0, "attempts": 0, "device": "",
                "log": "", "junit": "", "junit_stats": {},
                "failure_class": "runner_exception",
                "brief": "%s: %s" % (type(exc).__name__, exc),
                "traceback": traceback.format_exc(),
            }
        finally:
            if devices:
                device_pool.put(device)

    if parallel <= 1:
        for i in range(len(cases)):
            worker(i)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
            list(pool.map(worker, range(len(cases))))
    return results


# --------------------------------------------------------------------------- #
# summaries
# --------------------------------------------------------------------------- #
def aggregate(results: list) -> dict:
    agg = {"total_cases": len(results), "passed": 0, "failed": 0,
           "skipped": 0, "errors": 0, "timeout": 0, "other": 0,
           "junit_total": 0, "junit_passed": 0, "junit_failed": 0,
           "junit_skipped": 0, "junit_errors": 0, "seconds": 0.0}
    for item in results:
        agg["seconds"] += float(item.get("seconds") or 0)
        status = item.get("status")
        if status in ("passed", "failed", "skipped", "timeout"):
            agg[status] += 1
        elif status == "error":
            agg["errors"] += 1
        else:
            agg["other"] += 1
        stats = item.get("junit_stats") or {}
        for key in ("total", "passed", "failed", "skipped", "errors"):
            agg["junit_" + key] += int(stats.get(key, 0) or 0)
    agg["success_rate"] = round(
        agg["passed"] * 100.0 / agg["total_cases"], 2) if agg["total_cases"] else 0.0
    agg["seconds"] = round(agg["seconds"], 3)
    return agg


def write_summaries(run_dir: str, results: list, meta: dict) -> dict:
    agg = aggregate(results)
    ensure_dir(os.path.join(run_dir, "results"))

    with open(os.path.join(run_dir, "results", "raw_results.tsv"), "w",
              encoding="utf-8", newline="\n") as fh:
        fh.write("idx\tcase\tstatus\trc\tseconds\tattempts\tdevice\tlog\tjunit\tfailure_class\n")
        for item in results:
            fh.write("\t".join(str(item.get(k, "")) for k in (
                "idx", "case", "status", "rc", "seconds", "attempts", "device",
                "log", "junit", "failure_class")) + "\n")

    csv_lines = ["idx,case,status,rc,seconds,attempts,device,total,passed,failed,skipped,errors,failure_class,log"]
    for item in results:
        stats = item.get("junit_stats") or {}
        def q(value):
            text = str(value)
            return '"' + text.replace('"', '""') + '"' if ("," in text or '"' in text or "\n" in text) else text
        csv_lines.append(",".join(q(v) for v in (
            item.get("idx"), item.get("case"), item.get("status"), item.get("rc"),
            item.get("seconds"), item.get("attempts"), item.get("device"),
            stats.get("total", ""), stats.get("passed", ""), stats.get("failed", ""),
            stats.get("skipped", ""), stats.get("errors", ""),
            item.get("failure_class", ""), item.get("log", ""))))
    write_text(os.path.join(run_dir, "results", "summary.csv"), "\n".join(csv_lines) + "\n")

    summary = {
        "run_id": meta.get("run_id"),
        "manifest": meta.get("manifest_name"),
        "started_at": meta.get("started_at"),
        "finished_at": utc_now(),
        "aggregate": agg,
        "env": meta.get("env_summary", {}),
        "repos": meta.get("repos", {}),
        "cases": results,
    }
    write_json(os.path.join(run_dir, "results", "summary.json"), summary)

    md = []
    md.append("# Reproducible test run: %s" % meta.get("run_id"))
    md.append("")
    md.append("- Manifest: `%s`" % meta.get("manifest_name"))
    md.append("- Started: %s" % meta.get("started_at"))
    md.append("- Finished: %s" % summary["finished_at"])
    md.append("- Host: %s (%s)" % (platform.node(), platform.platform()))
    if meta.get("env_summary", {}).get("container"):
        md.append("- Container: `%s`" % meta["env_summary"]["container"])
    md.append("")
    md.append("## Result")
    md.append("")
    md.append("| cases | passed | failed | skipped | errors | timeout | duration | success rate |")
    md.append("|---|---|---|---|---|---|---|---|")
    md.append("| %d | %d | %d | %d | %d | %d | %.1fs | %.2f%% |" % (
        agg["total_cases"], agg["passed"], agg["failed"], agg["skipped"],
        agg["errors"], agg["timeout"], agg["seconds"], agg["success_rate"]))
    md.append("")
    if meta.get("repos"):
        md.append("## Repositories")
        md.append("")
        md.append("| name | branch | commit | dirty |")
        md.append("|---|---|---|---|")
        for name, info in meta["repos"].items():
            md.append("| %s | %s | `%s` | %s |" % (
                name, info.get("branch", ""), info.get("head", ""), info.get("dirty")))
        md.append("")
    md.append("## Cases")
    md.append("")
    md.append("| # | case | status | rc | seconds | failed/errors | class | log |")
    md.append("|---|---|---|---|---|---|---|---|")
    for item in results:
        stats = item.get("junit_stats") or {}
        md.append("| %s | `%s` | %s | %s | %s | %s/%s | %s | `%s` |" % (
            item.get("idx"), item.get("case"), item.get("status"), item.get("rc"),
            item.get("seconds"),
            stats.get("failed", ""), stats.get("errors", ""),
            item.get("failure_class", ""), item.get("log", "")))
    md.append("")
    md.append("## Reproduce")
    md.append("")
    md.append("```bash")
    qrun = shlex.quote(sh_path(run_dir))
    md.append("bash %s/rerun.sh            # all cases" % qrun)
    md.append("bash %s/rerun.sh --failed   # failed cases only" % qrun)
    md.append("python %s rerun --run-dir %s --failed-only"
              % (shlex.quote(sh_path(os.path.abspath(__file__))), qrun))
    md.append("```")
    md.append("")
    write_text(os.path.join(run_dir, "results", "summary.md"), "\n".join(md))

    write_text(os.path.join(run_dir, "README.md"), "\n".join(md))
    return summary


def write_rerun_script(run_dir: str, manifest: dict, cases: list,
                       cwd: str, ctx: ExecContext) -> str:
    lines = [
        "#!/usr/bin/env bash",
        "# Generated by repo-repro-test %s at %s" % (MODULE_VERSION, utc_now()),
        "# Usage: bash rerun.sh [--failed] [case ...]",
        "# Requires the same machine/container and the environment captured in env/.",
        "set -u",
        'HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
        'source "$HERE/env/env.repro.sh"',
        "cd %s" % shlex.quote(sh_path(cwd)),
        "",
        "run_case() {",
        "  local case_id=\"$1\"; local idx=\"$2\"",
    ]
    cases_cfg = manifest.get("cases") or {}
    python = (manifest.get("env") or {}).get("python") or sys.executable
    template = cases_cfg.get("command")
    runner = cases_cfg.get("runner", "pytest")
    if not template:
        template = ("%s -m pytest -v -s {case} --junitxml={junit}" % shlex.quote(python)) \
            if runner == "pytest" else "bash -c {case}"
    values = {
        "case": '"$case_id"', "case_raw": '"$case_id"',
        "junit": '"$HERE/junit/rerun_${idx}.xml"',
        "log": '"$HERE/logs/rerun_${idx}.log"',
        "run_dir": '"$HERE"', "cases_dir": shlex.quote(sh_path(os.path.dirname(cwd))),
        "repo": shlex.quote(sh_path(cwd)), "python": shlex.quote(python),
        "idx": '"$idx"', "device": "${ASCEND_RT_VISIBLE_DEVICES:-}",
        "name": manifest.get("name", "run"),
    }
    body = format_cmd(template, values)
    lines.append("  " + body)
    lines.append("}")
    lines.append("")
    lines.append("if [ \"${1:-}\" = \"--failed\" ]; then")
    failed = [item["case"] for item in (read_json(os.path.join(run_dir, "results", "summary.json"))
                                        .get("cases", []))
              if item.get("status") in ("failed", "error", "timeout")]
    lines.append("  set -- " + " ".join(shlex.quote(c) for c in failed))
    lines.append("fi")
    lines.append("")
    lines.append("if [ \"$#\" -eq 0 ]; then")
    for i, case in enumerate(cases, 1):
        lines.append("  run_case %s %d" % (shlex.quote(case), i))
    lines.append("else")
    lines.append("  idx=0; for c in \"$@\"; do idx=$((idx+1)); run_case \"$c\" \"$idx\"; done")
    lines.append("fi")
    lines.append("")
    path = os.path.join(run_dir, "rerun.sh")
    write_text(path, "\n".join(lines))
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def write_provenance(run_dir: str) -> None:
    entries = []
    for root, _dirs, files in os.walk(run_dir):
        for name in sorted(files):
            if name in ("provenance.sha256",):
                continue
            path = os.path.join(root, name)
            try:
                entries.append("%s  %s" % (sha256_file(path), os.path.relpath(path, run_dir)))
            except OSError:
                continue
    write_text(os.path.join(run_dir, "provenance.sha256"), "\n".join(entries) + "\n")


# --------------------------------------------------------------------------- #
# container lifecycle
# --------------------------------------------------------------------------- #
def _docker_ok() -> bool:
    return shutil.which("docker") is not None


def ensure_container(manifest: dict) -> None:
    container = manifest.get("container") or {}
    name = container.get("name")
    if not name:
        return
    if not _docker_ok():
        raise SystemExit("docker is required for container mode but was not found")
    inspect = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    running = inspect.stdout.strip()
    if inspect.returncode == 0 and running == "true":
        log("[container] using running container: %s", name)
        return
    create_cmd = container.get("create_cmd")
    if not create_cmd:
        raise SystemExit("container %s is not running and container.create_cmd is empty" % name)
    log("[container] creating: %s", name)
    res = subprocess.run(create_cmd, shell=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    if res.returncode != 0:
        raise SystemExit("container create failed:\n%s" % res.stdout)
    time.sleep(int(container.get("startup_wait", 3)))
    write_text(os.path.join(os.getcwd(), "container-create.log"), res.stdout)


def maybe_remove_container(manifest: dict) -> None:
    container = manifest.get("container") or {}
    if container.get("remove_after") and container.get("name"):
        log("[container] removing %s", container["name"])
        subprocess.run(["docker", "rm", "-f", container["name"]],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #
def _new_run_dir(base: str, name: str) -> str:
    return ensure_dir(os.path.join(base, "%s_%s" % (slugify(name), stamp())))


def cmd_snapshot(args) -> int:
    manifest = load_manifest(args.manifest)
    base_dir = _manifest_base(args.manifest)
    out_base = os.path.abspath(args.out or os.path.join(base_dir, "repro-runs"))
    run_dir = _new_run_dir(out_base, manifest.get("name", "snapshot"))
    write_json(os.path.join(run_dir, "manifest.snapshot.json"), manifest)
    ensure_container(manifest)
    try:
        ctx = ExecContext(manifest)
        masked = ctx.capture_env(cwd=base_dir)
        _write_env_files(ctx, run_dir, masked)
        _capture_versions(ctx, run_dir, base_dir)
        write_text(os.path.join(run_dir, "env", "preamble.sh"), ctx.preamble + "\n")
        log("environment snapshot written to %s", run_dir)
    finally:
        maybe_remove_container(manifest)
    return 0


def cmd_run(args) -> int:
    manifest_path = os.path.abspath(args.manifest)
    manifest = load_manifest(manifest_path)
    base_dir = _manifest_base(manifest_path)
    out_base = os.path.abspath(args.out or os.path.join(base_dir, "repro-runs"))
    run_dir = _new_run_dir(out_base, manifest.get("name", "run"))
    started_at = utc_now()
    write_json(os.path.join(run_dir, "manifest.snapshot.json"), manifest)
    log("run directory: %s", run_dir)

    ensure_container(manifest)
    try:
        ctx = ExecContext(manifest)

        # 1. environment before setup
        masked_before = ctx.capture_env(cwd=base_dir)
        write_json(os.path.join(run_dir, "env", "env.before.json"), masked_before)
        masked = ctx.capture_env(cwd=base_dir)
        _write_env_files(ctx, run_dir, masked)
        write_text(os.path.join(run_dir, "env", "preamble.sh"), ctx.preamble + "\n")
        _capture_versions(ctx, run_dir, base_dir)

        # 2. repositories
        repo_info = prepare_repos(manifest, base_dir, run_dir)

        # 3. setup commands (after repos so editable installs can target them)
        setup_records = ctx.run_setup(run_dir, base_dir)
        masked = ctx.capture_env(cwd=base_dir)
        _write_env_files(ctx, run_dir, masked)
        versions = _capture_versions(ctx, run_dir, base_dir)
        versions["repos"] = repo_info
        versions["setup"] = setup_records
        write_json(os.path.join(run_dir, "env", "versions.json"), versions)

        # 4. cases
        cases, case_source, layout = resolve_cases(manifest, base_dir, repo_info, ctx, run_dir)
        cases = filter_cases(cases, args.only)
        if not cases:
            raise SystemExit("no cases selected (--only filter?)")
        write_text(os.path.join(run_dir, "cases", "cases.txt"), "\n".join(cases) + "\n")
        write_json(os.path.join(run_dir, "cases", "source.json"),
                   {"source": case_source, "layout": layout, "count": len(cases)})
        if args.dry_run:
            log("[dry-run] %d cases, cwd=%s", len(cases), layout["cwd"])
            for i, case in enumerate(cases, 1):
                print("%3d  %s" % (i, case))
            return 0

        # 5. execute
        results = run_cases(ctx, manifest, cases, layout["cwd"], run_dir)

        meta = {
            "run_id": os.path.basename(run_dir),
            "manifest_name": os.path.basename(manifest_path),
            "started_at": started_at,
            "env_summary": {
                "hostname": socket.gethostname(),
                "platform": platform.platform(),
                "container": ctx.container or None,
                "secret_keys": ctx.secret_keys,
            },
            "repos": repo_info,
        }
        summary = write_summaries(run_dir, results, meta)
        write_rerun_script(run_dir, manifest, cases, layout["cwd"], ctx)
        write_text(os.path.join(run_dir, "run_meta.json"),
                   json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        write_provenance(run_dir)

        agg = summary["aggregate"]
        log("finished: cases=%d passed=%d failed=%d skipped=%d errors=%d timeout=%d",
            agg["total_cases"], agg["passed"], agg["failed"], agg["skipped"],
            agg["errors"], agg["timeout"])
        log("summary: %s", os.path.join(run_dir, "results", "summary.md"))
        return 0 if agg["failed"] == 0 and agg["errors"] == 0 and agg["timeout"] == 0 else 1
    finally:
        maybe_remove_container(manifest)


def cmd_rerun(args) -> int:
    run_dir = os.path.abspath(args.run_dir)
    manifest_path = os.path.join(run_dir, "manifest.snapshot.json")
    if not os.path.isfile(manifest_path):
        raise SystemExit("manifest snapshot not found: %s" % manifest_path)
    manifest = read_json(manifest_path)
    summary_path = os.path.join(run_dir, "results", "summary.json")
    previous = read_json(summary_path) if os.path.isfile(summary_path) else {"cases": []}

    cases = [item["case"] for item in previous.get("cases", [])]
    if not cases:
        cases_path = os.path.join(run_dir, "cases", "cases.txt")
        with open(cases_path, "r", encoding="utf-8") as fh:
            cases = [line.strip() for line in fh if line.strip() and not line.startswith("#")]
    if args.failed_only:
        cases = [item["case"] for item in previous.get("cases", [])
                 if item.get("status") in ("failed", "error", "timeout")]
    if args.only:
        cases = filter_cases(cases, args.only)
    if not cases:
        log("nothing to rerun")
        return 0

    out_base = args.out or os.path.dirname(run_dir)
    new_dir = _new_run_dir(out_base, os.path.basename(run_dir) + "_rerun")
    write_json(os.path.join(new_dir, "manifest.snapshot.json"), manifest)
    write_json(os.path.join(new_dir, "parent_run.json"), {"parent": run_dir})
    # carry the parent's case source and repo commit evidence forward so the
    # rerun directory stays self-contained
    for rel in ("cases/source.json", "env/repos.json"):
        src = os.path.join(run_dir, rel)
        if os.path.isfile(src):
            dst = os.path.join(new_dir, rel)
            ensure_dir(os.path.dirname(dst))
            shutil.copyfile(src, dst)
    log("rerun directory: %s (%d cases)", new_dir, len(cases))

    # restore the captured environment when possible
    raw_path = os.path.join(run_dir, "env", "env.raw.json")
    masked_path = os.path.join(run_dir, "env", "env.json")
    if os.path.isfile(raw_path):
        restored = read_json(raw_path)
        log("restored unmasked environment from env.raw.json")
    elif os.path.isfile(masked_path):
        restored = read_json(masked_path)
        log("[warn] restoring masked environment; secret-dependent cases may fail "
            "(set env.store_raw=true to enable exact reruns)")
    else:
        restored = {}

    ensure_container(manifest)
    try:
        ctx = ExecContext(manifest)
        if restored:
            ctx.env.update(restored)
        masked = ctx.capture_env(cwd=args.cwd or run_dir)
        _write_env_files(ctx, new_dir, masked)
        _capture_versions(ctx, new_dir, args.cwd or run_dir)
        layout = read_json(os.path.join(run_dir, "cases", "source.json"))["layout"] \
            if os.path.isfile(os.path.join(run_dir, "cases", "source.json")) else {}
        cwd = layout.get("cwd") or os.getcwd()
        write_text(os.path.join(new_dir, "cases", "cases.txt"), "\n".join(cases) + "\n")
        results = run_cases(ctx, manifest, cases, cwd, new_dir)
        meta = {
            "run_id": os.path.basename(new_dir),
            "manifest_name": os.path.basename(manifest_path),
            "started_at": utc_now(),
            "env_summary": {"hostname": socket.gethostname(),
                            "platform": platform.platform(),
                            "container": ctx.container or None},
            "repos": read_json(os.path.join(new_dir, "env", "repos.json"))
            if os.path.isfile(os.path.join(new_dir, "env", "repos.json")) else {},
        }
        summary = write_summaries(new_dir, results, meta)
        write_rerun_script(new_dir, manifest, cases, cwd, ctx)
        write_provenance(new_dir)
        agg = summary["aggregate"]
        log("rerun finished: passed=%d failed=%d errors=%d timeout=%d",
            agg["passed"], agg["failed"], agg["errors"], agg["timeout"])
        return 0 if agg["failed"] == 0 and agg["errors"] == 0 and agg["timeout"] == 0 else 1
    finally:
        maybe_remove_container(manifest)


def cmd_summarize(args) -> int:
    run_dir = os.path.abspath(args.run_dir)
    summary_path = os.path.join(run_dir, "results", "summary.json")
    if not os.path.isfile(summary_path):
        raise SystemExit("summary.json not found in %s" % run_dir)
    summary = read_json(summary_path)
    meta = {
        "run_id": summary.get("run_id"),
        "manifest_name": summary.get("manifest"),
        "started_at": summary.get("started_at"),
        "env_summary": summary.get("env", {}),
        "repos": summary.get("repos", {}),
    }
    result = write_summaries(run_dir, summary.get("cases", []), meta)
    print(json.dumps(result["aggregate"], ensure_ascii=False, indent=2))
    return 0


def cmd_show_schema(_args) -> int:
    schema = {
        "name": "string",
        "shell": "bash|sh (optional)",
        "container": {
            "name": "existing docker container name (optional)",
            "create_cmd": "docker run ... (optional)",
            "startup_wait": 3,
            "remove_after": False,
        },
        "env": {
            "sources": ["relative/or/absolute/env scripts to source"],
            "vars": {"WORKSPACE": "/path", "FEATURE_NAME": "my-suite"},
            "python": "python interpreter used to run cases (default: current)",
            "setup": ["pip install -e .", "pip install -r requirements.txt"],
            "setup_continue_on_error": False,
            "capture_commands": ["npu-smi info", "pip list"],
            "store_raw": False,
        },
        "repos": [{
            "name": "repo-name",
            "url": "https://example.com/repo.git",
            "dir": "repo-name",
            "branch": "main",
            "commit": "optional pinned SHA",
            "depth": 2,
            "update": "auto|fetch|reset|none",
            "token_env": "GIT_TOKEN",
            "token_user": "oauth2",
            "ssl_verify": False,
        }],
        "cases": {
            "file": "test_list.txt",
            "repo": "repo-name",
            "cwd": "tests",
            "inline": ["case-a", "case-b"],
            "collect_command": "python tools/generate_testcases.py",
            "runner": "pytest|shell",
            "command": "python -m pytest -v -s {case} --junitxml={junit}",
            "include": "regex",
            "exclude": "regex",
            "timeout": 1800,
            "reruns": 2,
            "rerun_delay": 60,
            "rerun_filter": "Failed to start the device|out of memory",
            "devices": [0, 1, 2, 3],
            "device_env_var": "ASCEND_RT_VISIBLE_DEVICES",
            "parallel": 4,
            "env": {"TRITON_CACHE_DIR": "{cases_dir}/cache/{idx}"},
        },
        "failure_patterns": [["text in log", "category"]],
    }
    print(json.dumps(schema, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repro_test.py",
        description="Reproducible test runner for arbitrary repositories.")
    parser.add_argument("--version", action="version", version="%(prog)s " + MODULE_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="capture env, prepare repos, run cases, write reports")
    p_run.add_argument("--manifest", required=True)
    p_run.add_argument("--out", help="output root (default: <manifest dir>/repro-runs)")
    p_run.add_argument("--only", action="append", help="run only cases matching this substring/regex")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_snap = sub.add_parser("snapshot", help="capture environment/version snapshot only")
    p_snap.add_argument("--manifest", required=True)
    p_snap.add_argument("--out")
    p_snap.set_defaults(func=cmd_snapshot)

    p_rerun = sub.add_parser("rerun", help="re-run a previous run directory")
    p_rerun.add_argument("--run-dir", required=True)
    p_rerun.add_argument("--failed-only", action="store_true")
    p_rerun.add_argument("--only", action="append")
    p_rerun.add_argument("--out")
    p_rerun.add_argument("--cwd")
    p_rerun.set_defaults(func=cmd_rerun)

    p_sum = sub.add_parser("summarize", help="rebuild summaries from summary.json")
    p_sum.add_argument("--run-dir", required=True)
    p_sum.set_defaults(func=cmd_summarize)

    p_schema = sub.add_parser("show-schema", help="print the manifest schema example")
    p_schema.set_defaults(func=cmd_show_schema)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        log("interrupted")
        return 130
    except Exception as exc:
        log("fatal: %s", exc)
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(main())
