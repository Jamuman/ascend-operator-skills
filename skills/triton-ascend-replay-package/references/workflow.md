# Replay & Package Workflow

All paths/servers below are placeholders. Replace with the user's environment.

## 1. Connect and fetch latest refs

Run all commands inside the server (via SSH). Configure the proxy per the target
environment; if a project proxy script exists, source it first.

```bash
export SSH_ASKPASS=<askpass-file> SSH_ASKPASS_REQUIRE=force DISPLAY=:0
ssh -o StrictHostKeyChecking=no "$server" '
  [ -f /data/set_proxy.bash ] && source /data/set_proxy.bash
  cd "$repo"
  GIT_SSL_NO_VERIFY=1 git fetch origin "+refs/heads/*:refs/remotes/origin/*" --prune
'
```

**Success criteria**: `origin/main` and `origin/main-dev` both resolve and their
tips are newer than or equal to the local refs.

## 2. Find the last synced main-dev commit (L)

`main` is a replay branch; every replayed commit carries a
`$sync_trailer: <main-dev-sha>` trailer (default `Stage3-Original`). The newest
replayed source commit is the boundary `L`.

```bash
trailer="${sync_trailer:-Stage3-Original}"
git log origin/main --format=%B \
  | grep -o "$trailer: [0-9a-f]*" \
  | awk '{print $2}' | sort -u > /tmp/replayed.txt
# For each SHA, take its commit date; L = max date.
```

If the trailer convention is unknown, census candidate trailers on the base
branch first and pick the one whose values resolve to source-branch SHAs:

```bash
git log origin/main --format=%B \
  | grep -oE '^[A-Za-z0-9_-]+: [0-9a-f]{7,40}' \
  | cut -d: -f1 | sort | uniq -c | sort -rn
```

Do not assume `Stage3-Original` for a repo that uses another marker: a wrong
trailer yields an empty `replayed.txt` and a wrong `L`. If the census is
ambiguous, ask the user for the team's sync trailer before proceeding.

Do **not** use `git rev-list main..main-dev` or `git cherry` to define "new":
the two histories diverge at a months-old merge-base and that range contains
thousands of old commits.

**Success criteria**: `L` resolves to a real `main-dev` commit and is the newest
replayed source SHA.

## 3. Compute the commit set and exclude reverted commits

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

**Success criteria**: a final ordered list of commits to pick, plus a table of
excluded commits with reasons.

## 4. Create an isolated worktree and branch from main

Never touch the existing dirty/detached clone. Use a separate worktree.

```bash
git -C "$repo" worktree add -b "$branch" "$worktree_dir" origin/main
```

`$worktree_dir` default: `<repo-parent>/triton-ascend-replay-<YYYYMMDD>-<source8>`.

**Success criteria**: worktree exists, `git branch --show-current` equals
`$branch`, and `git status --porcelain` is empty.

## 5. Cherry-pick in order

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

## 6. Verify the replay

```bash
git -C "$worktree_dir" status --porcelain          # must be empty
git -C "$worktree_dir" diff --stat origin/main-dev \
  -- $(git -C "$worktree_dir" diff --name-only origin/main HEAD)   # must be empty
```

Also show base, tip, included commits, excluded commits, and the diffstat vs
`main`.

**Success criteria**: clean worktree and no difference against `main-dev` for
the touched paths.

## 7. Back up config.sh

```bash
cd "$bisect_dir"
ts=$(date +%Y%m%d-%H%M%S)
cp -p config.sh "config.sh.bak-$ts"
md5sum config.sh "config.sh.bak-$ts"
```

Record the backup path and md5. Do not delete older backups.

**Success criteria**: backup exists and its md5 equals the pre-edit `config.sh`.

## 8. Edit config.sh

Change only these three values:

```diff
-TA_REPO_URL="<old repo url>"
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

## 9. Build the wheel with the bisect tool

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

## 10. Verify the wheel

```bash
ls -lh "$out"/triton_ascend-*+git<tip8>*.whl
md5sum "$out"/triton_ascend-*+git<tip8>*.whl
```

Confirm the wheel name contains the tip SHA and `cpXY`. A dirty source tree
after the build is expected; `python3 restore_sources.py` can restore it.

**Success criteria**: wheel exists, non-zero size, md5 recorded.

## 11. Restore config.sh

```bash
cd "$bisect_dir"
cp -p "config.sh.bak-$ts" config.sh
md5sum config.sh "config.sh.bak-$ts"
```

**Success criteria**: `config.sh` md5 equals the pre-edit backup.

## 12. Report

Report: branch, base, tip, included/excluded commits with reasons, wheel path,
size, md5, build log path, config backup path, and confirmation that `config.sh`
was restored.
