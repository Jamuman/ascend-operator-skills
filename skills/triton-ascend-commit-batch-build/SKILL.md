---
name: triton-ascend-commit-batch-build
description: 在 Ascend 构建容器内按日期窗口整理 triton-ascend 上游 commit，并逐 commit 编译目标 Python 版本的 wheel 到输出目录，生成提交清单、报告与可复用脚本。
allowed-tools:
  - Bash(ssh:*)
  - Bash(docker:*)
  - Read
  - Write
  - Grep
  - Glob
  - AskUserQuestion
when_to_use: Use when the user wants to collect triton-ascend commits merged after a date and build one wheel per commit on an Ascend server. Examples: '整理 triton-ascend 某日期之后合入的 commit 并逐 commit 编译出包', 'main-dev 批量出包', '按 commit 各出一个 wheel', '批量编译 triton-ascend'.
argument-hint: "<server> <user> <home> <repo_url> <branch> <since_date> <container> <pkg_dir> <py_version> [proxy] [llvm_dir]"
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

给定服务器、仓库、分支和日期窗口，整理该窗口内合入的全部 commit，并**为每个 commit 各编译一个 wheel**，输出到 `$pkg_dir`，同时生成提交清单、构建汇总、逐提交日志、报告和可复用脚本。

## 何时使用

- 需要把某日期之后合入的 commit 逐个编译成 wheel。
- 需要可复用的批量出包脚本与提交清单/报告。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$server` | 是 | 服务器地址（IP/主机名） |
| `$user` | 是 | SSH 用户名 |
| `$home` | 是 | 用户个人目录（如 `/home/<user>`） |
| `$repo_url` | 是 | 仓库地址（如 `https://github.com/<org>/triton-ascend.git`） |
| `$branch` | 是 | 分支（如 `main-dev`） |
| `$since_date` | 是 | 起始日期，含当天，按目标时区解释（如 `2026-12-02`） |
| `$container` | 是 | 构建容器名（需含目标 Python、git、cmake、ninja、ccache） |
| `$pkg_dir` | 是 | wheel 输出目录 |
| `$py_version` | 是 | 构建 Python 版本（如 `3.12`） |
| `$proxy` | 否 | HTTP/HTTPS 代理；无则留空 |
| `$llvm_dir` | 否 | 预编译 LLVM 目录（须匹配 `cmake/llvm-hash.txt`）；不传则按仓库自动选择 |
| 密码 | 是 | 运行时由用户提供，禁止写入任何文件或记忆；用临时 `SSH_ASKPASS` 文件，任务结束删除 |

## 目标

1. 提交清单数量与 `git log --since` 完全一致；
2. 每个 commit 对应一个 wheel，且 `zipfile.testzip()` 全部通过；
3. `report.md`、`commits.md`、`build_summary.tsv`、逐提交日志、全部脚本均保存到任务日志目录。

## 高层流程

1. **连通性与构建环境探测**：SSH、容器内 Python/git/cmake/ninja/ccache、代理、LLVM 目录。
2. **获取并核对 commit 清单**：GitHub API 只读取清单，克隆后用 `git log --since` 交叉核对。
3. **准备源码克隆与依赖**：克隆、配置代理、初始化子模块、核对 LLVM hash。
4. **逐 commit 编译**：后台运行 `scripts/build_all.sh`，远端轮询，失败继续。
5. **校验产物**：运行 `scripts/verify_wheels.sh`。
6. **生成清单、报告并保存脚本**：`scripts/gen_commit_list.sh` + `report.md`。

完整命令、环境变量与脚本说明见 [构建细则](references/build.md)。

只需要把某一个提交（如上游 `main` 的 HEAD）编译成一个 wheel 时，复用 bisect 自动打包工具的 `ensure_ta_whl`，见 [单 Commit 构建](references/single-commit-build.md)；环境值通过环境变量提供，示例见 [env.example.sh](assets/env.example.sh)。

## 脚本

- `scripts/build_all.sh`：逐 commit 编译主脚本（可重入、失败继续、增量编译）。
- `scripts/fetch_commits_api.sh`：只读 API 取提交清单。
- `scripts/gen_commit_list.sh`：生成 `commits.md`。
- `scripts/verify_wheels.sh`：wheel 数量/命名/zip 校验。

所有脚本通过环境变量参数化，不包含个人路径/代理/密码。

## 关键约束

- **红线**：开始任何写操作（克隆、编译、输出、写日志）前，必须用 `AskUserQuestion` 获得用户对**具体路径和范围**的明确授权。
- 禁止修改/删除指定工作目录之外的既有文件；默认只读探测。
- 密码不落盘、不入记忆；临时 askpass 文件用完即删。
- 单个 commit 编译失败时**继续**后续 commit，记录 `BUILD_FAIL` 与日志。
- 编译时**复用 `build/` 目录 + ccache 增量编译**；仅清理 `dist/` 与 `*.egg-info`。
- 产物校验**仅做 zip 完整性/数量/命名**，不做 pip 安装或 import 冒烟测试。
- 多层 ssh/docker 下避免 `awk` 嵌套转义，改用 `cut -f` 或独立脚本。

## 校验清单

- [ ] API 数量 == `git log --since` 数量。
- [ ] `build_summary.tsv` 每个 commit 一行，每个 commit 有独立日志。
- [ ] `zip_ok == 提交数` 且 `zip_bad == 0`。
- [ ] `commits.md`、`report.md`、`build_summary.tsv`、逐提交日志、4 个脚本齐全。
