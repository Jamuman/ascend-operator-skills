---
name: ascend-verdict
description: 算子性能达标判定器与基线注册表：输入本次性能 CSV 与基线（或注册表），按阈值输出机器可判定的 verdict JSON 门禁（是/否/差距/逐用例明细），可选精度护栏；基线带 sha256 与日期版本化管理，供双循环编排消费。
when_to_use: 当用户需要判定"本次性能是否达标"、对比基线出机器可读结论、建立或更新基线注册表、或在优化循环的合入门禁中消费判定结果时使用。触发词包括"达标判定"、"性能门禁"、"对比基线出 verdict"、"更新基线注册表"。
argument-hint: "judge <current.csv> [--baseline base.csv] [--registry reg.json] [--threshold 5.0] [--out verdict.json]"
arguments:
  - current
  - baseline
  - registry
  - threshold
  - out
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
---

# Ascend 算子性能达标判定（verdict 门禁）

对 operator-perf-run 产出的本次性能 CSV 与基线做同口径对比，按阈值输出 verdict JSON。
本 skill 是优化循环图中"是否达标"节点的承载单元：编排器只消费 verdict=PASS 的轮次；
verdict 同时是知识库 L3 回填的输入之一。不做基线采集（基线 CSV 由 operator-perf-run
跑出）、不做瓶颈分析（ascend-optimize 负责）。

## 何时使用

- 已有本次性能 CSV 与基线 CSV（或已建基线注册表），需要"是否达标"的机器可读结论。
- 优化循环外环：合入前需要性能门禁 + 精度护栏一起判定。
- 需要登记/查询某个用例的基线（CSV 路径、sha256、采集日期、阈值）。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `--current` | 是 | 本次性能 CSV（operator-perf-run 产出） |
| `--baseline` | 否 | 基线 CSV；与 `--registry` 的 `default_csv` 二选一 |
| `--registry` | 否 | 基线注册表 JSON（逐用例 csv/阈值，见下） |
| `--threshold` | 否 | 默认达标阈值（百分点改善，默认 5.0） |
| `--case-col/--kernel-col/--dur-col` | 否 | CSV 列名适配（默认 `case`/`kernel`/`duration_us`） |
| `--accuracy` | 否 | 精度护栏 JSON（case→status 映射或列表；非 pass 即 FAIL） |
| `--require-baseline` | 否 | 无基线的用例按 FAIL 处理（默认仅记 NO_BASELINE） |
| `--out` | 否 | verdict JSON 路径（默认 stdout） |

键口径：`case` 列的值为键；`kernel` 列非空时键为 `case::kernel`；同一键多行取耗时均值。
耗时越低越好，`improvement_pct = (base-current)/base*100`，过阈即 PASS。

## 快速执行

```bash
# 判定（基线为单 CSV）
python3 scripts/verdict.py judge --current perf_<repo>_<run_id>.csv \
  --baseline baseline.csv --threshold 5.0 --out verdict.json

# 登记/更新某用例基线（注册表含 sha256 与日期，可版本化追溯）
python3 scripts/verdict.py baseline --registry baselines.json \
  --case <case_id> --csv baseline.csv --threshold 5.0

# 查看注册表
python3 scripts/verdict.py show --registry baselines.json
```

判定退出码：0 = PASS，1 = FAIL（含精度护栏不过），2 = 输入/IO 错误——编排器以退出码做门禁。

## 目标产物

1. `verdict.json`：`verdict`、逐用例 `baseline_us/current_us/improvement_pct/threshold_pct/status`、`summary`、`accuracy` 失败项、`notes`。
2. 基线注册表条目：`csv` 路径、`sha256`、`captured_at`、可选 `threshold`。

## 关键约束

- 不做统计显著性检验，不扩测样本；采样与同条件性由 ascend-benchmark 的方法论与 operator-perf-run 的隔离保证，本单元只消费现成 CSV。
- 不读取任何环境/设备，纯离线计算；可随时重放。
- 列名不硬编码：profiler 输出格式变化时用 `--*-col` 重映射。
- 基线注册表里记录的是"谁在何时用什么 CSV 做基线"，不复制 CSV 本体；CSV 变动应通过重新登记更新。

## 校验清单

- [ ] verdict.json 已落盘，`summary` 的 compared = pass + fail + no_baseline。
- [ ] 无基线用例的状态为 NO_BASELINE（或 --require-baseline 下计入 FAIL）。
- [ ] 退出码与 verdict 一致（PASS=0 / FAIL=1）。
- [ ] 基线登记后 `show` 可见 sha256 与 captured_at。
