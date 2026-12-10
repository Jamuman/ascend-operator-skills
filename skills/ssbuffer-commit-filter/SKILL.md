---
name: ssbuffer-commit-filter
description: 从指定代码仓的分支中筛选某一天/某时间窗口内带指定标签（如 [ssbuffer]）的全部提交，并按固定 schema 输出可被下游影响面分析消费的 commit 改动文件（JSON + Markdown）。适用于 Ascend/Triton 远端容器内的 git 只读分析场景。
when_to_use: 当需要“某分支某日期/时间窗口内带指定标签（如 [ssbuffer]）的 commit 清单与改动摘要”，且下游要按 commit 粒度分析受影响用例/算子、需要机器可读改动文件时使用。
argument-hint: "<repo_path> <remote_url> <branch> <since> <until> [tag] [container] [out_dir]"
arguments:
  - repo_path
  - remote_url
  - branch
  - since
  - until
  - tag
  - container
  - out_dir
allowed-tools:
  - Bash(git:*)
  - Bash(docker:*)
  - Bash(ssh:*)
  - Bash(grep:*)
  - Read
  - Write
  - Grep
  - Glob
---

# ssbuffer-commit-filter

按“时间窗口 + 标题标签”筛选某组提交，输出**固定格式**的 commit 改动分析文件，供 `ssbuffer-impact-analyzer` 消费。

## 何时使用

- 需要“某分支某日期/时间窗口内带 `[ssbuffer]` 标签的 commit 清单与改动摘要”。
- 下游要按 commit 粒度分析受影响用例/算子，需要机器可读的改动文件。

## 输入

| 参数 | 必填 | 示例 | 说明 |
|---|---|---|---|
| `repo_path` | 是 | `/path/to/triton-ascend` | 容器内代码仓路径 |
| `remote_url` | 是 | `https://github.com/<owner>/triton-ascend` | 用于 fetch 最新状态 |
| `branch` | 是 | `main-dev` | 分析分支 |
| `since` / `until` | 是 | `2026-12-03 00:00:00` / `2026-12-04 00:00:00` | 提交窗口（按 committer date，含时区） |
| `tag` | 否 | `[ssbuffer]` | 标题子串，忽略大小写，默认 `[ssbuffer]` |
| `container` | 否 | `triton_CI_op_...` | 远端 Docker 容器名；为空则直接在宿主执行 |
| `out_dir` | 否 | 本地目录 | 输出目录，默认当前目录 |

## 执行流程

1. **连接与环境**：在用户指定 Docker 容器内执行；按项目约定配置代理（如存在 `source /data/set_proxy.bash`）。
2. **取最新状态**：`git fetch <remote_url> <branch>:refs/remotes/upstream/<branch>`（只更新 ref，不 checkout，不影响脏工作区）。
3. **列窗口内提交**：`git log upstream/<branch> --format='%H|%ci|%s' --since=<since> --until=<until>`。
4. **过滤标签**：对标题做子串匹配（`grep -i '<tag>'`）。
5. **逐 commit 采集**：`git show --stat --format=fuller <sha>` 与 `git show <sha>`，提取元信息、改动规模、文件列表、核心改动、显式 kernel 名、测试文件、触发模式。
6. **输出**：写 `01_ssbuffer_commits_<date>.json` 与 `.md`（格式见 [输出 schema](references/output-schema.md)）。

完整命令与字段说明见 [执行细则](references/workflow.md)。

## 约束

- 只做 `fetch` 更新 ref，**不 checkout、不 reset、不修改工作区**；工作区可能有本地修改。
- 所有命令在容器内执行；远端写操作（新建输出文件）放在用户目录或本地。
- 时间窗口按 **committer date**，报告开头写明口径。
- 无显式 kernel 名的 commit 必须给出 `trigger_pattern`，供 skill2 做模式匹配。

## 校验清单

- [ ] `matched_commits` 等于 JSON 中 commits 数量。
- [ ] 每个 commit 的 `files` 与 `git show --stat` 一致。
- [ ] 显式 kernel 名已去重；测试文件改动已单列。
- [ ] 窗口内非命中提交也记录在 MD，便于核对。
