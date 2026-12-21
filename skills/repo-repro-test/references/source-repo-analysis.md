# 源测试仓脚本总结（package.zip）

本文件总结 `package.zip` 中 triton-ascend 测试包的脚本结构、环境设置、用例拉取与输出方式，
并给出本模块的通用化映射。源包共 2526 个文件，核心是一条"编排 → 注册 → suite 脚本 → 环境/安装 →
执行 → 解析 → 报告"的流水线。

## 1. 分层结构

| 层 | 文件 | 职责 |
|---|---|---|
| 编排入口 | `test/framework.py` | CLI 参数、下载包、压缩上传到远端、创建 SSH 客户端、遍历 suite、汇总/发邮件 |
| 多机编排 | `test/multi_host_runner.py` | 按历史耗时 LPT 分片到多台服务器，逐台调用 `framework.py --report_type nosend`，最后合并 |
| suite 注册表 | `test/run_suite.py` | `suites` 字典把 suite 名映射到若干 `run_*.sh`；容器创建、包安装、执行、下载日志、解析 |
| 用例脚本 | `test/<suite>/run_*.sh` | 各 suite 自己的准备（clone 用例仓、pip install）与执行逻辑 |
| 环境 | `test/script/setenv.bash`、`setenv_npu_a*.bash` | source CANN 环境、代理、`TRITON_*` 变量 |
| 安装 | `test/script/pre_testcase.sh`、`check_package.sh` | 安装 CANN/PTA/triton_ascend wheel、清缓存、拷贝包 |
| 公共函数 | `test/common/common.sh` | 带重试的 clone、JUnit 多轮合并、性能数据提取 |
| 结果解析 | `test/script/analyse_xml.py`、`perf_statistics*.py` | JUnit → CSV/通过率/失败分类/用例粒度统计 |
| 重跑 | `test/script/extract_rerun.sh` | 从日志里抽取"精确重跑"命令，生成 `rerun_all.sh` |

## 2. 环境设置

源仓的环境是"多层叠加 + 大量隐式约定"：

1. `framework.py` 把 `WORKSPACE`、`HARDWARE_TYPE`、`PYTHON_USE_VERSION`、`PTA_USE_VERSION`、
   `TA_USE_VERSION`、`CANN_USE_ENV`、`PACKAGES_DIR`、`DEVICE_ID` 等作为 `extra_params`
   拼成 `KEY=VALUE` 前缀，逐条命令注入。
2. `run_suite.py` 在容器内执行：
   `source /etc/profile; source /root/.bashrc; export WORKSPACE=...; cd <test>; source script/setenv.bash; bash <run.sh>`。
3. `setenv.bash` source `CANN_USE_ENV`（默认 `/data/setenv.bash`），再导出
   `TRITON_ALWAYS_COMPILE=1`、`TRITON_DISABLE_FFTS=1`、`TRITON_PRINT_AUTOTUNING=1`。
4. `pre_testcase.sh` 按 Python 版本选择 `cp310/cp311/...` wheel，安装
   `torch/torchvision/torch_npu/triton/triton_ascend`，并清理
   `~/.triton/cache`、`/tmp/torchinductor_root`。
5. 各 suite 再 source `/data/set_proxy.bash`、设置 `PYTHONPATH`、`BASELINE_FILE`、
   `TRITON_CACHE_DIR`、`MOJO_Backend` 等私有变量。

**留存方式**：源仓只在日志里 `env` + `pip list`，没有机器可读的环境/版本快照；
版本信息散落在日志和 `version.info` 中，跨机复现时无法直接比对。

## 3. 用例拉取

- suite 脚本内用 `clone_with_retry <url> <branch> <dir> <retry> <interval>` 拉取外部用例仓，
  例如 `Customer_Kernels`、`mojo_opset`、`tilelang`。
- clone 带 `rm -rf` 防护（拒绝 `/`、`..`、含 `/` 的 dir）。
- 用例清单三种来源：`testcase.txt` / `test_list.txt`、脚本内 `find test_*.py`、
  或 `pytest --collect-only` 生成。
- 清单按行读取，忽略空行与 `#` 注释；支持 pytest node id（`file.py::test_func[param]`）。
- 外部可编辑清单优先于仓库内置清单（tilelang 的 `run_tests.sh` 是最接近通用化的实现）。

## 4. 执行模型

- 多设备：命名 FIFO 作为设备令牌池，`read -u 9 npu_id` 取卡，后台 `&` 执行，
  `wait` 收尾；`DEVICE_ID` 可覆盖默认卡列表。
- 每用例：`ASCEND_RT_VISIBLE_DEVICES=$npu_id timeout <n> pytest ... --junitxml=...`。
- 先拷贝 `script/template.xml` 占位，保证无产出时也有 XML。
- 重跑：`--reruns N --reruns-delay N --only-rerun "<错误关键词>"`。
- 失败分类关键词：掉卡、OOM、精度、ub overflow、MLIR 编译、RuntimeError、断言、性能劣化等。
- 部分脚本按 `test_*.py` 发现用例，部分按清单；并发粒度是"文件"或"用例"。

## 5. 输出与报告

每个 suite 在 stdout 打印一行 `Test Report:{...json...}`，包含
`start_time/duration/log_dir/total_tests/passed_tests/failed_tests/...`；
`run_suite.py` 用 `extract_result()` 抓取，再：
1. 下载 `root_<feature>.log` 与 `log_dir`；
2. 调用 `analyse_xml.py` 解析 JUnit，生成 CSV、失败分类、按 py/函数/参数三种粒度统计；
3. `parse_junitxml_files()` 汇总计数；
4. `framework.py` 生成汇总表、性能对比、邮件章节与附件 zip；
5. `multi_host_runner.py` 合并多机 JSON。

**留存缺口**：结果散落在容器日志、本地 report 目录、邮件附件；运行目录没有统一 ID；
环境/版本/commit 不是一等公民；硬编码了大量内网地址、代理、token 与路径。

## 6. 通用化映射

| 源仓做法 | 本模块 |
|---|---|
| `extra_params` 拼 `KEY=VALUE` | `env.vars` + `env.sources`，统一生成 preamble |
| `setenv.bash` / `/data/setenv.bash` | `env.sources` 列表（可多级） |
| `pre_testcase.sh` 装 wheel | `env.setup` 命令列表 + `setup_continue_on_error` |
| suite 内 `clone_with_retry` | `repos[]` + `update` + `commit` 固定 |
| `testcase.txt` / `test_list.txt` / find | `cases.file` / `cases.inline` / `cases.collect_command` |
| FIFO 设备池 | `cases.devices` + `cases.parallel` + `device_env_var` |
| `timeout` + `--reruns` | `cases.timeout` + `cases.reruns` + `rerun_filter` |
| `template.xml` 占位 | 每用例独立 `junit/*.xml`，无产出时回退 rc |
| `Test Report:` JSON | `results/summary.json` + `summary.csv` + `summary.md` |
| `analyse_xml.py` 失败分类 | `failure_patterns` + `failure_class` 列 |
| `extract_rerun.sh` | `rerun.sh` + `rerun` 子命令 + `parent_run.json` |
| 日志里 `env` / `pip list` | `env/env.json`、`env.raw.json`、`env/versions.json`、`env/repos.json` |
| 硬编码内网地址/token | 全部参数化；token 从 `GIT_TOKEN` 等环境变量读取，不落盘 |

## 7. 设计结论

源仓的核心价值是"套件注册 + 设备池 + 环境注入 + JUnit 汇总"；主要问题是环境与版本不可机读、
路径/凭据硬编码、结果目录不唯一。本模块保留前四项能力，用 manifest 把后三项变成显式输入，
并为每次运行生成一个自包含、可校验、可重跑的目录。
