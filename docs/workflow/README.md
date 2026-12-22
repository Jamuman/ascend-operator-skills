# 性能优化循环工作流文档

> 依据：设计文档《Ascend/Triton 算子性能优化双循环与知识库设计方案》v1.4（[正文](../design/ascend-optimization-loop-design.md)）第 2 章（循环优化方案）、第 4 章（可交付模块划分 M0–M6）、第 6 章（现状核查与差距清单）。
> 本文档把模块表落成可执行的工作流规范：每个模块阶段的输入输出内容框架、阶段转换条件规范、需要收集的信息、能力与控制边界。

## 文档索引

| 文档 | 覆盖模块 | 对应设计章节 |
|---|---|---|
| [M0 质量与白盒工具链](M0-quality-toolchain.md) | 横切：静态门禁、契约测试、账本与证据协议 | 4.1 M0、6.4、6.5 |
| [M1 出包与测试基座](M1-package-and-test.md) | 用例标杆、分支出包、环境准备、测试 | 4.1 M1、2.2 |
| [M2 产物采集与达标判定](M2-artifact-and-verdict.md) | 性能数据、mlir、时序流水、是否达标 | 4.1 M2、2.2 |
| [M3 问题定位模组](M3-localization.md) | 优化点提取/问题定位 | 4.1 M3、3.5 |
| [M4 改 IR 验证模组](M4-ir-verification.md) | 改 IR 验证、红色回流线 | 4.1 M4、2.3 |
| [M5 开发与合入闭环模组](M5-development-and-merge.md) | 开发、合入、蓝色回环、合入前检查 | 4.1 M5、6.3 |
| [M6 知识库模组](M6-knowledge-base.md) | 知识库、skill/记忆、wiki、RAG 及灰线 | 4.1 M6、第 3 章 |

## 1. 工作流总览

双循环结构（设计文档 2.3）：

- **外循环（工程迭代环）**：轮次单位 = 一次合入。确定用例标杆 → 出包 → 测试 → 达标判定 → 合入 → 回环出包。
- **内循环（假设验证环）**：轮次单位 = 一个优化假设。产物分析 → 问题定位 → 改 IR 验证 → 复测回流。
- **知识旁路**：L1 领域知识 / L2 优化经验 / L3 过程回填，向定位、改 IR 验证、开发、合入前检查四个节点注入。

模块与阶段总表：

| 模块 | 覆盖节点 | 承载 skill 单元 | 主阶段 | 依赖 |
|---|---|---|---|---|
| M0 质量与白盒工具链（横切） | 全部 skill 单元 | skill-lint、ascend-operator-workflow 证据校验、契约测试 | S0.1 静态门禁 → S0.2 契约测试 → S0.3 账本与证据门禁 | 无（可立即启动） |
| M1 出包与测试基座 | 用例标杆、分支出包、环境准备、测试 | ascend-benchmark-registry、triton-ascend-replay-package、repo-repro-test、ascend-environment、operator-perf-run | S1.1 标杆注册 → S1.2 出包 → S1.3 环境准备 → S1.4 测试 | 无（起点） |
| M2 产物采集与达标判定 | 性能数据、mlir、时序图/流水、是否达标 | ascend-cache-collect、ascend-simulate、ascend-verdict、ascend-benchmark | S2.1 产物归档 → S2.2 流水采集 → S2.3 达标判定 | M1 |
| M3 问题定位模组 | 优化点提取/问题定位 | ascend-optimize、ascend-debug、npubin-pr-compare、ascend-knowledge、ascend-case-bank | S3.1 知识注入 → S3.2 证据分析 → S3.3 定位结论 | M2（+ L2 可空转） |
| M4 改 IR 验证模组 | 改 IR 验证优化方案、红色回流线 | ascend-ir-verify、ascend-simulate、ascend-environment、operator-perf-run、ascend-verdict | S4.1 方案与备份 → S4.2 改 IR 与重编 → S4.3 仿真对比 → S4.4 复测回流 | M3 |
| M5 开发与合入闭环模组 | 开发、合入、回环、合入前检查 | 人工/agent + ascend-debug、repo-daily-risk-scan、ssbuffer-impact-workflow、ascend-operator-workflow | S5.1 开发 → S5.2 合入前检查 → S5.3 影响面评估 → S5.4 合入与回环 | M4 |
| M6 知识库模组 | 知识库、skill/记忆、wiki、RAG 及灰线 | ascend-case-bank、ascend-knowledge、ascend-operator-workflow | M6a 采集 → M6b 回填与反模式检查 | schema 可先行；L3 依赖 M1–M5 归档 |

## 2. 通用契约（所有模块共享）

### 2.1 轮次归档目录 round_k/

每轮循环一个 `round_k/` 目录（设计文档 2.5），模块之间只传状态与产物：

```text
round_k/
  manifest.json          # 轮次元数据：case_id、wheel 版本、分支/commit、时间、状态
  evidence.json          # 阶段证据（强制协议，validate_evidence.py 校验）
  ledger.json            # 运行账本：每次单元调用一条记录
  perf.csv               # operator-perf-run 产出（原名 perf_<repo>_<run_id>.csv）
  cache/                 # ascend-cache-collect 归档的 .mlir/.npubin/.ttir
  cache_index.json       # 归档索引：path/suffix/size/sha256/copied_to
  trace/                 # ascend-simulate 产物（流水事件、原始与 bin）
  localization.md        # M3 定位证据链报告
  proposal.json          # M4 假设与验证结论（含复测数据）
  ir_verify_ledger.json  # M4 改 IR 验证管线账本
  verdict.json           # M2 达标判定 verdict
  merge/                 # M5 合入前检查报告、影响面文档
```

| 路径 | 生产者 | 消费者 |
|---|---|---|
| manifest.json | 编排层 / M0 | 全部模块 |
| evidence.json | 每阶段结束时（ascend-operator-workflow） | 编排器门禁 |
| ledger.json | 编排层 / M0 | 观测、回放 |
| perf.csv | M1 S1.4 operator-perf-run | M2 判定、M3 定位 |
| cache/ + cache_index.json | M2 S2.1 ascend-cache-collect | M3、M4 |
| trace/ | M2 S2.2 ascend-simulate | M3 |
| verdict.json | M2 S2.3 ascend-verdict | 外循环门禁、M6 回填 |
| localization.md | M3 S3.3 | M4、M6 回填 |
| proposal.json | M4 S4.1 | M4、M5、M6 回填 |
| ir_verify_ledger.json | M4 S4.2–S4.3 ascend-ir-verify | M4 门禁、M6 回填 |
| merge/ | M5 S5.2–S5.3 | M5 门禁、审计 |

### 2.2 退出码与门禁约定

统一约定：脚本退出码 `0` = PASS；`1` = 业务判定 FAIL；`2` = 输入/IO/用法错误。
编排器只消费 `verdict=PASS` 的产物；`1` 即停并按转换表回流；`2` 修复输入后重跑当前阶段（不计入假设次数）。

| 门禁单元 | 门禁产物 | 通过条件 |
|---|---|---|
| [skill-lint](../../skills/skill-lint/SKILL.md) | lint_report.json | exit 0：ERROR=0（`--strict` 时 WARN=0） |
| [ascend-verdict](../../skills/ascend-verdict/SKILL.md) judge | verdict.json | exit 0：verdict=PASS 且 accuracy 无失败项 |
| [ascend-ir-verify](../../skills/ascend-ir-verify/SKILL.md) | ir_verify_ledger.json | exit 0：status=OK；失败时 failed_step 有记录 |
| [ascend-cache-collect](../../skills/ascend-cache-collect/SKILL.md) | cache_index.json | count>0（空 cache 记 NO_ARTIFACTS 异常进 unknowns） |
| [repo-daily-risk-scan](../../skills/repo-daily-risk-scan/SKILL.md) | 风险分级报告 | 无 P0 阻塞项；P1 需人工确认 |
| [ssbuffer-impact-workflow](../../skills/ssbuffer-impact-workflow/SKILL.md) | 影响面文档 | Gate-1 / Gate-2 通过 |
| evidence 校验（validate_evidence.py） | evidence.json 校验结果 | exit 0（结构完整、task 非空） |

### 2.3 阶段转换总表

| 从 | 到 | 转换条件 | 依据产物 | 不满足时去向 |
|---|---|---|---|---|
| M1 S1.4 测试 | M2 S2.1 产物归档 | 非 dry-run 且 perf CSV 非空、隔离 cache 与 suite_profile 就绪 | perf_<repo>_<run_id>.csv、suite_profile.json、TRITON_CACHE_DIR | 回 S1.4 修参数后重跑 |
| M2 S2.3 达标判定 | M5 S5.2 合入前检查 | verdict=PASS 且精度护栏通过 | verdict.json | 见下一行 |
| M2 S2.3 达标判定 | M3 S3.1 知识注入 | verdict=FAIL（或需优化） | verdict.json（cases[].status=FAIL） | — |
| M3 S3.3 定位结论 | M4 S4.1 方案与备份 | 至少 1 个可验证假设（有预期收益与适用边界） | localization.md + 假设草案 | 无假设 → status=parked、未解决队列 → M6，转人工 |
| M4 S4.2–S4.3 管线 | M4 S4.4 复测回流 | 仿真对比有量化收益（compare.json 有收益字段）且 ledger status=OK | compare.json、ir_verify_ledger.json | 无收益 → 回 M3 换优化点 |
| M4 S4.4 复测回流 | M5 S5.1 开发 | 复测 verdict=PASS | verdict.json + proposal.json | 复测 FAIL → 记录 failed attempt 回 M3，假设计数 +1 |
| M5 S5.2 合入前检查 | M5 S5.3 影响面评估 | 无 P0 阻塞项（P1 已确认或修复） | risk-scan P0–P3 分级报告 | 有 P0 → 回 S5.1 开发修复 |
| M5 S5.3 影响面评估 | M5 S5.4 合入与回环 | Gate-1 / Gate-2 通过 | 影响面文档 + Gate 结果 | Gate FAIL → 回 S5.1 / S5.2 |
| M5 S5.4 合入与回环 | M1 S1.2 出包（蓝色回环） | 合入完成 + 新基线已登记 + 状态置 done | commit、baselines.json / cases.json | — |
| 任意阶段 | 阶段门禁 FAIL | 校验清单未过 / 退出码非 0 | evidence.json（缺项写入 unknowns） | 停止当前路径，按本表回流或转人工 |
| 内循环 / 外循环 | 转人工 | 单用例假设数 > N 或外循环轮次 > M | task-state.md、proposal.json | status=parked + 未解决案例 → M6 定向补采 |

### 2.4 证据协议 evidence.json

- **强制范围**：循环编排场景（ascend-operator-workflow 被编排器调用时）强制；单任务/人工场景保持宽松。
- **校验命令**：`python3 skills/ascend-operator-workflow/scripts/validate_evidence.py <evidence.json...>`（exit 0 通过，1 有失败，2 用法错误）。
- **顶层字段**：`template_version`（必须为 1）、`task`（非空）、`attempt`、`intent`、`identity`、`scope`、`outcome`、`raw_artifacts`、`observations`、`inferences`、`unknowns`、`next_decision`、`cost`。
- **分组字段**：
  - `identity`：`source_and_input`、`effective_options`、`tools_and_binary`、`runtime_and_launch`
  - `scope`：`hardware_or_simulation`、`grid_and_work`、`measurement_window_and_units`
  - `outcome`：`target_executed`、`numerical`、`parse`、`child_exit`、`cleanup`
  - `cost`：`wall_seconds`、`peak_RAM_bytes`、`peak_output_bytes_and_metric`、`model_calls_or_tokens`
- **列表字段**：`raw_artifacts`、`observations`、`inferences`、`unknowns`。
- **失败处理**：校验失败该阶段记 FAIL，缺项写入 `unknowns`，不进入下一阶段。

### 2.5 全局循环控制

| 机制 | 规范 |
|---|---|
| 达标量化 | 性能提升 ≥ 标杆阈值 `threshold_pct`（默认 5.0，用例级可覆盖）；精度护栏不回退为硬条件 |
| 防死循环 | 单用例内循环 ≤ N 个假设、外循环 ≤ M 轮（外置配置）；超限转人工、`status=parked`、未解决案例进 M6 队列 |
| 状态唯一源 | ascend-operator-workflow 的 task-state.md + evidence.json；其余单元无状态 |
| 强制归档 | 每轮 CSV、mlir、流水、定位报告、验证结论、commit 全部落入 `round_k/` |
| 仿真与实测分离 | 仿真收益只作定位/验证信号；收益结论只认 operator-perf-run + ascend-verdict 实测 |
| 归档即知识生产 | `round_k/` 产物同时是 M6 L3 回填的原料 |

## 3. 模块文档

- [M0 质量与白盒工具链](M0-quality-toolchain.md)：skill-lint 静态门禁、契约测试、账本与 evidence 校验
- [M1 出包与测试基座](M1-package-and-test.md)：用例标杆注册、分支回放出包、可复现环境、性能测试
- [M2 产物采集与达标判定](M2-artifact-and-verdict.md)：cache 归档、流水采集、verdict 判定与基线登记
- [M3 问题定位模组](M3-localization.md)：知识注入、证据分析、定位结论
- [M4 改 IR 验证模组](M4-ir-verification.md)：声明式管线、run ledger、仿真对比、复测回流
- [M5 开发与合入闭环模组](M5-development-and-merge.md)：开发、合入前检查、影响面、合入与蓝色回环
- [M6 知识库模组](M6-knowledge-base.md)：L1/L2/L3 分层、案例 schema、检索注入点、回填与反模式
