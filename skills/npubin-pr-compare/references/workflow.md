# npubin 跨 PR wheel 定位 — 详细流程

本文件是 `SKILL.md` 的展开版：环境准备、脚本参数、输出说明、二分排错。

## 1. 环境准备

在 Ascend 容器内执行（脚本会 `source $SETENV`，默认 `/data/setenv.bash`）：

```bash
export ASCEND_RT_VISIBLE_DEVICES=0
export SETENV=/data/setenv.bash          # CANN 环境
export WORK_ROOT=/data/<user>/npubin_compare/run_$(date +%Y%m%d_%H%M%S)
```

依赖：

- Python 3（脚本只用标准库）+ `python3 -m venv`。
- 测试仓依赖的 torch / torch_npu 等通过 `--system-site-packages` 继承。
- 每个 wheel 独立 venv，`pip install --no-deps --force-reinstall` 安装该 whl，
  避免 wheel 之间相互污染。
- 测试用例需能生成 profiler 输出（`torch_npu.profiler`）到 `./result_dir/`，
  才能得到性能列；没有 profiler 也能定位 npubin 变化。

## 2. 准备 wheel 清单

`wheels.tsv`（Tab 分隔，顺序即 PR 合并顺序，第一行为基线）：

```
# tag	prs	commit	whl_path
git0fc745aa	pr3016,pr3670	0fc745aa...	/path/to/xxx+git0fc745aa-...whl
git51d54818	pr3680		51d54818...	/path/to/xxx+git51d54818-...whl
```

- `tag` 用于 cache 目录 `cache_<tag>` 与性能目录 `<tag>/`，必须唯一。
- `prs` 可含逗号；写成 CSV 时脚本会自动加引号，不要手工拼 CSV。
- 示例见 `references/wheels.example.tsv`。

## 3. 一条命令跑完

```bash
bash scripts/run_pr_wheels.sh wheels.tsv '<pytest node id>' /path/to/test-repo
```

默认 `BISECT=1`：

1. 运行第 0 个与第 N-1 个 wheel，比较 npubin 状态。
2. 相同 → 直接结束，报告“无变化”。
3. 不同 → 在 `(lo, hi]` 二分找首个与 `f(lo)` 不同的 wheel，再以该边界为
   起点继续，直到所有变化边界找齐。

每跑完一个 wheel，脚本把 `./result_dir` 下新生成的 profiler 目录移动到
`$PERF_ROOT/<tag>/`，供综合表解析。

### 常用环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `WORK_ROOT` | 全部产物根目录 | `$PWD/npubin_compare_runs/<ts>` |
| `VENV_ROOT` | 每个 wheel 的独立 venv | `$WORK_ROOT/venvs` |
| `CACHE_ROOT` | cache 根目录（`cache_<tag>`） | `$WORK_ROOT/results` |
| `PERF_ROOT` | profiler 输出根目录 | `$WORK_ROOT/perf` |
| `BISECT` | `1`=两端+二分；`0`=全跑 | `1` |
| `SKIP_RUN` | `1`=不装/不跑，复用 cache | `0` |
| `FORCE_RUN` | `1`=即使 `SKIP_RUN=1` 也重跑 | `0` |
| `ASCEND_RT_VISIBLE_DEVICES` | 使用的 NPU | `0` |
| `PYTHON` | 建 venv 的解释器 | `python3` |
| `PERF_FILE_NAME` | profiler 明细文件名 | `kernel_details.csv` |
| `PERF_NAME_COL` | 行标识列 | `Name` |
| `PERF_SKIP_PREFIX` | 跳过的行名前缀（空=不过滤） | `acln` |
| `PERF_DURATION_COL` | 耗时列 | `Duration(us)` |
| `PERF_METRIC_COLS` | 透传到综合表的指标列（逗号分隔） | `aiv_vec_ratio,aiv_mte2_ratio,aic_mte2_ratio` |

`PERF_*` 组是 profiler CSV 格式适配层（在 `npubin_perf_summary.py` 生效，
`run_pr_wheels.sh` 会透传环境变量）：profiler 输出改名/换列时重映射即可，
无需改脚本；综合表的指标列随之动态生成。

全量采集性能（需要每个 wheel 都跑）：

```bash
BISECT=0 bash scripts/run_pr_wheels.sh wheels.tsv '<test_id>' /path/to/repo
```

只重算对比（复用旧 cache，不重装 wheel）：

```bash
SKIP_RUN=1 CACHE_ROOT=/old/results WORK_ROOT=/new/run \
  bash scripts/run_pr_wheels.sh wheels.tsv '<test_id>' /path/to/repo
```

## 4. 输出

全部产物在 `$WORK_ROOT/results/npubin_compare/`：

| 文件 | 内容 |
|---|---|
| `npubin_perf_summary.csv` | **最终单文件综合表**：npubin 分组/变化数 + 性能 |
| `npubin_bisect_report.md` | 变化边界表、实际运行顺序、端点结论 |
| `npubin_change_concise.csv` | 每 `(kernel,.ttir)` 一行，含等价 wheel 分组 |
| `npubin_change_report.md` | 基线/边界 wheel 的变化过程 |
| `npubin_change_by_wheel.csv` | 所选 wheel 的完整 md5 集合 wide 表 |
| `npubin_long.csv` | 每 (wheel, variant) 一行 |
| `npubin_summary_by_kernel.csv` | 按 kernel 聚合 |
| `npubin_pairwise.csv` | 以基线为准的逐 wheel 计数 |
| `bisect_log.txt` | 每次运行/比较轨迹 |
| `compare_stdout.txt` / `report_stdout.txt` / `perf_summary_stdout.txt` | 子脚本输出 |

`$WORK_ROOT` 下还有 `results/cache_<tag>/`、`logs/pytest_<tag>.log`、
`wheels.csv`、`run_meta.txt`、`perf/<tag>/`。

### 综合表列

```text
order,tag,prs,commit,whl_md5,npubin_group,npubin_vs_baseline,
npubin_changed_vs_prev,duration_us_mean,duration_us_min,duration_us_max,
duration_vs_baseline_pct,aiv_vec_ratio,aiv_mte2_ratio,aic_mte2_ratio,samples
```

- `npubin_group`：所有身份 md5 集合完全相同的 wheel 为同一组。
- `npubin_changed_vs_prev`：相对前一个 wheel 变化的身份数。
- 二分模式下未运行的 wheel：`npubin_vs_baseline=NO_CACHE`、性能列为空。
- 性能：profiler `kernel_details.csv` 的 `Duration(us)` 均值，过滤 `acln*`
  行，通常 10 个 active step。格式变化时用 `PERF_*` 适配变量重映射。

## 5. 单独使用子脚本

```bash
# 两个 cache 快速判定：退出码 0=SAME / 1=DIFF
python3 scripts/npubin_diff_count.py A=/cache/a B=/cache/b

# 自定义标签的完整对比
python3 scripts/npubin_compare.py A=/cache/a B=/cache/b -o wide.csv \
  --long-csv long.csv --summary-csv summary.csv --pairwise-csv pairwise.csv

# 变化过程报告
python3 scripts/npubin_change_report.py A=/cache/a B=/cache/b \
  --meta wheels.csv --md report.md --csv concise.csv

# 综合表
python3 scripts/npubin_perf_summary.py --wheels wheels.csv \
  --cache-root /results --perf-root /perf --out npubin_perf_summary.csv
```

## 6. 比较原理与约束

- **不能按 cache 目录名比较**：Triton cache key 含 `triton_key`，它指纹化
  compiler/backend/language 的 py 文件与 `libtriton`，两个 wheel 对同一
  kernel 同一配置生成的目录名必然不同。
- **配对身份**：`(kernel 名, 归一化 .ttir 的 sha256)`。`.ttir` 已包含
  autotune 的 constexpr，每个 autotune 配置自成一行；`loc("绝对路径")`
  归一化为末两级，移动测试仓不影响配对。
- **每 wheel 取值是 md5 集合**：同一身份在一个 wheel 内可能生成多个 npubin
  （如 `multibuffer=true/false`），集合相等才 `SAME`。
- **选项签名不参与配对**：只用于 long 表细分。否则选项默认值变化会被误判为
  `PARTIAL` 而不是真实的二进制变化 `DIFF`。
- **二分前提**：区间内状态不回退。`A → B → A` 且两端相同会漏检；需要
  `BISECT=0` 全跑复核。
- **先验证 md5 稳定性**：同一 wheel 跑两遍自比较必须全 `SAME`；若出现大量
  `DIFF`，说明 npubin 带构建时间戳/随机信息，需要改为语义比较。

## 7. 排错

| 现象 | 排查 |
|---|---|
| `python3 -m venv` 失败 | 确认容器内有对应 Python 与 venv 模块 |
| `pip install` 失败 | whl 路径/平台标签；可先手工装一次看报错 |
| pytest 失败 | 看 `logs/pytest_<tag>.log`；脚本仍会继续后续 wheel |
| npubin=0 | 测试未真正编译；确认 `TRITON_CACHE_DIR` 生效、用例命中 kernel |
| 综合表性能列为空 | `./result_dir` 无新 profiler 目录，或未用 `BISECT=0` |
| 综合表性能列为空（文件存在） | profiler 输出格式变化：用 `PERF_FILE_NAME`/`PERF_NAME_COL`/`PERF_DURATION_COL` 重映射后再跑 `npubin_perf_summary.py` |
| 端点 SAME 但怀疑中间变化 | 用 `BISECT=0` 全跑复核 |
| 全部 `PARTIAL` | 身份未对齐（`.ttir` 缺失/路径归一化异常），看 `npubin_long.csv` |
