---
name: ssbuffer-impact-workflow
description: 调度 ssbuffer-commit-filter 与 ssbuffer-impact-analyzer 的端到端流程：从代码仓某分支某天合入的 [ssbuffer] 提交开始，产出 commit 改动分析文件，再结合指定测试仓输出受影响用例与算子文档，并生成任务总结。用于 Ascend/Triton 提交影响面评估。
when_to_use: 当用户要求“分析某分支某天合入的 `[ssbuffer]` 改动会影响哪些用例/算子”，或需要可复用、固定产物的提交影响面评估流程时使用。
argument-hint: "<repo_path> <remote_url> <branch> <date|since/until> <test_repo> [tag] [container] [out_dir]"
arguments:
  - repo_path
  - remote_url
  - branch
  - date
  - test_repo
  - tag
  - container
  - out_dir
allowed-tools:
  - Bash(git:*)
  - Bash(grep:*)
  - Bash(docker:*)
  - Bash(ssh:*)
  - Read
  - Write
  - Grep
  - Glob
---

# ssbuffer-impact-workflow

控制流调度器：串联 `ssbuffer-commit-filter`（单元 skill1）与 `ssbuffer-impact-analyzer`（单元 skill2），完成“筛选提交 → 影响面分析 → 总结”的闭环。

## 何时使用

- 用户要求“分析某分支某天合入的 `[ssbuffer]` 改动会影响哪些用例/算子”。
- 需要可复用的、固定产物的提交影响面评估流程。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `repo_path` / `remote_url` / `branch` | 是 | 代码仓、远端、分支 |
| `date` 或 `since`/`until` | 是 | 目标自然日（按 committer date，含时区） |
| `tag` | 否 | 默认 `[ssbuffer]` |
| `test_repo` | 是 | 测试仓路径（可为保留快照） |
| `code_ref` | 否 | 代码仓只读 ref，默认 `upstream/<branch>` |
| `container` | 否 | 远端 Docker 容器名；为空则直接在宿主执行 |
| `out_dir` | 否 | 输出目录，默认当前目录 |

## 控制流

```
[0] 前置检查 → [1] 调用 ssbuffer-commit-filter → [2] Gate-1 校验
    → [3] 调用 ssbuffer-impact-analyzer → [4] Gate-2 校验
    → [5] 输出任务总结
```

详细控制流图、门禁条件与失败处理见 [控制流细则](references/control-flow.md)。

## 产物

| 文件 | 生产者 | 消费者 |
|---|---|---|
| `01_ssbuffer_commits_<date>.json` | skill1 | skill2 |
| `01_ssbuffer_commits_<date>.md` | skill1 | 人工 |
| `02_affected_cases_operators_<date>.md` | skill2 | 人工/回归选型 |
| `03_task_summary_<date>.md` | workflow | 人工 |

## 约束

- 远端只读分析；新增输出文件写用户目录或本地。
- 时间窗口、分支、tag 口径在每份产物开头写明。
- 精确命中与模式推断必须区分，避免把面广回归写成精确结论。
- 代理/环境变量按目标环境配置；如项目提供代理脚本（存在时）先 source。

## 校验清单

- [ ] Gate-1 通过：`matched_commits` 与 commits 数量一致，且每个 commit 有 `files`/`subsystem`/`trigger_pattern`。
- [ ] Gate-2 通过：每个 commit 都有“算子 + 用例 + 判定依据”，精确/模式命中已区分。
- [ ] 任务总结已落盘并向用户汇报命中 commit 数、受影响算子、P0 回归项。
