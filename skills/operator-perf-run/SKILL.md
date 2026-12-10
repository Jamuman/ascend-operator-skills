---
name: operator-perf-run
description: 在 Ascend 容器内串行运行一个或多个算子性能测试仓（可选先编译安装被测包），归档结果、与基线对比分析劣化/优化，并总结失败原因与日志地址。
when_to_use: Use when the user wants to run or analyze one or more operator performance test repos (e.g. a high-priority suite / Customer_Kernels) on an Ascend server/container, optionally rebuilding the triton-ascend package first. Trigger phrases include "跑性能用例", "全量性能测试", "算子性能回归", "性能劣化分析", "性能对比基线", "分析性能结果", "总结失败用例原因", "批量跑几个算子仓性能", "生成性能对比报告", "先编译再跑性能".
argument-hint: "<server> <container> <workspace> <repo_dir1,repo_dir2,...>"
arguments:
  - server
  - container
  - workspace
  - repos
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

# 算子性能测试仓执行与分析

在指定 Ascend 服务器的 Docker 容器内，**串行**运行一个或多个算子性能测试仓（每个仓对应一个 suite 目录，内含 `run_fun_test.sh`、`test_list.txt`、基线 CSV），收集结果归档，与基线对比判定劣化/优化，总结失败原因与日志地址，并生成分析报告。可选先按指定分支编译安装 `triton-ascend` 包。

## 何时使用

- 需要在 Ascend 容器内跑一个或多个算子性能测试 suite，并给出劣化/优化结论。
- 需要把测试结果与基线对比，定位失败用例与劣化算子，产出可归档的 CSV/Markdown。
- 需要先按指定分支编译安装被测包，再跑性能测试。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$server` | 是 | Ascend 服务器地址（IP/主机名），无默认值，由用户提供 |
| `$container` | 是 | 执行容器名，无默认值 |
| `$workspace` | 是 | 测试工作区根目录（含 `triton_ascend`） |
| `$repos` | 是 | 一个或多个待测仓的 suite 目录，逗号分隔；每个目录需含 `run_fun_test.sh`、`test_list.txt` 与基线 CSV |
| `$pkg_dir` | 否 | 编译产物输出目录，默认 `$HOME/pr` |
| 凭据 | 是 | SSH 用户名/密码由用户当场提供，**不得写入 Skill、脚本或 memory** |

## 目标产物

对 `$repos` 中每个仓（以目录 basename 作为 repo 标签）产出：

1. `perf_archive_<repo>_<date>.csv`：全量性能归档（对比结果、失败原因、日志地址、复现元信息）。
2. `perf_failed_cases_<repo>_<date>.csv`：失败用例专表（原因 + 劣化算子 + 日志 + XML）。
3. `perf_regression_<repo>_<date>.csv`：仅劣化/优化项。
4. `perf_analysis_<repo>_<date>.md`：分析报告。
5. `$workspace/perf_summary_<date>.md`：跨仓汇总。

## 高层流程

1. **连接环境与包来源决策**：确认容器、设备与已装包版本；询问使用已装包还是先编译安装。
2. **逐仓克隆测试代码**：从各 suite 的 `run_fun_test.sh` 解析 git 地址/分支并克隆。
3. **设置 WORKSPACE 并后台运行**：检测空闲卡，`nohup bash run_fun_test.sh`，多仓串行。
4. **轮询至完成并校验产出**：远端 `pgrep` 循环轮询，检查 `summary.txt` 与 `npu_performance_summary.csv`。
5. **归档 CSV 与对比分析**：按劣化判定规则统计，生成归档/失败/回归表。
6. **生成分析报告**：逐仓报告 + 跨仓汇总。

详细的命令、CSV 列定义、失败判定、报告模板与注意事项见 [执行细则](references/workflow.md)。

## 关键约束

- 所有命令与用例运行必须在容器内执行（`docker exec $container ...`），不得在宿主机直接跑测试。
- 多个仓**串行**执行，避免 NPU 资源争抢影响性能数据。
- 克隆、跑用例、写归档/报告默认直接执行；**编译覆盖安装、删除既有目录/文件、修改环境配置**等重大操作需先确认。
- 凭据不落盘、不入 memory。
- 代理/环境变量按目标环境配置；如项目提供代理脚本（如 `source /data/set_proxy.bash`，存在时）先 source，不存在则跳过。

## 校验清单

- [ ] 归档行数与 `npu_performance_summary.csv` 一致，复现元信息列齐全。
- [ ] 失败专表每条都有 `log_file`，真实失败与超时分别标注。
- [ ] 劣化/优化计数与归档表一致，可追溯到具体 kernel 与数值。
- [ ] 每个仓报告与跨仓汇总均已落盘。
- [ ] 若编译安装，报告记录了新包版本与 commit。
