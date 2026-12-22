# M2 产物采集与达标判定

> 依据：设计文档 4.1 M2 行、2.2 节点映射（性能数据、mlir、时序图/流水、是否达标）。
> 依赖：M1。
> 阶段：S2.1 产物归档 → S2.2 流水采集 → S2.3 达标判定。

## 1. 模块定位

把 M1 的测试结果转成三类可追溯产物——性能判定（verdict.json）、IR/bin（`cache/` + `cache_index.json`）、流水（`trace/`）——并给出达标结论。
判定 PASS 则外循环转到 M5；FAIL 则内循环转到 M3。

## 2. 承载单元

| 阶段 | 单元 | 职责 |
|---|---|---|
| S2.1 | [ascend-cache-collect](../../skills/ascend-cache-collect/SKILL.md)（scripts/collect_cache.py） | 从 TRITON_CACHE_DIR 归档 .mlir/.npubin/.ttir 到 `round_k/cache/` 并写索引 |
| S2.2 | ascend-simulate | 采集流水、原始与 bin 产物，事件绑定 IR 与真实指令 |
| S2.3 | [ascend-verdict](../../skills/ascend-verdict/SKILL.md)（scripts/verdict.py） | 本次 CSV 与基线按阈值出 verdict.json；基线注册表登记 |
| 对照方法论 | ascend-benchmark（scripts/summarize_timings.py） | 同条件性、计时窗口、预热与采样、profiler 任务映射与 PMU 质量核对；离线汇总 |
| 复测支撑 | operator-perf-run | 复测沿用同一套隔离机制 |

## 3. 输入内容框架

| 输入 | 格式 | 来源 | 必填 |
|---|---|---|---|
| 本次性能 CSV | `perf_<repo>_<run_id>.csv`；列名适配 `--case-col/--kernel-col/--dur-col`（默认 case/kernel/duration_us） | M1 S1.4 | 是 |
| 基线 | `--baseline` CSV 或 `--registry` baselines.json（default_csv、default_threshold、cases{case:{csv,sha256,captured_at,threshold}}） | M1 S1.1 / 合入后登记 | 是 |
| 阈值 | `--threshold`（默认 5.0，百分点改善）或注册表 threshold / default_threshold | S1.1 | 是 |
| 精度护栏（可选） | `--accuracy` JSON：case→status 映射，或 `{"cases":[{case,status}]}`，或列表 | 精度回归用例结果 | 否 |
| TRITON_CACHE_DIR | 用例隔离 cache 目录 | M1 S1.4 | 是（S2.1） |
| mlir 与用例 | cache 内 .mlir 或 dump.mlir | S2.1 | 是（S2.2） |

## 4. 输出内容框架

| 产物 | 生产者 | 内容框架 |
|---|---|---|
| cache/ | collect_cache.py | 与源 cache 同构的产物副本（.mlir/.npubin/.ttir） |
| cache_index.json | collect_cache.py | `{generated_at, cache_dir, count, copied, files:[{path, suffix, size, sha256, copied_to}]}` |
| trace/ | ascend-simulate | 原始流水、bin 产物、事件与 IR 段 / 真实指令的绑定 |
| verdict.json | verdict.py judge | `{generated_at, verdict, threshold_pct, cases:[{case, baseline_us, current_us, improvement_pct, threshold_pct, status}], summary:{compared, pass, fail, no_baseline}, accuracy:[{case,status}], notes[]}` |
| baselines.json | verdict.py baseline | 注册表：default_csv / default_threshold + cases{case:{csv, sha256, captured_at, threshold}} |

判定语义：

- 键 = case 列值；kernel 列非空时为 `case::kernel`；同键多行取耗时均值。
- `improvement_pct = (baseline - current) / baseline * 100`（耗时越低越好）。
- 阈值查找顺序：键 → 键的 case 部分 → 注册表 default_threshold → `--threshold`。
- PASS 条件：`improvement_pct >= threshold_pct` 且精度护栏无非 pass 状态。
- `NO_BASELINE`：无基线行；仅 `--require-baseline` 时计入 FAIL。
- 退出码：0 PASS / 1 FAIL / 2 输入错误。

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S2.1 产物归档 | 测试完成且隔离 TRITON_CACHE_DIR 存在 | `collect_cache.py --cache-dir <cache> --out <round_k>`（可先 `--dry-run`） | cache_index.json 落盘且 count>0，每项 size/sha256 完整；源 cache 未被修改 | count=0（未匹配后缀或无产物）→ 告警并写 unknowns（NO_ARTIFACTS），回查 S1.4 是否真正编译 |
| S2.2 流水采集 | 有 mlir（cache/ 或 dump.mlir）与用例 | 按 ascend-simulate 准备入口并采集 / 解释 | 流水事件与 IR、真实指令绑定完成；原始与 bin 产物入 trace/ | 采集异常 → 记 unknowns 并转 ascend-debug；不得用仿真结果替代实机结论 |
| S2.3 达标判定 | perf.csv + 基线 / 注册表 + 阈值 | `verdict.py judge --current ... --baseline/--registry ... --out round_k/verdict.json`（可加 `--accuracy`、`--require-baseline`） | exit 0：verdict=PASS 且 accuracy 无失败项 | exit 1（FAIL）→ 进入 M3 S3.1；exit 2 → 修输入后重跑 S2.3 |
| 基线登记（合入后） | 新基线 CSV | `verdict.py baseline --registry baselines.json --case <id> --csv <csv> [--threshold]` 或 `registry.py set-baseline` | sha256 与 captured_at 已登记 | 登记失败 → 不更新基线，保留旧值 |

模块转换（M2 出口）：

| 条件 | 去向 |
|---|---|
| verdict=PASS 且精度护栏通过 | 外循环：进入 [M5](M5-development-and-merge.md) S5.2 合入前检查（或外循环先继续下一用例 / 下一轮） |
| verdict=FAIL | 内循环：进入 [M3](M3-localization.md) S3.1 问题定位 |
| 无基线 / 列不符 | 回 [M1](M1-package-and-test.md) S1.1 补基线或修列适配 |

## 6. 需要收集的信息

- 判定输入身份：本次 CSV 路径与 sha256、基线 CSV 路径与 sha256、注册表版本、阈值来源（用例级 / 默认）与取值。
- 逐用例：case、baseline 与 current 耗时均值、improvement_pct、threshold_pct、status。
- 汇总：compared / pass / fail / no_baseline；accuracy 失败项；notes（如非正基线）。
- 产物索引：cache_index.json 的 count / copied 与逐文件 suffix、size、sha256。
- 流水：trace 产物清单、事件绑定信息、仿真窗口边界（仅定位用）。
- 评分质量前提（由 ascend-benchmark 方法论保证）：同条件计时窗口、预热与采样、profiler 任务映射与 PMU 质量。
- 异常：NO_ARTIFACTS、无基线用例、列名不匹配等 unknowns。

## 7. 能力与控制边界

能力：

- 离线判定（不读设备或环境），可随时重放；退出码即门禁。
- 列名可适配（`--*-col`）；基线注册表带 sha256 与日期版本化。
- 只读归档 cache 产物（复制不移动）；流水事件绑定 IR 与指令。

控制边界：

- ascend-verdict 不做统计显著性检验、不扩测样本；采样与同条件性由 ascend-benchmark 与 operator-perf-run 保证。
- 仿真窗口不等于实机性能，仅作定位与方案验证信号。
- 不做基线采集（归 M1）；不做瓶颈分析（归 M3）。
- verdict.json 是唯一判定结论；不得用未过阈值的口头判断宣称达标。
- 基线 CSV 不复制进注册表（引用 + sha256）；轮次归档保存当时基线副本。
- PASS 也需核对精度护栏；未提供精度结果时只能按性能判定，并在 notes 中注明未验证项。
