# 采集指南（员工经验与 wiki 抽取）

## 员工经验采集（source=expert）

访谈/复盘按模板字段提问，按下面优先级采集——**失败方案最值钱**：

1. `symptom`：当时看到什么现象（空闲率、断流、慢的具体量化）。
2. `context`：算子、shape、dtype、版本——检索过滤就靠这四个字段。
3. `root_cause`：怎么找到根因的（用了什么证据：流水哪个事件、IR 哪一段）。
4. `attempts`：**试过但失败的方案及原因**（每条 approach/outcome=failed/why），然后再要有效的。
5. `solution`：最终 IR 改法与 commit。
6. `validation`：收益数据与精度结论。
7. `applicability`：什么条件下这套经验适用/不适用。

采集后 `add` 入库，confidence 由提供者自评（high/medium/low）。
批量抢救性采集建议：`list --source expert` 先看已有覆盖，避免重复访谈。

## wiki 文档抽取（source=wiki）

流程：解析文档 → 按案例/小节切分 → 抽取到模板 schema → `add` 入库 →
人工抽检置信度（建议每批抽 10%）。抽取产物的 `confidence` 初始不超过
medium（未经本轮实证），`timestamp` 记抽取时间。

## 循环回填（source=loop_archive）

由 `backfill` 从轮次归档自动组装，不人工：案例来自
`verdict.json`（validation+置信度）、`localization.md`（root_cause 取首行）、
`proposal.json`（attempts/solution）、`manifest.json`（case/operator/version/commit）。
回填案例是"原始素材"，归档齐整度决定质量——轮次归档越规范，知识越准。

## 与循环的接合点（检索注入）

| 注入点 | 用法 |
|---|---|
| 问题定位 | `query --text <症状> --operator <op> --version <v>` 取 Top-K 相似案例作候选根因 |
| 改 IR 验证 | 命中案例的 `solution.ir_change` 与 attempts 收益区间作参考 |
| 合入前检查 | 反模式：本轮改动命中某 failed attempt 的 approach 即告警 |
| 循环超限 | parked 用例进"未解决案例队列"，定向找员工补采 |
