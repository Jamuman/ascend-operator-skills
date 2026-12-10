---
name: ssbuffer-impact-analyzer
description: 消费 ssbuffer-commit-filter 产出的固定格式 commit 改动文件，结合指定测试仓（如 kimi 测试仓快照）的 testcase 用例集与代码仓内测试用例，按 commit 粒度分析受影响的用例和算子，输出结构化影响面文档。
when_to_use: 当已有 `ssbuffer-commit-analysis/v1` JSON（或对应 MD），需要评估一批 commit 会影响测试仓中哪些用例、哪些算子，用于回归选型时使用。
argument-hint: "<commit_file> <test_repo> [code_repo] [code_ref] [out_file]"
arguments:
  - commit_file
  - test_repo
  - code_repo
  - code_ref
  - out_file
allowed-tools:
  - Bash(grep:*)
  - Bash(git:*)
  - Bash(docker:*)
  - Bash(ssh:*)
  - Read
  - Write
  - Grep
  - Glob
---

# ssbuffer-impact-analyzer

输入 skill1 的 commit 改动文件 + 测试仓名/路径，输出“commit → 受影响算子 → 受影响用例”的分析文档。

## 何时使用

- 已有 `ssbuffer-commit-analysis/v1` JSON（或对应 MD）。
- 需要评估一批 commit 会影响测试仓中哪些用例、哪些算子，用于回归选型。

## 输入

| 参数 | 必填 | 示例 | 说明 |
|---|---|---|---|
| `commit_file` | 是 | `01_ssbuffer_commits_20261203.json` | skill1 输出 |
| `test_repo` | 是 | `/path/to/test/triton_ascend/test` | 测试仓路径（可为保留快照） |
| `code_repo` | 否 | `/path/to/triton-ascend` | 代码仓，用于查仓内测试 |
| `code_ref` | 否 | `upstream/main-dev` | 代码仓 ref（只读 `git grep`） |
| `out_file` | 否 | `02_affected_cases_operators_<date>.md` | 输出文档 |

## 执行流程

1. **解析 commit 文件**：读取每个 commit 的 `subsystem`、`trigger_pattern`、`explicit_kernel_names`、`test_files_changed`、`risk`。
2. **显式 kernel 名 → 精确映射**：在测试仓与代码仓分别 grep，回溯到所属用例集索引。
3. **无显式 kernel 名 → 模式映射**：按 `subsystem` + `trigger_pattern` 套用规则表（可按需扩展）。
4. **关联测试仓用例集**：通过各子目录的 `testcase.txt` / `test_list.txt` 索引定位。
5. **输出影响面文档**：每个 commit 一节 + 算子影响汇总表 + 回归优先级（P0/P1/P2）。

完整命令、规则表、输出模板见 [执行细则](references/workflow.md)。

## 约束

- 只读：`grep` / `git grep`，不修改测试仓或代码仓。
- 测试仓可为保留快照，不要求最新；文档中注明快照时间戳。
- 区分“精确命中”（显式 kernel 名）与“模式命中”（规则推断），后者标注为面广/需全量回归。
- 不把未验证的推断写成确定结论；无法定位时标注“需人工确认”。

## 校验清单

- [ ] 每个 commit 都有“受影响算子 + 用例 + 判定依据”。
- [ ] 显式 kernel 名均已 grep 测试仓与代码仓。
- [ ] 模式命中的用例集给出匹配原因。
- [ ] 输出回归优先级。
