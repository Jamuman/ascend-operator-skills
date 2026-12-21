---
name: repo-repro-test
description: 对任意代码仓执行可复现测试：声明式环境准备、拉取用例仓、批量执行 pytest/shell 用例，并完整留存环境变量、版本、commit、日志、JUnit 与汇总/重跑脚本。适用于 Ascend/Triton 多设备测试、外部用例仓回归、失败复现与跨机复跑。
when_to_use: 需要把一个测试仓（或外部用例仓）的用例在本机/容器内可复现地跑起来并留下环境与版本证据时；需要在多 NPU 上并行跑用例、按错误类型重跑、或把一次运行完整交接给他人复现时。
argument-hint: <manifest.json> [--out DIR] [--only PATTERN] [--dry-run]
allowed-tools: Read, Write, Edit, Bash, Glob, Grep
---

# repo-repro-test

把"环境设置 → 拉取用例 → 执行 → 输出报告"固化成一个 manifest 驱动的模块。
核心脚本只依赖 Python 标准库，命令通过 POSIX shell（bash/sh）执行。

## 何时使用

- 用例代码在外部仓（需要 clone/fetch、分支或 commit 固定）。
- 环境由若干 `source` 文件和 `export` 组成，需要原样留存。
- 需要多设备并行、单用例超时、失败重跑、JUnit 汇总。
- 需要把一次运行的环境变量、包版本、仓库 commit 与日志一起归档，并能重跑失败用例。

## 快速开始

```bash
# 1. 复制示例并修改 repo 地址 / 用例清单 / 环境文件
cp assets/manifest.example.json my-repro.json
cp assets/test_list.example.txt test_list.txt

# 2. 只做环境与版本快照（不跑用例）
python scripts/repro_test.py snapshot --manifest my-repro.json

# 3. 先看解析出的用例与工作目录
python scripts/repro_test.py run --manifest my-repro.json --dry-run

# 4. 正式执行
python scripts/repro_test.py run --manifest my-repro.json

# 5. 只重跑失败用例
python scripts/repro_test.py rerun --run-dir repro-runs/<run_id> --failed-only
```

Windows 下用 `py -3` 代替 `python`，并确保有 Git Bash/WSL 提供 `bash`。
完整字段见 `references/manifest-schema.md`，产物说明见 `references/outputs.md`。

## Manifest 要点

- `env.sources`：按顺序 `source` 的环境脚本（CANN、代理、venv 等）。
- `env.vars`：额外导出的变量（`WORKSPACE`、`FEATURE_NAME` 等）。
- `env.setup`：仓库就绪后的安装/清理命令（`pip install -e .`、清缓存）。
- `env.capture_commands`：需要留证的命令输出（如 `npu-smi info`）。
- `repos[]`：`url/branch/commit/dir/update`；token 只从环境变量读取，不写入 manifest。
- `cases`：`file`/`inline`/`collect_command` 三选一；`command` 支持
  `{case} {junit} {log} {run_dir} {repo} {python} {idx} {device}` 占位符。
- `cases.devices` + `cases.parallel`：设备放入独占池，同一设备不会被两个用例并发使用；
  默认写入 `ASCEND_RT_VISIBLE_DEVICES`（可用 `device_env_var` 改）。
- `failure_patterns`：日志关键词 → 失败分类，用于汇总与选择性重跑。

## 产物（每次运行一个目录）

```text
repro-runs/<name>_<timestamp>/
  manifest.snapshot.json      # 本次使用的完整配置（可脱离原 manifest 复跑）
  cases/cases.txt             # 实际执行的用例清单
  env/env.json                # 生效环境变量（密钥已脱敏）
  env/env.raw.json            # 仅 env.store_raw=true 时生成，权限 600
  env/env.repro.sh            # 可直接 source 的导出脚本
  env/versions.json           # Python/包版本、仓库 commit、采集命令
  env/repos.json              # HEAD/branch/dirty/remote
  logs/*.log                  # 逐用例日志
  junit/*.xml                 # 逐用例 JUnit
  results/summary.{json,csv,md} + raw_results.tsv
  rerun.sh                    # 按本次环境重跑
  provenance.sha256           # 产物完整性校验
```

## 复现原则

1. 先固定输入：repo 用 `commit` 或 `branch` 固定，用例清单归档到 `cases/cases.txt`。
2. 再固定环境：`env.json` 保留非敏感变量；需要精确重放密钥时显式开启 `store_raw`。
3. 最后固定执行：`rerun.sh`/`rerun` 子命令按原 cwd 与命令重放，输出到新目录并记录 `parent_run.json`。
4. 跨机复现时先对比 `env/versions.json` 与 `env/repos.json`，差异即不可复现风险点。

## 源仓总结

从 triton-ascend 测试包的 `framework.py → run_suite.py → run_*.sh → setenv/install → analyse_xml`
链路抽取的映射关系、环境分层与本模块的差异，见 `references/source-repo-analysis.md`。

当用例清单来自流水线包（`package.zip` 内的 `testcase.txt`、运行时才 clone 用例仓）、
且不同快照清单会漂移时，先用 `references/suite-case-list-provenance.md` 确认覆盖范围，
再执行；环境值示例见 `assets/env.example.sh`。
