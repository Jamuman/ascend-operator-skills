---
name: operator-perf-run
description: 在 Ascend 容器内串行运行一个或多个算子性能测试仓（可选先编译安装被测包），归档结果、与基线对比分析劣化/优化，并总结失败原因与日志地址。
when_to_use: Use when the user wants to run or analyze one or more operator performance test repos (e.g. zj high-priority suite / Customer_Kernels) on the Ascend server/container, optionally rebuilding the triton-ascend package first. Trigger phrases include "跑 zj 性能用例", "zj 全量性能测试", "跑算子性能测试", "算子性能回归", "性能劣化分析", "性能对比基线", "分析 zj 性能结果", "总结 zj 失败用例原因", "跑 Customer_Kernels", "zj 高优先级算子", "批量跑几个算子仓性能", "在 Ascend 容器跑 zj 高优先级算子性能套件并出报告", "生成性能对比报告", "先编译再跑性能".
argument-hint: "[server] <container> <workspace> <repo_dir1,repo_dir2,...>"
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

## Inputs
- `$server`：Ascend 服务器 IP。**默认 `90.90.93.32`**。
- `$container`：执行容器名。**必填**（不设默认）。
- `$workspace`：测试工作区根目录（含 `triton_ascend`）。**必填**。
- `$repos`：一个或多个待测仓的 suite 目录，**逗号分隔**，**必填**（如 `/data/.../suiteA,/data/.../suiteB`）。每个目录需包含 `run_fun_test.sh`、`test_list.txt` 和基线 CSV；git 地址/分支从 `run_fun_test.sh` 的 `clone_with_retry` 配置读取。多个目录按给定顺序**串行**执行。
- 凭据：SSH 用户名/密码由用户当场提供，**不得写入 Skill 或 memory**。

## Goal
对 `$repos` 中的**每个**仓（以目录 basename 作为 repo 标签）产出：
1. `zj_perf_archive_<repo>_<date>.csv`：全量性能归档（对比结果、失败原因、日志地址、复现元信息）。
2. `zj_failed_cases_<repo>_<date>.csv`：失败用例专表（原因 + 劣化算子 + 日志 + XML）。
3. `zj_perf_regression_<repo>_<date>.csv`：仅劣化/优化项。
4. `zj_perf_analysis_<repo>_<date>.md`：分析报告（同时复制到本地桌面）。
最后在 `$workspace` 生成一份跨仓汇总 `zj_perf_summary_<date>.md`。

## 硬约束（Rules）
- **所有命令、用例运行必须在容器内执行**（`docker exec $container ...`），不得直接在宿主机跑测试。
- **确认策略**：克隆代码、跑用例（写 `cache/`、`logs/`、`result_dir/`）、写归档/报告**默认直接执行**，无需逐次确认；**仅重大操作需先确认**——编译并覆盖安装/升级包、删除非本次生成的已有目录或文件、修改环境配置（如 CANN/代理/全局 git 配置）。
- 只读探查（`ls`、`cat`、`grep`、`git log`）可直接执行。
- 多个仓**串行**执行，避免 NPU 资源争抢影响性能数据。
- 性能判定规则：`|测试-基线| <= 3us` 或 `|比值| <= 2%` → **波动**；比值 `>2%` → **劣化**；比值 `<-2%` → **优化**；缺基线/缺测试 → 特殊情况1/2。
- 不得把密码写入文件或 memory。

## Steps

### 1. 连接环境与包来源决策（含可选编译安装）
1a. SSH 连接 `$server`，确认容器运行：`docker ps --format '{{.Names}}' | grep $container`。
1b. 容器内确认：`/data` 已挂载、`/dev/davinci*` 数量、已安装 `triton`/`triton_ascend` 版本。
1c. **询问被测包来源**（二选一）：
   - **使用已安装包**：记录版本，不编译。
   - **可选：先编译安装**（重大操作，需用户明确许可）：
     1. 确认目标分支（如 `https://github.com/Jamuman/triton-ascend/tree/sync/1126`）及与当前 CANN/torch_npu 的兼容性。
     2. 在容器内克隆该分支到工作目录，按仓库编译脚本（如 `compile.sh` / `build.sh` / `setup.py bdist_wheel`）编译。
     3. 将产物输出到 `pr` 目录（默认 `/data/<user>/pr`），并 `pip install` 安装。
     4. 校验：`pip show triton-ascend`、`python -c "import triton"`，记录新版本号与 commit。
1d. 对 `$repos` 中每个仓，若已有完整结果，**询问该仓是重跑还是复用现有结果分析**。

**Success criteria**：
- SSH 可达，容器名匹配。
- 记录 NPU 设备与 triton/triton_ascend 版本。
- 已获得“包来源”答复；若选择编译，已记录新版本/commit 且安装校验通过。
- 已获得每个仓“重跑/复用”的明确答复。

### 2. 逐个仓克隆测试代码（串行）
对 `$repos` 中每个 suite 目录（按顺序）执行：
1. 从该目录 `run_fun_test.sh` 的 `clone_with_retry` 行解析 git 地址、分支、目标目录名。
2. 在容器内：
```bash
cd <suite_dir>
source /data/set_proxy.bash
git config --global http.sslverify false
rm -rf <target_dir>
git clone <repo-url> -b <branch> --depth 2 <target_dir>
```
> 注：`rm -rf <target_dir>` 仅清理该仓的克隆目标目录（脚本自身行为）；若该目录含用户改动，先确认。

**Success criteria**：
- 每个仓 `git log --oneline -1` 有输出，记录 commit SHA 与分支。
- `test_list.txt` 引用的文件存在。

### 3. 设置 WORKSPACE 并后台运行 run_fun_test.sh（逐仓串行）
对每个仓：
1. 检测空闲 NPU 卡（`npu-smi info` 或 `/dev/davinci*`），据此设置并发（脚本默认 NPU 4/2/3；自动检测则通过 `DEVICE_ID` 传入）。
2. 后台启动：
```bash
cd <suite_dir>
export WORKSPACE=$workspace
nohup bash run_fun_test.sh > zj_run_<repo>_<date>.log 2>&1 &
```
3. 等该仓完成后再启动下一个仓。

**Success criteria**：
- 日志出现 `Detected N Ascend devices` 与多条 `[INFO] Activated ...`。
- `run_fun_test.sh` 进程存在。

### 4. 轮询至完成并校验产出（逐仓）
用远端等待循环分段轮询（避免本地长 `sleep`）：
```bash
docker exec $container bash -c 'for i in $(seq 1 27); do pgrep -f run_fun_test.sh >/dev/null || { echo DONE; break; }; sleep 20; done'
```
完成后检查该仓：
- `$workspace/test/logs/<repo>/summary.txt`（总数/成功/失败/耗时）。
- `<suite_dir>/npu_performance_summary.csv`（含 `compare_result`）。
- 各用例 `.log` 与 `_results.xml`。

**Success criteria**：
- 进程结束，`perf_statistics_ext_v2.py` 已运行（日志末尾 `test_performance_comparison PASSED`）。
- `npu_performance_summary.csv` 非空，`summary.txt` 有统计。

### 5. 生成归档 CSV 并做劣化/优化对比分析（逐仓）
对每个仓：
1. 以 `npu_performance_summary.csv` 为基础，新增列：
   - 复现元信息：`run_date`、`triton_ascend_version`、`triton_version`、`torch_npu_version`、`cann_version`、`repo_branch`、`repo_commit`、`baseline_file`、`npu_devices`、`container`、`workspace`。
   - 失败信息：`test_status`（通过/失败/超时）、`fail_reason`、`log_file`。
2. 解析该仓日志目录下的 `*.xml` 判定失败：
   - 真实失败：`<testcase>` 含 `<failure>/<error>`，原因多为 `test_common.py` 的 `pytest.fail("存在性能劣化")`。
   - 超时：XML 仍是模板（含 `2026-06-01T06:06:06` 或 `autotest.optest_fast_pipeline`），说明 pytest 被 1000s `timeout` 终止，按“文件级超时”记录。
   - caseid 映射：`classname.replace('.', '/') + '.py::' + name`。
   - 日志地址：`$workspace/test/logs/<repo>/<safe_name>.log`。
3. 生成 `zj_perf_archive_<repo>_<date>.csv` 与 `zj_failed_cases_<repo>_<date>.csv`（一行一个失败用例：caseid/状态/原因/劣化算子明细/日志/XML）。
4. 按 3us/2% 规则统计 `compare_result`，生成 `zj_perf_regression_<repo>_<date>.csv`（仅劣化/优化，按变化率排序），并按 caseid 汇总劣化算子明细。

**Success criteria**：
- 归档行数与 `npu_performance_summary.csv` 一致，新增列齐全。
- 失败专表行数 = 真实失败用例数 + 超时文件数，且每条都有 `log_file`。
- 劣化/优化计数与归档表一致，明细可追溯到具体 kernel 与数值。

### 6. 生成分析报告（逐仓 + 汇总，桌面 + 测试目录）
1. 每个仓生成 `zj_perf_analysis_<repo>_<date>.md`：运行信息、用例统计、性能对比统计、失败用例原因汇总（含日志地址）、劣化项、优化项、特殊情况、结论建议。写入该仓 suite 目录并复制到本地桌面。
2. 在 `$workspace` 生成 `zj_perf_summary_<date>.md`：各仓的用例数/失败数/劣化数/优化数/波动数及主要劣化项，便于横向对比。

**Success criteria**：
- 每个仓的报告在测试目录与本地桌面均存在。
- 汇总报告覆盖所有仓，含失败原因与日志地址入口。

## 注意事项
- 常见“失败”并非功能问题：多数是内置性能劣化门禁；超时用例会留下模板 XML，需单独识别。
- CSV 可能带 UTF-8 BOM（表头 `\ufeff`），读取时需 `lstrip('\ufeff')`。
- 复杂命令经 `ssh → docker exec bash -c` 传递时注意引号嵌套；复杂逻辑可本地写脚本经 `docker exec -i ... python3 -` 执行。
- 轮询不要用长 `sleep`，改用远端 `pgrep` 循环 + 工具超时分段等待。
- 多仓串行时，每仓完成后先归档，再启动下一仓，避免结果目录互相覆盖。
- 若选择编译安装，务必在报告中记录新包版本与 commit，避免与基线版本混淆。
