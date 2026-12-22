---
name: ascend-ir-verify
description: 改 IR 验证管线：dump→改→重编→仿真→对比的声明式步骤执行器，逐步写 run ledger（cmd/退出码/耗时/产物 sha256），失败即停；方法论沿用 ascend-environment/ascend-simulate，本单元把手工编排变成白盒可回放管线。
when_to_use: 当定位出瓶颈后需要在真实开发前"改 IR 验证优化方案"、需要把改IR-编译-仿真-对比串成可回放管线、或需要产出验证报告（仿真收益+复测实测）时使用。触发词包括"改 IR 验证"、"改ir跑仿真对比"、"验证优化方案收益"。
argument-hint: "--pipeline <pipeline.json> [--ledger ir_verify_ledger.json] [--dry-run]"
arguments:
  - pipeline
  - ledger
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
---

# 改 IR 验证管线（dump→改→重编→仿真→对比）

承载流程图"改 ir 验证优化方案"节点：把定位结论（ascend-optimize）给出的方案，
在开发动代码之前用"改 IR + 仿真对比"闭环成已验证方案。编译/仿真方法论
（override、dump 特化、晚 IR 手改校准）属于 ascend-environment / ascend-simulate，
本单元提供的是把这些步骤**串起来并留痕**的管线执行器。

## 何时使用

- 定位出优化点后，先改 IR（不写代码）验证收益假设。
- 需要一份可回放、逐步留痕的验证记录（后续复测与 L3 回填的输入）。
- 内循环里"换假设重入"时，从本节点重放管线。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `--pipeline` | 是 | 步骤声明 JSON（模板见 `assets/pipeline.example.json`） |
| `--ledger` | 否 | 运行账本输出（默认 `ir_verify_ledger.json`） |
| `--dry-run` | 否 | 只打印步骤计划与产物期望，不执行 |

步骤字段：`name/ cmd / timeout_s / expect_rc / expect_contains / artifacts`；
`workdir` 声明工作目录，产物路径相对它。

## 快速执行

```bash
# 1) 依模板写 pipeline.json（命令来自 ascend-environment 的编译管线与 ascend-simulate 的仿真入口）
# 2) 先 dry-run 核对步骤与产物期望
python3 scripts/run_ir_verify.py --pipeline pipeline.json --dry-run
# 3) 实跑（逐步写 ledger，失败即停）
python3 scripts/run_ir_verify.py --pipeline pipeline.json --ledger <round_dir>/ir_verify_ledger.json
```

## 目标产物

1. `ir_verify_ledger.json`：每步 `cmd/rc/wall_seconds/expect_ok/artifacts[{path,size,sha256}]` + 终态 OK/FAIL。
2. 对比产物（compare.json 等，按 pipeline 声明）：仿真收益结论，供"回流测试"复测（operator-perf-run）与开发决策。

## 关键约束

- 管线只负责执行与留痕：编译/仿真的正确性由 ascend-environment/ascend-simulate 的方法论约束，本单元不重复其规则。
- 仿真窗口不作实机结论：收益仅是"值得复测"的信号，复测必须回到 operator-perf-run 实测。
- 声明式优先：改流程 = 改 pipeline.json（节点顺序/阈值/期望产物），不改执行器。
- 失败即停 + 每步写账本：任何一步中断，ledger 已保留到失败步（断点续跑依据）。

## 校验清单

- [ ] dry-run 计划覆盖 dump→改→重编→仿真→对比五段（至少 compile/simulate/compare 三步）。
- [ ] 实跑后 ledger 每步有 rc 与耗时，产物有 sha256。
- [ ] compare 产物（compare.json）有原始 vs 改后的量化收益字段。
- [ ] FAIL 时 ledger.failed_step 已记录，且未继续执行后续步骤。
