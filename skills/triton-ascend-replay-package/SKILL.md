---
name: triton-ascend-replay-package
description: Based on main, cherry-pick new main-dev commits (excluding reverted ones) into a replay branch, then build a wheel with the bisect auto-package tool while backing up and restoring config.sh.
allowed-tools:
  - Bash(ssh:*)
  - Bash(git:*)
  - Bash(docker:*)
  - Bash(bash:*)
  - Bash(md5sum:*)
  - Bash(ls:*)
  - Bash(cp:*)
  - Bash(sed:*)
  - Bash(tail:*)
  - Bash(wc:*)
  - Read
  - Grep
  - Glob
when_to_use: Use when the user wants to build a triton-ascend replay branch from main-dev and package it. Trigger phrases include "基于 main cherry-pick main-dev 新提交并出包", "main-dev replay 出包", "triton-ascend 增量 replay + bisect 出包", "cherry-pick main-dev new commits and build". Do not use for generic git cherry-picks or non-Ascend builds.
argument-hint: "[repo] [branch] [server]"
arguments:
  - repo
  - branch
  - server
  - base
  - source
  - bisect_dir
  - out
context: fork
---
# Triton-Ascend Replay & Package

Create an incremental replay branch from `main` by cherry-picking new `main-dev`
commits (excluding commits that were reverted), then build a wheel with the
bisect repo's automatic packaging functions. Always back up `config.sh` before
editing it and restore it after the build.

## Inputs

- `$repo`: path to the `Jamuman/triton-ascend` clone on the target server.
  Default: `/data/l30085777/git-repo/jamuman/triton-ascend`.
- `$branch`: new branch name. Default:
  `codex/main-dev-replay-<YYYYMMDD>-<source-sha8>-<base-sha8>`.
- `$server`: SSH target. Default: `root@141.61.33.182`.
- `$base`: base branch. Default: `main`.
- `$source`: source branch. Default: `main-dev`.
- `$bisect_dir`: bisect repo. Default: `/data/l30085777/git-repo/bisect`.
- `$out`: wheel output dir. Default: `/data/l30085777/pkg`.

SSH authentication must already work (key or an askpass file such as
`~/.ssh/askpass_182.bat` with `SSH_ASKPASS_REQUIRE=force`). Never hardcode or
store passwords.

## Goal

A clean worktree branch based on `main` containing exactly the new `main-dev`
commits that are not reverted, plus a wheel built from that branch and a
restored `config.sh`.

Success artifacts:

- Branch `<branch>` with a clean worktree.
- `git diff --stat origin/main-dev -- $(git diff --name-only origin/main HEAD)`
  is empty.
- Wheel in `$out` whose name contains `+git<tip-sha8>` and the target `cpXY` tag.
- `config.sh` restored to its pre-edit content, with a timestamped backup kept.

## Steps

### 1. Connect and fetch latest refs

Run all commands inside the server (via SSH). Use the proxy file for GitHub
access.

```bash
export SSH_ASKPASS=~/.ssh/askpass_182.bat SSH_ASKPASS_REQUIRE=force DISPLAY=:0
ssh -o StrictHostKeyChecking=no "$server" '
  source /data/set_proxy.bash
  cd "$repo"
  GIT_SSL_NO_VERIFY=1 git fetch origin "+refs/heads/*:refs/remotes/origin/*" --prune
'
```

**Success criteria**: `origin/main` and `origin/main-dev` both resolve and their
tips are newer than or equal to the local refs.

### 2. Find the last synced main-dev commit (L)

`main` is a Stage3 replay branch; every replayed commit carries a
`Stage3-Original: <main-dev-sha>` trailer. The newest replayed source commit is
the boundary `L`.

```bash
git log origin/main --format=%B \
  | grep -o 'Stage3-Original: [0-9a-f]*' \
  | awk '{print $2}' | sort -u > /tmp/replayed.txt
# For each SHA, take its commit date; L = max date.
```

Do **not** use `git rev-list main..main-dev` or `git cherry` to define "new":
the two histories diverge at a months-old merge-base and that range contains
thousands of old commits.

**Success criteria**: `L` resolves to a real `main-dev` commit and is the newest
replayed source SHA.

### 3. Compute the commit set and exclude reverted commits

```bash
git log --reverse --first-parent --format="%H|%s" "$L"..origin/main-dev
```

For every commit in the range, scan its body for
`This reverts commit <40-hex>`. Apply this rule:

- If a commit `X` in the range is reverted by a later commit `R` in the range,
  exclude **both** `X` and `R` (net effect is zero).
- If a revert `R` targets a commit outside the range (already synced), keep `R`
  in the pick list only if it is not already applied on `main`; otherwise
  expect an empty cherry-pick and `git cherry-pick --skip` it.

Example from the reference session: `99b3eb7e9` (#3710) and its revert
`9e327079d` (#3731) are both excluded; `15810e4f8` (revert of the already
synced `643129025`) is skipped as empty because `main` already had `83178052f`.

**Success criteria**: a final ordered list of commits to pick, plus a table of
excluded commits with reasons.

### 4. Create an isolated worktree and branch from main

Never touch the existing dirty/detached clone. Use a separate worktree.

```bash
git -C "$repo" worktree add -b "$branch" "$worktree_dir" origin/main
```

`$worktree_dir` default: `<repo-parent>/triton-ascend-replay-<YYYYMMDD>-<source8>`.

**Success criteria**: worktree exists, `git branch --show-current` equals
`$branch`, and `git status --porcelain` is empty.

### 5. Cherry-pick in order

```bash
for c in <ordered commits>; do
  git cherry-pick -x "$c" || { echo "CONFLICT at $c"; break; }
done
```

- On conflict: **stop immediately**, report the commit and conflicted files, and
  do not auto-resolve.
- On an empty cherry-pick (already-applied revert): `git cherry-pick --skip` and
  record it.

**Success criteria**: every non-empty pick applied, worktree clean, or a clear
conflict report.

### 6. Verify the replay

```bash
git -C "$worktree_dir" status --porcelain          # must be empty
git -C "$worktree_dir" diff --stat origin/main-dev \
  -- $(git -C "$worktree_dir" diff --name-only origin/main HEAD)   # must be empty
```

Also show base, tip, included commits, excluded commits, and the diffstat vs
`main`.

**Success criteria**: clean worktree and no difference against `main-dev` for
the touched paths.

### 7. Back up config.sh

```bash
cd "$bisect_dir"
ts=$(date +%Y%m%d-%H%M%S)
cp -p config.sh "config.sh.bak-$ts"
md5sum config.sh "config.sh.bak-$ts"
```

Record the backup path and md5. Do not delete older backups.

**Success criteria**: backup exists and its md5 equals the pre-edit `config.sh`.

### 8. Edit config.sh

Change only these three values:

```diff
-TA_REPO_URL="https://github.com/kingsirvince/triton-ascend.git"
+TA_REPO_URL="<local repo path>"
-TA_REPO_BRANCH="<old branch>"
+TA_REPO_BRANCH="<new branch>"
-TA_REPO_DIR="<old build dir>"
+TA_REPO_DIR="<repo-parent>/triton-ascend-build-<YYYYMMDD>-<source8>"
```

Rules:

- If the branch is not pushed to GitHub, point `TA_REPO_URL` at the **local**
  repo path; do not attempt to push.
- Keep `TA_PKG_DIR`, `LLVM_INSTALL_PREFIX`, `CANN_SET_ENV`, `TA_BUILD_DOCKER`
  unchanged.
- Always use a **fresh `TA_REPO_DIR` per build**: `build_ta_whl` leaves the tree
  patched and dirty, so reusing a directory can carry old patches/artifacts.

Show the diff against the backup.

**Success criteria**: exactly the three intended lines changed.

### 9. Build the wheel with the bisect tool

Create a driver that sources `common.sh` and uses `ensure_ta_repo` +
`ensure_ta_whl`.

```bash
cat > /tmp/build_ta_<date>.sh <<'EOF'
#!/bin/bash
set -eo pipefail          # NOT set -u: common.sh references unbound THREAD_ID
export BISECT_DIR=<bisect_dir>
source "$BISECT_DIR/common.sh"
ensure_ta_repo
sha=$(docker exec "$TA_BUILD_DOCKER" git -C "$TA_REPO_DIR" rev-parse <new branch>)
echo "BUILD_SHA=$sha"
ensure_ta_whl "$sha"
EOF
nohup bash /tmp/build_ta_<date>.sh > <log> 2>&1 &
```

`common.sh`'s `build_docker_exec` sources `TA_PKG_PROXY` before every command,
so submodule fetching works. Do not replace it with a tool that skips the
proxy. Poll the log until the wheel path is printed.

**Success criteria**: log shows `编译完成` and a wheel path.

### 10. Verify the wheel

```bash
ls -lh "$out"/triton_ascend-*+git<tip8>*.whl
md5sum "$out"/triton_ascend-*+git<tip8>*.whl
```

Confirm the wheel name contains the tip SHA and `cpXY`. A dirty source tree
after the build is expected; `python3 restore_sources.py` can restore it.

**Success criteria**: wheel exists, non-zero size, md5 recorded.

### 11. Restore config.sh

```bash
cd "$bisect_dir"
cp -p "config.sh.bak-$ts" config.sh
md5sum config.sh "config.sh.bak-$ts"
```

**Success criteria**: `config.sh` md5 equals the pre-edit backup.

### 12. Report

Report: branch, base, tip, included/excluded commits with reasons, wheel path,
size, md5, build log path, config backup path, and confirmation that `config.sh`
was restored.

## Hard rules

- Exclude both a reverted commit and its revert commit when both are in the new
  range.
- Stop and report on cherry-pick conflict; never auto-resolve.
- Never push the branch automatically; use the local repo path in `config.sh`.
- Use a fresh `TA_REPO_DIR` for every build.
- Driver script uses `set -eo pipefail`, never `set -u`.
- Back up `config.sh` before editing and restore it after the build.
- Do not hardcode or store SSH passwords.
