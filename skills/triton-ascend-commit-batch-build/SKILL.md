---
name: triton-ascend-commit-batch-build
description: 在 Ascend 构建容器内按日期窗口整理 triton-ascend 上游 commit，并逐 commit 编译 Python 3.12 wheel 到 pkg/，生成提交清单、报告与可复用脚本。
allowed-tools:
  - Bash(ssh:*)
  - Bash(docker:*)
  - Read
  - Write
  - Grep
  - Glob
  - AskUserQuestion
when_to_use: Use when the user wants to collect triton-ascend commits merged after a date and build one wheel per commit on an Ascend server. Examples: '整理 triton-ascend 某日期之后合入的 commit 并逐 commit 编译出包', 'main-dev 批量出包', '按 commit 各出一个 wheel', '批量编译 triton-ascend'.
argument-hint: "<server> <user> <home> <repo_url> <branch> <since_date> <container> <pkg_dir> <py_version> <proxy> <llvm_dir>"
arguments:
  - server
  - user
  - home
  - repo_url
  - branch
  - since_date
  - container
  - pkg_dir
  - py_version
  - proxy
  - llvm_dir
context: fork
---
# Triton-Ascend 逐 Commit 批量编译

给定服务器、仓库、分支和日期窗口，整理该窗口内合入的全部 commit，并**为每个 commit 各编译一个 Python wheel**，输出到 `pkg/`，同时生成提交清单、构建汇总、逐提交日志、报告和可复用脚本。

## Inputs
- `$server`：服务器 IP / 主机名
- `$user`：SSH 用户名
- `$home`：用户个人目录（如 `/home/l30085777`）
- `$repo_url`：仓库地址（如 `https://github.com/triton-lang/triton-ascend.git`）
- `$branch`：分支（如 `main-dev`）
- `$since_date`：起始日期，含当天，按 +08 解释（如 `2026-12-02`）
- `$container`：构建容器名（需含目标 Python、git、cmake、ninja、ccache）
- `$pkg_dir`：wheel 输出目录
- `$py_version`：构建 Python（如 `3.12`）
- `$proxy`：HTTP/HTTPS 代理（如 `http://61.254.128.211:3128`）
- `$llvm_dir`：预编译 LLVM 目录（须匹配 `cmake/llvm-hash.txt`）
- **密码**：运行时由用户提供，禁止写入任何文件或记忆；用临时 `SSH_ASKPASS` 文件，任务结束删除。

## Goal
完成以下三项即视为成功：
1. 提交清单数量与 `git log --since` 完全一致；
2. 每个 commit 对应一个 wheel，且 `zipfile.testzip()` 全部通过；
3. `report.md`、`commits.md`、`build_summary.tsv`、逐提交日志、全部脚本均保存到任务日志目录。

## Hard Rules
- **红线**：开始任何写操作（克隆、编译、输出、写日志）前，必须用 `AskUserQuestion` 获得用户对**具体路径和范围**的明确授权。
- 禁止修改/删除指定工作目录之外的既有文件；默认只读探测。
- 密码不落盘、不入记忆；临时 askpass 文件用完即删。
- 单个 commit 编译失败时**继续**后续 commit，记录 `BUILD_FAIL` 与日志。
- 编译时**复用 `build/` 目录 + ccache 增量编译**；仅清理 `dist/` 与 `*.egg-info`。
- 产物校验**仅做 zip 完整性/数量/命名**，不做 pip 安装或 import 冒烟测试。
- 多层 ssh/docker 下避免 `awk` 嵌套转义，改用 `cut -f` 或独立脚本。

## Steps

### 1. 连通性与构建环境探测
1. 建立 SSH（Windows 用 `SSH_ASKPASS` + `SSH_ASKPASS_REQUIRE=force`；Linux 用 `sshpass`）。
2. 确认 `hostname`、`$home`、`df -h $home`。
3. 在 `$container` 内确认 `$py_version`、`git --version`、`cmake`、`ninja`、`ccache`。
4. 若容器无 DNS，扫描同主机运行中容器的 env 找可用 `http_proxy`，用 `git ls-remote` 验证。
5. 读取仓库 `cmake/llvm-hash.txt`，确认 `$llvm_dir` 的 `bin/llvm-config` 可运行且 `lib/cmake/llvm/LLVMConfig.cmake` 存在。

**Success criteria**：容器内 `python$py_version --version` 正常；`git ls-remote $repo_url refs/heads/$branch` 经代理成功；LLVM 目录可用。

### 2. 获取并核对 commit 清单
1. 用 GitHub API 只读获取：`/repos/{owner}/{repo}/commits?sha=$branch&since=<UTC>&per_page=100`，其中 UTC = `$since_date 00:00:00 +08` 减 8 小时。
2. 记录每个 commit 的 `sha`、committer date、父提交数、标题。
3. 克隆后用 `git log --since="<date> 00:00:00 +0800"` 交叉核对数量。

**Success criteria**：API 数量 == `git log` 数量；提交清单无遗漏。
**Artifacts**：commit SHA 列表。

### 3. 准备源码克隆与依赖
1. 克隆到 `$home/triton-ascend-<YYYYMMDD>`：`git clone --single-branch -b $branch $repo_url`。
2. 配置代理：`git config http.proxy $proxy; git config http.sslVerify false`。
3. `git submodule update --init --depth 1`（非递归）。
4. 对窗口内每个 commit 检查 `cmake/llvm-hash.txt` 与子模块指针：
   - 若全部一致，子模块只初始化一次、LLVM 只选一次；
   - 若不一致，按 commit 切换对应 LLVM/子模块。
5. 确认 `TRITON_BUILD_TD=ON` 所需的 `Triton-distributed-ascend` 能经代理 clone/fetch。

**Success criteria**：`.git` 存在且 HEAD 与远端一致；子模块目录非空；LLVM hash 匹配。
**Human checkpoint**：克隆/子模块初始化前确认写路径。

### 4. 逐 commit 编译
1. 将技能 `assets/` 下的脚本复制到任务日志目录 `$home/task_log_<YYYYMMDD>/`。
2. 用 `docker exec -d ... nohup bash build_all.sh > build_all.outer.log 2>&1 &` 后台启动。
3. 远端轮询 `pgrep -f build_all.sh` 与日志尾部，禁止本地长 sleep。
4. 脚本按时间正序逐个 `git checkout -f <sha>`，清理 `dist/`，执行：
   `python$py_version setup.py bdist_wheel`。
5. 成功则把 wheel 复制到 `$pkg_dir/`，写入 `build_summary.tsv`（commit/status/wheel/duration）。

**Success criteria**：`build_summary.tsv` 每个 commit 一行；每个 commit 有独立日志；已成功的 commit 重跑时自动跳过。
**Artifacts**：`build_summary.tsv`、`build_<sha>.log`。

### 5. 校验产物
运行 `verify_wheels.sh`：逐个检查 wheel 存在、命名唯一、`zipfile.testzip()` 通过。

**Success criteria**：`zip_ok == 提交数` 且 `zip_bad == 0`。

### 6. 生成清单、报告并保存脚本
1. 运行 `gen_commit_list.sh` 生成 `commits.md`（含完整 SHA、时间、作者、标题、wheel、耗时）。
2. 写 `report.md`：环境、提交清单、编译结果、Skill 使用情况、问题与处理、复用说明、交付物。
3. 确认 `build_all.sh`、`fetch_commits_api.sh`、`gen_commit_list.sh`、`verify_wheels.sh` 均在任务日志目录。

**Success criteria**：`commits.md`、`report.md`、`build_summary.tsv`、逐提交日志、4 个脚本齐全。

## Scripts (assets/)
- `assets/build_all.sh`：逐 commit 编译主脚本（可重入、失败继续、增量编译）。
- `assets/fetch_commits_api.sh`：只读 API 取提交清单。
- `assets/gen_commit_list.sh`：生成 `commits.md`。
- `assets/verify_wheels.sh`：wheel 数量/命名/zip 校验。

## Gotchas
- 主机可能没有 git/python，所有操作必须进容器。
- 预编译 LLVM 可能因 GLIBC/GLIBCXX 不匹配无法运行，优先选与容器匹配的目录。
- `TRITON_BUILD_TD=ON` 会联网 clone/fetch gitcode，需代理。
- 首次全量编译约 8–9 分钟；复用 `build/` 后单包约 20–90 秒。
- wheel 名含 `+git<短哈希>`，天然唯一；不要重命名以免破坏版本语义。
- 日期窗口按 committer date +08 口径，避免与 author date 混淆。

## Reuse
```bash
bash $home/task_log_<date>/fetch_commits_api.sh
bash $home/task_log_<date>/build_all.sh
bash $home/task_log_<date>/gen_commit_list.sh
bash $home/task_log_<date>/verify_wheels.sh
```
