# M3 问题定位模组

> 依据：设计文档 4.1 M3 行、2.2 节点映射（优化点提取/问题定位）、3.5 检索设计与知识注入点。
> 依赖：M2（+ 知识库 L2，可空转）。
> 阶段：S3.1 知识注入 → S3.2 证据分析 → S3.3 定位结论。

## 1. 模块定位

把"未达标"变成"至少一个可验证的优化假设 + 证据链"。
承载流程图"优化点提取/问题定位"节点：输入 verdict 差距、mlir/cache、流水 trace，输出 `localization.md` 与假设草案。

## 2. 承载单元

| 单元 | 角色 | 说明 |
|---|---|---|
| ascend-optimize | 性能瓶颈主线 | 有效工作 / 关键路径 / Cube、Vector 空闲原因，选择算法、布局、访存、阶段划分、容量或调度方向 |
| ascend-debug | 故障型问题 | 精度差异、编译错误、启动阻塞、采集异常；最小复现与分层定位 |
| npubin-pr-compare | 回归二分 | 性能回退时在 PR / wheel 序列上二分定位 npubin 变化的 commit |
| ascend-knowledge | L1 领域知识 | API 约束、硬件约束、错误码、源码关系（按需） |
| [ascend-case-bank](../../skills/ascend-case-bank/SKILL.md) | L2 经验知识 | query：症状 + 算子 / 版本过滤 → Top-K 相似案例与历史失败方案 |

## 3. 输入内容框架

| 输入 | 格式 | 来源 |
|---|---|---|
| 判定差距 | verdict.json：cases[].improvement_pct / status、summary、notes | M2 S2.3 |
| 性能原始数据 | `round_k/perf.csv`（或原始 profiler 明细） | M1 S1.4 |
| mlir 产物 | `round_k/cache/*.mlir` + `cache_index.json`（path / sha256） | M2 S2.1 |
| 流水 | `round_k/trace/`（事件绑定 IR 与真实指令） | M2 S2.2 |
| 基线 / 身份上下文 | manifest.json（case_id、wheel、分支 commit）、identity 记录 | 编排层 / M1 |
| 领域知识查询 | 症状关键词或 API 名 → ascend-knowledge（按需，不强制） | L1 |
| 经验案例检索 | `case_bank.py query --text <症状> --operator <op> --version <v> --top-k 5` | M6 / L2 |

## 4. 输出内容框架

| 产物 | 位置 | 内容框架 |
|---|---|---|
| localization.md | `round_k/localization.md` | 首行：症状与根因一句话摘要（回填用）；其后分段：症状与量化差距、证据链（每项引用产物路径 / digest + 指标）、根因、候选优化点（≥1，含预期收益）、历史相似案例（case_id + outcome）、适用边界、置信度、未解问题 |
| 假设草案 | 进入 M4 的 proposal 输入 | `{attempt_id, hypothesis, expected_gain, evidence_refs[], knowledge_refs[]}` |

定位报告骨架（示例，不是强制模板）：

```text
# 定位结论: <case_id>

症状: <Cube 空闲率 >60%、流水断流...>
证据:
- 指标/产物引用: <cache_index path 与 sha256、trace 事件、IR 段位置>
根因: <一句话>
候选优化点:
1. <方向> 预期 <收益区间> 依据 <证据引用>
历史案例: <case_id (effective|failed)>
适用边界: <shape、版本、前置条件>
未解问题: <unknowns>
```

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S3.1 知识注入 | verdict=FAIL 且进入内循环 | case_bank query（症状 + context）；ascend-knowledge 按需查约束 | Top-K 结果（可为空；空则记录 "no matching cases" 入 unknowns） | 查询失败或为空 → 不阻塞，标注后继续 S3.2 |
| S3.2 证据分析 | 有 perf.csv、cache_index、trace | ascend-optimize 分析有效工作 / 关键路径 / 空闲；故障型转 ascend-debug；回归型 npubin-pr-compare 二分 | 形成证据链与候选根因 | 证据不足或采集异常 → 转 ascend-debug，或回 M2 补产物 |
| S3.3 定位结论 | 证据链成形 | 写 localization.md；产出 ≥1 个可验证假设草案 | 至少 1 个可验证假设（有预期收益与适用边界） | 无可行假设 → case status=parked，写未解决案例（M6 队列），转人工 |

循环计数规则：

- 每进入 S3.3 一次，单用例内循环假设计数 +1；超过 N → 转人工、`status=parked`、进未解决队列。
- 外循环轮次超过 M 同理停止并汇总。
- 计数与状态由 ascend-operator-workflow 维护，并落入 evidence.json 的 attempt / intent。

M3 → M4 转换：≥1 个可验证假设草案 → 进入 [M4](M4-ir-verification.md) S4.1；无假设 → 停在 S3.3 转人工。

## 6. 需要收集的信息

- 目标：case_id、算子、shape/dtype、版本、目标阈值与差距。
- 性能：步骤耗时、空闲率（Cube / Vector / MTE）、关键路径、等待与同步占比、profiler 质量说明。
- IR 证据：cache_index 中的 .mlir path / sha256、相关 IR 段位置、lowering 阶段。
- 流水证据：trace 事件名、与 IR 段或指令的对应。
- 回归定位（可选）：npubin 变化 commit 列表、bisect_log。
- 知识：Top-K 案例 id、相似度、历史 outcome（effective / failed）、适用边界。
- 约束查询：ascend-knowledge 返回的 API 或硬件约束与来源节点。
- 假设：初步方案、预期收益、验证方式（改 IR 仿真或复测）。
- 未解：unknowns、被排除方向及理由。

## 7. 能力与控制边界

能力：

- 多来源证据归并（性能、IR、流水、回归、知识）。
- 知识注入：相似案例候选根因、历史失败方案预警。
- 输出可验证假设草案供 M4。

控制边界：

- 本模块只读分析：不改代码、不改 IR、不改产物。
- 仿真证据只用于定位，不作为实机性能结论。
- 不把知识库相似案例直接当根因结论（需本地证据支持）。
- 不跨用例扩大范围；不把"采用某指令、动态调度或增加 buffer"本身当作优化目标。
- npubin 二分依赖同条件 wheel 序列；不满足时不得下结论。
- 内循环假设数与外循环轮次上限外置；超限转人工，不无限循环。
- ascend-knowledge 按需调用，不强制查 KG，不负责执行实验。
