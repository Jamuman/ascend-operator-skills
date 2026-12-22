---
name: operator-perf-run
description: 在 Ascend 容器内用指定 triton-ascend wheel 和算子性能测试仓执行性能用例，只产出本次测试的性能 CSV，不做基线对比、不做结果分析、不写报告。
when_to_use: Use when the user provides a triton-ascend wheel and a performance test repo/suite on an Ascend server and wants this run's operator performance CSV only. Trigger phrases include "跑性能用例", "用这个 wheel 跑性能", "产出性能 csv", "算子性能数据采集", "多卡并行跑性能", "不要基线对比", "只出本次性能结果".
argument-hint: "<server> <container> <workspace> <wheel> <suite_dir>"
arguments:
  - server
  - container
  - workspace
  - wheel
  - suite_dir
allowed-tools:
  - Bash(ssh:*)
  - Bash(docker:*)
  - Bash(scp:*)
  - Bash(ls:*)
  - Read
  - Write
  - Edit
  - TaskCreate
  - TaskUpdate
  - TaskList
---

# 算子性能测试执行（仅产出性能 CSV）

在指定 Ascend 服务器的 Docker 容器内，用用户给定的 `triton-ascend` wheel 和性能测试仓执行用例，只收集**本次运行**的性能数据并产出 CSV。不做基线对比、不判定劣化/优化、不生成分析报告。

## 何时使用

- 已有明确的 wheel 包和测试仓目录，只需跑出本次性能 CSV。
- 需要多卡并行加速，同时保证每张卡空闲、性能数据不受干扰。
- 不希望复用旧 cache/profiling，也不希望与基线或上一次结果混在一起。
- 先看执行计划再决定是否实跑（dry-run：只做只读检查与发现，产出计划，不装 wheel、不改环境、不执行用例）。
- 循环/批量场景中复用已确认的发现结果（suite profile），输入未变时不重复人工确认。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$server` | 是 | Ascend 服务器地址 |
| `$container` | 是 | 执行容器名 |
| `$workspace` | 是 | 本次运行的独立工作目录（cache、日志、产出都放这里） |
| `$wheel` | 是 | 待测 `triton-ascend` wheel 路径 |
| `$suite_dir` | 是 | 容器内的性能测试仓目录 |
| `$testcases` | 否 | 用例清单（txt 路径或 `-k` 过滤），可覆盖仓内默认清单 |
| `$dry_run` | 否 | `dry_run=1` 时只做只读检查与发现，产出执行计划；不安装 wheel、不修改 `setenv.bash`、不建 cache/profiling 目录、不执行用例 |
| 凭据 | 是 | SSH 用户名/密码由用户当场提供，**不得写入 Skill、脚本或 memory** |

## 目标产物

只产出：

1. `$workspace/perf_<repo>_<run_id>.csv`：本次运行的性能结果（用例、算子/kernel、耗时、设备、run_id、版本等）。
2. 每用例的原始日志与 profiling 目录，便于追溯。
3. `$workspace/suite_profile.json`：用户确认过的发现结果（执行脚本、用例清单及 md5 fingerprint），供后续运行复用。
4. dry-run 模式额外产出 `$workspace/plan_<run_id>.md`：执行计划（执行脚本、用例清单、空闲卡分配、将要执行的命令、预期 CSV 路径）；**dry-run 不产出性能 CSV**。

**不产出**基线对比列、劣化/优化判定、失败分析报告或跨仓汇总。

## 高层流程

1. **确认环境与输入**：容器、NPU 使用情况、已装包版本；确认给定 wheel 与测试仓。
2. **安装/校验 wheel，并确保 `bishengir-compile` 与 wheel 一致**：不一致时从 wheel 解压 `triton/backends/ascend/bishengir/bin`，在 `script/setenv.bash` 中前置到 `PATH`。
3. **发现脚本与用例清单（suite profile 复用）**：按测试仓名在仓内脚本中定位对应的 `git clone` 与执行脚本，从脚本解析用例 txt；允许用户直接指定清单或子集。
   - 存在 `$workspace/suite_profile.json` 且其 md5 fingerprint（执行脚本与用例清单）与当前一致 → 直接复用，不再询问；
   - 无 profile 或 fingerprint 不一致 → 列出候选请用户确认，确认后写入 suite_profile.json（含 runner、清单、md5、确认时间），本轮及后续运行复用。
4. **隔离 cache/profiling 并多卡并行执行**：本次运行使用独立 `TRITON_CACHE_DIR` 和 profiling 输出目录；按空闲卡并行，避开已被占用的卡。
5. **汇总本次性能 CSV**：复用仓内性能统计脚本或直接收集 `kernel_details.csv`，合并为一份性能 CSV。
6. **dry-run 停在发现之后**：`dry_run=1` 时完成第 1–3 步的只读部分（含 wheel 版本核对但不安装），输出执行计划后结束，跳过安装、setenv 修改、执行与汇总。

详细的命令、发现规则、并行与隔离策略见 [执行细则](references/workflow.md)；仓内脚本与用例清单可用 [discover_suite.sh](scripts/discover_suite.sh) 辅助定位，`bishengir` 可用 [ensure_bishengir.sh](scripts/ensure_bishengir.sh) 解压校验。

当测试仓是流水线套件（用例清单由 `testcase.txt` 决定、测试仓运行时 clone），或需要只跑性能入口并用套件自带 `perf_statistics.py` 汇总时，见 [套件级性能运行](references/kimi-suite-perf.md)。环境值与路径通过环境变量提供，示例见 [env.example.sh](assets/env.example.sh)。

## 关键约束

- 所有命令与用例必须在容器内执行（`docker exec $container ...`）。
- **不硬编码** `run_fun_test.sh` / `test_list.txt` 等固定文件名，按仓内容发现；发现结果先与用户确认再执行。
- 用例清单保持灵活：可以是仓内清单，也可以是用户给的子集或自定义划分；有歧义时先确认。
- **不读取、不导出基线**，不输出对比结论；只保留本次测试数据。
- 每次运行/每个用例使用独立 cache 与 profiling 目录，运行前清理，避免相互影响。
- 可以多卡并行，但只使用空闲卡；性能测试期间不要与其他任务共用同一张卡。
- 安装 wheel、覆盖 `setenv.bash`、删除目录等操作先确认。
- **dry-run 严格只读**：不 `pip install`、不修改 `setenv.bash`、不建/删 cache 与 profiling 目录、不启动用例进程；计划文件写入 `$workspace`。
- **suite profile 过期即弃**：fingerprint 不一致（脚本或清单被改动）时必须重新确认，禁止静默沿用过期 profile。
- 凭据不落盘、不入 memory。

## 校验清单

- [ ] `pip show triton-ascend` / `import triton` 与给定 wheel 版本一致。
- [ ] `bishengir-compile` 来自给定 wheel（或已确认无需更新）。
- [ ] 执行脚本与用例清单已与用户确认。
- [ ] `TRITON_CACHE_DIR`、profiling 输出目录每次运行唯一且已清理。
- [ ] 只使用空闲 NPU 卡，并行度不超过空闲卡数。
- [ ] 产出 CSV 行对应本次运行，不含基线列、无对比结论。
- [ ] dry-run 模式下未发生任何写操作（无 wheel 安装、无 setenv 修改、无用例执行），计划文件已落盘。
- [ ] 复用 suite profile 时已实际重算 md5 并与 profile 一致；不一致时已重新确认并更新 profile。
