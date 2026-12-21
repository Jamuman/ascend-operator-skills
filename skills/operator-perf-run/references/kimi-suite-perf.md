# 套件级性能运行（kimi_operator_cases 模式）

本文件补充“测试仓是一个流水线套件、用例清单由套件清单决定”的场景。示例中的
服务器、容器、路径、代理、凭据一律用占位符，实际值由用户或目标 agent 的环境配置
（环境变量 / 记忆）提供，**不写入 Skill**。

## English Summary

For pipeline-style suites (suite alias resolved by `run_suite.py`, case list shipped
in `testcase.txt`, test repo cloned at runtime), run only the perf entry point, then
use the suite's own `perf_statistics.py`. Collect profiler artifacts rather than
stdout. Baseline rows match on exact `(Name, Input Shapes, Input Data Types)`; a
mismatch prints `GPU data not available` and is not a run failure.

## 1. 先确认清单来源，再宣称覆盖

套件名（如 `kimi_operator_cases`）通常只是 `run_suite.py` suites 表里的一个别名，
不是目录。链路固定为：

```text
package.zip/test/run_suite.py
  → TestFile("<runner>.sh", "<feature_name>")
  → FEATURE_NAME=<feature_name> bash <runner>.sh
  → runner 读取 testcase.txt
  → 运行时 git clone 测试仓（用例代码不在 package.zip 里）
  → pytest 展开参数化用例
```

因此“某个用例没跑”的第一嫌疑是**所用的 testcase.txt 版本没有列出它**，而不是环境坏。
不同流水线快照的 `testcase.txt` 内容不同（行数、条目都可能变化）。运行前：

```bash
# 在快照目录内确认清单，而不是凭记忆
sed -n '1,80p' <snapshot>/test/<suite>/testcase.txt
```

- 一行 = 一个 pytest 目标；文件级条目会展开成该文件的**全部**参数化用例，不是一个用例。
- 需要单个参数组合时用 `::nodeid` 或 `-k` 过滤。
- 记录清单来源快照名与文件大小/时间，作为覆盖范围证据。

**English:** verify the shipped `testcase.txt` first; a missing case usually means
it was not selected, not that the environment failed.

## 2. 只跑性能入口

套件脚本通常先做全量 accuracy。只取性能时，直接从测试仓根目录调用 perf 用例：

```bash
cd <test_repo>
PYTHONPATH=. <backend_env> TRITON_CACHE_DIR=$PWD/cache/<run_id> \
  pytest -sv <perf_test_file>::<perf_case>
```

要求：

- `TRITON_CACHE_DIR` 每次运行独立，运行前清理。
- `PYTHONPATH=.` 让仓内模块可导入。
- 后端选择变量（示例名 `MOJO_Backend`）按套件脚本原值设置，不要自创。
- 先 `pytest --collect-only -q <target>` 确认能收集，再跑真实用例。

**English:** call the perf test node directly from the repo root; keep an isolated
cache dir and mirror the suite's backend env var.

## 3. 用套件自带统计脚本产出 CSV

**边界**：本 Skill 默认只产出本次性能 CSV。仅当用户明确要求套件自带的基线汇总
（例如“输出性能结果表”“按套件口径给结论”）时才运行 `perf_statistics.py`；
否则跳过本节，直接收集本次 `kernel_details.csv`。

性能用例本身只写 profiler 产物（如 `result_dir/**/kernel_details.csv`），不打印汇总表。
用套件脚本汇总，不要自己解析 stdout：

```bash
cd <test_repo>
GPU_PERFDATAFILE=<suite>/<baseline>.csv \
  pytest <suite>/../script/perf_statistics.py
```

产物通常为：

- `npu_performance_summary.csv`：本次 NPU 实测。
- `merged_performance_comparison.csv`：NPU 与基线合并对比。

判据（按套件脚本定义）：`npu * 0.9 <= gpu` 记为 Passed。

**English:** run the suite's `perf_statistics.py` with `GPU_PERFDATAFILE`; read the
two generated CSVs instead of parsing test stdout.

## 4. 基线与“GPU data not available”

基线按 `(Name, Input Shapes, Input Data Types)` **精确匹配**。当内核名、blockdim、
dtype 字符串发生变化（例如基线 `..._dhu_blockdim128` vs 新 `..._dhu_blockdim64`，
`32757` vs `FLOAT`），行会显示 `GPU data not available`，即使算子实际已运行。

处理方式：

1. 先确认该行确有 NPU 耗时（说明执行成功）。
2. 把这类行标为“基线不可比 / baseline unavailable”，不要写成失败或劣化。
3. 需要可比结论时，用**同配置**重新采集基线；不要跨配置强行对齐。

**English:** unmatched baseline keys are a comparability problem, not an execution
failure; report NPU-only or re-collect a same-config baseline.

## 5. 环境变量与示例

| 变量 | 必填 | 说明 |
|---|---|---|
| `SUITE_DIR` | 是 | 套件目录（含 runner 与清单） |
| `TEST_REPO_DIR` | 是 | 运行时 clone 出的测试仓目录 |
| `PERF_TEST_FILE` | 是 | 性能用例文件 |
| `PERF_CASE` | 是 | 性能用例 node id |
| `BASELINE_CSV` | 是 | 套件基线性能文件 |
| `RUN_ID` | 否 | cache/日志命名；默认时间戳 |
| `BACKEND_ENV` | 否 | 套件要求的后端选择变量，按 runner 原值 |

示例见 [env.example.sh](../assets/env.example.sh)。所有值都是占位符，复制后按目标
环境填写；凭据与内网地址不要提交到技能目录。
