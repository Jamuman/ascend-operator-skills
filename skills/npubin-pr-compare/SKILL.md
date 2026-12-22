---
name: npubin-pr-compare
description: 在一组按 PR 顺序排列的 triton-ascend wheel 上，先比较首尾 npubin，再二分定位所有 npubin 变化的 commit，并合并 profiler 性能输出单个综合表；不依赖 agent 交互。
when_to_use: 当需要在多个 triton-ascend PR wheel 之间定位哪个提交开始改变 npubin 二进制、同时查看对应算子性能时使用。触发词包括“npubin 变化”“哪个 PR 改了 npubin”“跨 wheel 对比 npubin”“二分定位 PR”“npubin 性能综合表”。
argument-hint: "<wheels.tsv> <test_id> <repo_dir>"
arguments:
  - wheels
  - test_id
  - repo_dir
allowed-tools:
  - Bash
  - Read
  - Write
  - Edit
---

# 跨 PR wheel 的 npubin 变化定位与性能汇总

在 Ascend 容器内，用有序的 triton-ascend wheel 清单跑同一个用例；默认只跑
首尾两个 wheel，若 npubin 不同则二分定位每个变化边界；最后把 npubin 状态与
profiler 性能合并成一个 CSV。

## 何时使用

- 有一批按 PR 合并顺序构建的 wheel，想知道**从哪个 PR 开始** npubin 变了。
- 想知道变化 wheel 的性能是否同步变化。
- 不想为每个 wheel 都跑一遍（PR 多时耗时线性增长）。

## 输入

| 参数 | 说明 |
|---|---|
| `$wheels` | Tab 分隔清单：`tag<TAB>prs<TAB>commit<TAB>whl_path`，第一行是基线 |
| `$test_id` | pytest node id，例如 `tests/.../test_x.py::test_y[case]` |
| `$repo_dir` | 测试仓根目录（pytest 在此目录执行） |

环境变量：`WORK_ROOT`、`VENV_ROOT`、`CACHE_ROOT`、`PERF_ROOT`、
`BISECT=1/0`、`SKIP_RUN=1`、`ASCEND_RT_VISIBLE_DEVICES`，以及 profiler CSV
格式适配变量 `PERF_FILE_NAME` / `PERF_NAME_COL` / `PERF_SKIP_PREFIX` /
`PERF_DURATION_COL` / `PERF_METRIC_COLS`（默认对应 `kernel_details.csv` 的
`Name` / `acln*` 过滤 / `Duration(us)` / 三个 ratio 列），详见
`references/workflow.md`。

## 快速执行

```bash
bash scripts/run_pr_wheels.sh "$wheels" "$test_id" "$repo_dir"
```

一条命令完成：建独立 venv → 装 wheel → 跑用例 → 收集 `TRITON_CACHE_DIR`
与 profiler 输出 → 首尾比较/二分 → 生成报告和综合表。

## 文件

```
SKILL.md
agents/openai.yaml
references/workflow.md          # 环境、参数、原理、排错、已验证结论
references/wheels.example.tsv   # 清单示例
scripts/run_pr_wheels.sh        # 端到端入口（默认二分）
scripts/npubin_compare.py       # 核心比较：wide/long/summary/pairwise
scripts/npubin_diff_count.py    # 两 cache 快速判定，退出码供二分使用
scripts/npubin_change_report.py # 变化过程 + 等价分组报告
scripts/npubin_perf_summary.py  # npubin 状态 + 性能 → 单文件综合表
```

`npubin_diff_count.py` / `npubin_change_report.py` / `npubin_perf_summary.py`
通过 `import npubin_compare` 共享身份规则，需与 `npubin_compare.py` 同目录。

## 输出（`$WORK_ROOT/results/npubin_compare/`）

| 文件 | 内容 |
|---|---|
| `npubin_perf_summary.csv` | **最终单文件综合表**：npubin 分组/变化数 + 性能 |
| `npubin_bisect_report.md` | 变化边界、实际运行顺序、端点结论 |
| `npubin_change_concise.csv` | 每个 `(kernel,.ttir)` 身份一行，含等价 wheel 分组 |
| `npubin_change_report.md` | 基线/边界 wheel 的变化过程 |
| `npubin_change_by_wheel.csv` | 所选 wheel 的完整 md5 集合表 |
| `bisect_log.txt` | 每次运行与比较轨迹 |

## 定位逻辑

1. 跑 `f(0)` 与 `f(N-1)`，相同则无变化。
2. 不同则在 `(lo,hi]` 二分：`f(lo)==f(mid)` 则 `lo=mid`，否则 `hi=mid`；
   收敛得到首个变化 wheel。
3. 以该边界为起点重复，得到所有变化边界；复杂度 `O(K·log N)`。

## 关键约束

- 跨 wheel 配对身份是 `(kernel, 归一化 .ttir)`；每个 wheel 的值是该身份下
  npubin md5 的**集合**，集合相等才算 SAME。
- 编译选项签名不参与配对，避免选项默认值变化被误报为 PARTIAL。
- 二分假设区间内状态不回退；若可能 `A→B→A`，用 `BISECT=0` 全跑复核。
- 性能取 profiler `kernel_details.csv` 的 `Duration(us)` 均值（过滤 `acln*`，10 个 active step）。
  profiler 输出格式变化时，用 `PERF_*` 适配变量重映射文件名/列名/过滤前缀/指标列，无需改脚本。
- 二分模式下未运行的 wheel 在综合表中标为 `NO_CACHE`、性能列为空；需要
  完整性能时用 `BISECT=0`。

详细步骤、环境准备与排错见 `references/workflow.md`。
