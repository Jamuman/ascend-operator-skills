# M5 开发与合入闭环模组

> 依据：设计文档 4.1 M5 行、2.2 节点映射（开发、合入分支与合入前检查、回环→出包）、6.3 修复记录（repo-daily-risk-scan mode）。
> 依赖：M4。
> 阶段：S5.1 开发 → S5.2 合入前检查 → S5.3 影响面评估 → S5.4 合入与回环。

## 1. 模块定位

把已验证方案落成代码 commit，经合入前风险检查与影响面评估，合入分支并回环出包；同时更新基线与用例状态，完成闭环收尾。

## 2. 承载单元

| 阶段 | 单元 | 职责 |
|---|---|---|
| S5.1 | 人工或 agent + ascend-debug | 开发实现；最小复现验证修复；修复落正确层（pass / lowering） |
| S5.2 | [repo-daily-risk-scan](../../skills/repo-daily-risk-scan/SKILL.md)（mode=commit / patch） | 只读审查指定 commit / PR 或本地 patch；P0–P3 分级报告 |
| S5.3 | [ssbuffer-impact-workflow](../../skills/ssbuffer-impact-workflow/SKILL.md) | commit 影响面 → 受影响用例与算子文档；Gate-1 / Gate-2 门禁 |
| S5.4 | 编排层 + ascend-operator-workflow + ascend-verdict / ascend-benchmark-registry | 合入、基线更新、状态更新、回环出包 |

## 3. 输入内容框架

| 输入 | 格式 | 来源 |
|---|---|---|
| 已验证方案 | proposal.json（attempts、solution、validation）+ ir_verify_ledger.json + compare.json + 复测 verdict.json | M4 |
| 定位与证据 | localization.md、cache_index.json、trace | M3 / M2 |
| 待审 commit 或 patch | `--mode commit --targets <sha 或 PR 号，空格分隔>` 或 `--mode patch --targets <patch 文件路径>` | S5.1 产出 |
| 分支口径 | 目标分支 / 待合入分支 | M1 manifest / 调用方 |
| 影响面输入 | 分支、时间窗口或 commit 标签 | 调用方 |
| 当前基线 / 注册表 | baselines.json / cases.json | M1 / M2 / M6 |

## 4. 输出内容框架

| 产物 | 位置 | 内容框架 |
|---|---|---|
| 代码 commit | 分支 | 提交说明含关联 case_id、proposal 与证据 digest；改动落正确层 |
| 合入前检查报告 | `round_k/merge/` | P0–P3 分级报告 + 任务总结 + 脚本与 patch 证据；报告开头写明 mode、targets、合入状态口径 |
| 影响面文档 | `round_k/merge/` | commit 改动文件（JSON + Markdown）、受影响用例与算子文档、任务总结、Gate-1 / Gate-2 结果 |
| 新基线 | baselines.json / cases.json | 更新 baseline{csv, sha256, captured_at} 与 status=done |
| 状态记录 | task-state.md / evidence.json | 阶段状态、attempt、结论、unknowns、cost |

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S5.1 开发 | M4 复测 verdict=PASS 且有已验证方案 | 写代码；ascend-debug 最小复现验证；检查修复层正确性 | 本地复现或目标用例通过；无未决精度、编译异常；commit 带证据引用 | 无法复现或层不对 → 回 ascend-debug / 定位，不推进 |
| S5.2 合入前检查 | 有 commit 或 patch 列表 | `mode=commit`（sha / PR）或 `mode=patch`（本地 patch）只读审查 | 无 P0 阻塞项；P1 已确认或修复；报告含 mode、targets、合入状态口径 | 有 P0 → 回 S5.1 修复；P1 未决 → 人工确认 |
| S5.3 影响面评估 | 合入前检查通过 | ssbuffer-impact-workflow 端到端；Gate-1 / Gate-2 门禁 | Gate 通过；受影响用例与算子文档生成 | Gate FAIL → 回 S5.1 或 S5.2 修正 |
| S5.4 合入与回环 | S5.2、S5.3 均通过且此前 verdict PASS、精度不回退 | 合入分支；更新基线；status=done；更新 task-state | 合入成功；基线 sha256 与 captured_at 已登记；下一轮或下一用例已选 | 合入冲突或失败 → 修复后重审；无下一用例 → 外循环结束并汇总 |

外循环停止条件：外循环轮次 ≥ M，或队列为空、无可推进项 → 停止并转人工汇总；状态与未解项落盘，进 M6 未解决队列。

合入前置条件汇总（全部满足才可合入）：

1. 性能 verdict=PASS（复测或本轮测试，同口径）。
2. 精度护栏不回退（accuracy 无失败项；未提供时注明未验证）。
3. 合入前检查无 P0、P1 阻塞项。
4. 影响面 Gate-1 / Gate-2 通过。

## 6. 需要收集的信息

- 开发：关联 case_id 与 attempt、改动文件、commit sha、修复层说明、最小复现与验证结论。
- 合入前检查：mode、targets、分支口径、P0–P3 问题清单与证据文件、脚本、patch、报告口径说明。
- 影响面：commit 改动文件、受影响用例与算子、Gate-1 / Gate-2 结果、任务总结。
- 合入与回环：合入 commit、目标分支、合入时间、基线 CSV path / sha256 / captured_at、用例状态变化、外循环轮次计数。
- 未决：人工确认记录、unknowns、遗留 P1 与 P2。

## 7. 能力与控制边界

能力：

- 合入前对指定 commit / PR / patch 的只读风险分级审查（与 window 模式共用同一套 P0–P3 分级标准）。
- 影响面评估与门禁。
- 基线版本化登记与状态推进。

控制边界：

- 开发由人工负责（agent 辅助），本模块不自动提交、不自动合入；合入需人工决策。
- repo-daily-risk-scan 严格只读；`mode=patch` 不 fetch 或 checkout 改动本地克隆；`mode=commit` 与 `mode=patch` 不扩大到窗口内其他提交。
- 人工确认点仅限：发现 P0、报告定稿、（window 模式）清理远端临时文件。
- 凭据不落盘、不入 memory。
- risk-scan 不替代 CI、静态检查或人工审批；影响面 Gate 未过不得合入。
- 合入后必须更新基线与状态，未更新视为回环未完成。
