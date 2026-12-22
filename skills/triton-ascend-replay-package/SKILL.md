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
argument-hint: "<repo> <server> <bisect_dir> <out> [branch] [base] [source] [sync_trailer]"
arguments:
  - repo
  - server
  - bisect_dir
  - out
  - branch
  - base
  - source
  - sync_trailer
---

# Triton-Ascend Replay & Package

Create an incremental replay branch from `main` by cherry-picking new `main-dev`
commits (excluding commits that were reverted), then build a wheel with the
bisect repo's automatic packaging functions. Always back up `config.sh` before
editing it and restore it after the build.

## When to use

- Build a replay branch from `main` that contains new `main-dev` commits.
- Package that branch with the bisect auto-package tool (`ensure_ta_repo` + `ensure_ta_whl`).

## Inputs

| Param | Required | Description |
|---|---|---|
| `$repo` | yes | Path to the `triton-ascend` clone on the target server |
| `$server` | yes | SSH target (user@host); no default |
| `$bisect_dir` | yes | Bisect repo path containing `common.sh` and `config.sh` |
| `$out` | yes | Wheel output dir |
| `$branch` | no | New branch name; default `replay/main-dev-<YYYYMMDD>-<source-sha8>-<base-sha8>` |
| `$base` | no | Base branch; default `main` |
| `$source` | no | Source branch; default `main-dev` |
| `$sync_trailer` | no | Commit trailer on `$base` that records the replayed source SHA; default `Stage3-Original`. Override when the target repo marks syncs with a different trailer; if unknown, run the trailer census in the workflow first |

SSH authentication must already work (key or an askpass file with
`SSH_ASKPASS_REQUIRE=force`). Never hardcode or store passwords.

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

## High-level flow

1. Connect and fetch latest refs.
2. Find the last synced `main-dev` commit (`L`) via `$sync_trailer` trailers (default `Stage3-Original`).
3. Compute the commit set and exclude reverted commits.
4. Create an isolated worktree and branch from `main`.
5. Cherry-pick in order (stop on conflict; skip empty picks).
6. Verify the replay against `main-dev` for touched paths.
7. Back up `config.sh`.
8. Edit only the three repo/branch/dir values.
9. Build the wheel with the bisect tool.
10. Verify the wheel.
11. Restore `config.sh`.
12. Report.

Full commands, rules, and examples: [workflow](references/workflow.md).

## Hard rules

- Exclude both a reverted commit and its revert commit when both are in the new range.
- Stop and report on cherry-pick conflict; never auto-resolve.
- Never push the branch automatically; use the local repo path in `config.sh`.
- Use a fresh `TA_REPO_DIR` for every build.
- Driver script uses `set -eo pipefail`, never `set -u`.
- Back up `config.sh` before editing and restore it after the build.
- Do not hardcode or store SSH passwords.
- Configure proxy per target environment; if a project proxy script exists, source it.
