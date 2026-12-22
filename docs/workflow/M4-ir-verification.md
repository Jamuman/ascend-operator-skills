# M4 改 IR 验证模组

> 依据：设计文档 4.1 M4 行、2.2 节点映射（改 IR 验证优化方案、验证回流→测试）、2.3 内循环、6.5 白盒化。
> 依赖：M3。
> 阶段：S4.1 方案与备份 → S4.2 改 IR 与重编 → S4.3 仿真对比 → S4.4 复测回流。

## 1. 模块定位

在开发改代码之前，用"改 IR + 仿真对比 + 复测"闭环验证优化方案是否有效，避免盲开发。
把手工编排变成声明式、可回放、逐步留痕的管线（ascend-ir-verify）。

## 2. 承载单元

| 阶段 | 单元 | 职责 |
|---|---|---|
| S4.1 | ascend-optimize（方案）与编排层 | 假设与预期收益、原 IR 备份 |
| S4.2–S4.3 | [ascend-ir-verify](../../skills/ascend-ir-verify/SKILL.md)（scripts/run_ir_verify.py） | 声明式步骤执行器 + 逐步 run ledger |
| S4.2 方法论 | ascend-environment | override、dump 特化、晚 IR 手改校准、重编入口 |
| S4.3 方法论 | ascend-simulate | 仿真入口、流水事件绑定与解释 |
| S4.4 | operator-perf-run + ascend-verdict | 复测 CSV 与判定（红色回流线） |
| 异常 | ascend-debug | 改 IR、编译、仿真异常的最小复现诊断 |

## 3. 输入内容框架

| 输入 | 格式 | 来源 |
|---|---|---|
| 定位结论 | `round_k/localization.md` + 假设草案 | M3 S3.3 |
| 原 IR | `round_k/cache/*.mlir`（经 cache_index 寻址） | M2 S2.1 |
| 管线声明 | `pipeline.json`：`{workdir?, steps:[{name, cmd, timeout_s?, expect_rc?, expect_contains?, artifacts?[]}]}`；模板见 [pipeline.example.json](../../skills/ascend-ir-verify/assets/pipeline.example.json) | 执行者 / 编排层 |
| 用例与基线 | 原用例、基线 CSV / 注册表、阈值 | M1 / M2 |
| 知识（可选） | case_bank query 已验证 IR 改法及收益区间 | M6 / L2 |

## 4. 输出内容框架

| 产物 | 位置 | 内容框架 |
|---|---|---|
| 原 IR 备份 | `round_k/`（如 original.mlir） | 原始 mlir 副本 + sha256 |
| 改后 IR 与中间产物 | pipeline 声明路径 | edited.mlir、编译产物（如 out.npubin） |
| ir_verify_ledger.json | `round_k/`（`--ledger` 指定） | `{generated_at, workdir, steps:[{name, cmd, rc, wall_seconds, timed_out, expect_ok, artifacts:[{path,size,sha256} 或 {path,missing}]}], status: PLANNED 或 RUNNING 或 OK 或 FAIL, failed_step?}` |
| compare.json | pipeline 声明 | 原始与改后的量化对比（仿真收益字段） |
| 复测 CSV 与 verdict.json | M2 格式 | operator-perf-run 复测 → ascend-verdict 判定 |
| proposal.json | `round_k/proposal.json` | 假设、attempts[{approach, outcome: effective 或 failed, why}]、solution{ir_change, commit?}、validation{gain, accuracy} |

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S4.1 方案与备份 | localization.md 有 ≥1 可验证假设；原 mlir 可寻址 | 备份原 IR 并记录 sha256；写 proposal.json（attempt_id、hypothesis、expected_gain、适用边界） | 备份完成且 digest 已存；proposal.json 就绪 | 无原 IR → 回 M2 S2.1 补采 |
| S4.2 改 IR 与重编 | pipeline.json 含 compile 段；先 `run_ir_verify.py --dry-run` 核对步骤与产物期望 | 执行改 IR（edited.mlir）与重编；每步写 ledger | compile 步 expect_ok=true（expect_rc、expect_contains、artifacts 均满足） | 任一步 FAIL → 管线停在 failed_step；记 unknowns，转 ascend-debug 或修正方案 |
| S4.3 仿真对比 | 编译产物存在 | simulate 段与 compare 段 | status=OK 且 compare 产物含量化收益字段 | 仿真异常 → 记 unknowns，回 S4.1 修正或放弃该假设 |
| S4.4 复测回流（红色回流线） | 仿真收益正向 | operator-perf-run 复测（同基线、同口径）→ ascend-verdict judge | 复测 verdict=PASS，进入 M5 S5.1 开发 | 复测 FAIL → 记 failed attempt（outcome=failed, why）回 M3；仿真负向 → 换下一优化点回 M3；假设数>N → 转人工、parked、未解决案例 |

M4 → M5 转换：复测 verdict=PASS 且 proposal.json 已记录已验证方案与证据（ledger + compare + 复测 CSV）。

## 6. 需要收集的信息

- 假设：attempt_id、hypothesis、预期收益、适用边界。
- 原 IR：path、sha256、来源 cache_index 条目。
- 管线步骤：每步 name、cmd、rc、wall_seconds、timed_out、expect_ok、artifacts path / size / sha256。
- 编译与仿真身份：环境与编译器版本、override 设置、仿真窗口与范围。
- 对比结果：原始与改后的量化指标（compare.json）、仿真结论边界。
- 复测：复测 CSV path / sha256、verdict.json 摘要、精度护栏结果。
- attempts 记录：有效与失败及原因。
- 未解：失败步骤（failed_step）、缺项 unknowns。

## 7. 能力与控制边界

能力：

- 声明式管线执行（dump→改→编译→仿真→对比）与逐步 run ledger（失败即停、可断点续跑）。
- `--dry-run` 核对步骤与产物期望而不执行。
- 将仿真收益与复测结果串联为"已验证方案"。

控制边界：

- 仿真窗口收益不等于实机性能；收益结论必须用 operator-perf-run + ascend-verdict 复测确认。
- 管线只负责执行与留痕；编译与仿真的正确性遵循 ascend-environment / ascend-simulate 方法论，不重复其规则，不替代其判断。
- 改 IR 只是验证手段，不修改仓库源码；正式代码开发在 M5。
- 任一步失败即停，不得跳过失败步继续；failed_step 与 unknowns 必须入账。
- 不无限假设：受内循环上限 N 约束。
- 产物按 ledger 的 sha256 固定；复测与对比不得引用未入账产物。
