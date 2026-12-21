# 输出目录与报告格式

每次 `run`/`rerun` 在输出根目录下创建 `<name>_<YYYYmmdd_HHMMSS>/`，目录自包含：

```text
<run_id>/
  README.md                  # 与 results/summary.md 相同的人类可读报告
  manifest.snapshot.json     # 本次完整配置，可直接作为 rerun 输入
  run_meta.json              # run_id/开始时间/主机/容器/repos 摘要
  parent_run.json            # 仅 rerun：指向原 run 目录
  cases/
    cases.txt                # 实际执行的用例清单（已过滤注释/空行）
    source.json              # 来源、cwd、repo 目录、总数
    collect.log              # 仅 collect_command 模式
  env/
    system.json              # 主机/平台/Python/argv/模块版本
    env.json                 # 生效环境变量（密钥脱敏）
    env.raw.json             # 可选：未脱敏环境，权限 600
    env.repro.sh             # 可直接 source 的导出脚本（密钥为注释）
    secret-keys.txt          # 被脱敏的键名
    versions.json            # Python 探测、pip 包版本、采集命令、repos、setup
    repos.json               # HEAD/branch/dirty/remote/last_commit/describe
    pip-freeze.txt / pip-list.txt / python.txt
    setup/NN.log             # setup 命令输出
    commands/NN_<cmd>.txt    # capture_commands 输出
    preamble.sh              # sources + vars 生成的 shell 前缀
  logs/NNN_<case>.log        # 逐用例标准输出/错误
  junit/NNN_<case>.xml       # 逐用例 JUnit（pytest 生成）
  results/
    raw_results.tsv          # idx/case/status/rc/seconds/attempts/device/log/junit/failure_class
    summary.csv              # 含 JUnit 计数，Excel 可直接打开
    summary.json             # 聚合 + 全部用例 + env/repos
    summary.md               # Markdown 报告
  rerun.sh                   # 按本次环境重跑（--failed 只跑失败）
  provenance.sha256          # 所有产物的 SHA256
```

## 状态定义

| status | 含义 |
|---|---|
| `passed` | 退出码 0 且 JUnit 无 failure/error |
| `failed` | 退出码非 0 或 JUnit 有 failure/error |
| `skipped` | JUnit 仅含 skipped |
| `timeout` | 触发 `cases.timeout`，进程树被终止 |
| `error` | runner 自身异常（见 `traceback` 字段） |

JUnit 不存在时回退到退出码：0 → passed，124 → timeout，其它 → failed，
此时 `junit_stats.total` 记为 1，不伪造用例明细。

## 聚合字段

`results/summary.json` 的 `aggregate`：

```json
{
  "total_cases": 10, "passed": 8, "failed": 1, "skipped": 1,
  "errors": 0, "timeout": 0, "other": 0,
  "junit_total": 42, "junit_passed": 40, "junit_failed": 1,
  "junit_skipped": 1, "junit_errors": 0,
  "seconds": 123.4, "success_rate": 80.0
}
```

`total_cases` 是清单条目数；`junit_*` 是 pytest 展开后的用例/参数化数量，两者不要混用。

## 失败分类

默认 `failure_patterns` 覆盖：掉卡、OOM、精度失败、ub overflow、MLIR 编译、
RuntimeError、缺文件、AssertionError、TypeError、ValueError、Aborted、
性能劣化、timeout。可在 manifest 中用 `[[关键词, 分类], ...]` 覆盖。
分类结果写入 `failure_class` 列（多个分类用 `;` 连接）。

## 复跑语义

- `bash rerun.sh`：按 `cases/cases.txt` 全量重放。
- `bash rerun.sh --failed`：从 `summary.json` 取 failed/error/timeout 重放。
- `python repro_test.py rerun --run-dir <dir> --failed-only`：
  优先加载 `env/env.raw.json` 恢复未脱敏环境；没有时加载脱敏版并告警。
- 重跑写入新的 `<old_run_id>_rerun_<timestamp>/`，并用 `parent_run.json` 建立追溯链。

## 与源仓输出对照

| 源仓输出 | 本模块对应 |
|---|---|
| `Test Report:{...}` 单行 JSON | `results/summary.json` |
| `root_<feature>.log` | `logs/*.log` |
| `logs/<suite>/*_results.xml` | `junit/*.xml` |
| `analyse_xml.py` 生成 CSV | `results/summary.csv` + `raw_results.tsv` |
| `summary.txt` | `results/summary.md` / `README.md` |
| `extract_rerun.sh` 生成 `rerun_all.sh` | `rerun.sh` + `rerun` 子命令 |
| 日志里的 `env` / `pip list` | `env/env.json` / `env/versions.json` |
