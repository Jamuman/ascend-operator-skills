# 套件用例清单来源与快照漂移

本文件说明“用例清单从哪里来、为什么实际运行的用例可能少于预期”，用于在
`repo-repro-test` 中先确定覆盖范围再执行。示例中的仓库名、路径、容器一律为占位符。

## English Summary

A pipeline test suite's case list is not in the test repo; it is shipped inside the
pipeline package (`testcase.txt`) and resolved by `run_suite.py`. The test repo is
cloned at runtime. Different package snapshots ship different lists, so a "missing"
case is usually a selection difference. Verify the list and the runtime clone commit
before claiming coverage.

## 1. 清单解析链路

```text
package.zip
  test/run_suite.py                 # suites 表：feature_name → TestFile(runner, feature)
  test/<suite>/<runner>.sh          # 读取 testcase.txt、clone 用例仓、执行 pytest
  test/<suite>/testcase.txt         # 真正选择哪些用例
  （运行时）git clone <test repo>   # 用例代码不在 package.zip 中
```

关键事实：

1. `package.zip` 只包含框架、套件脚本和 `testcase.txt`，**不含用例仓代码**。
2. `run_suite.py` 里的套件名是别名，不是目录名。
3. 脚本在运行时按分支/commit 克隆用例仓，然后 `pytest $(cat testcase.txt)`。
4. 一个文件级条目会展开为该文件的全部参数化用例，不等于一个用例。

## 2. 执行前预检（必做）

```bash
# 1) 确认快照内的清单内容
sed -n '1,80p' <snapshot>/test/<suite>/testcase.txt

# 2) 确认 suites 映射
grep -n "<feature_name>" <snapshot>/test/run_suite.py

# 3) 确认 runner 的 clone 分支/commit 与执行命令
grep -nE "git clone|checkout|pytest|testcase" <snapshot>/test/<suite>/<runner>.sh

# 4) 清单条目能否被收集
cd <test_repo>
pytest --collect-only -q $(cat <snapshot>/test/<suite>/testcase.txt)
```

记录：快照名、`testcase.txt` 大小/时间、用例仓 commit。这些是覆盖范围的证据。

## 3. 快照漂移

不同流水线快照携带的清单可能不同（新增文件、删除条目、行数变化）。表现为：

- 用户指定的用例存在且能被收集，但不在本次 `testcase.txt` 中。
- 换一个快照后同一用例突然出现。

结论：**先归因到“未选择”，再排查环境**。不要因为用例没跑就重装依赖。

## 4. 需要单用例时

- 文件级条目 → 用 `::nodeid` 或 `-k` 缩小到具体参数组合。
- 需要全仓盘点时，用 `pytest --collect-only -q -o addopts= <dir>`，并注意
  `addopts`（如 `--reruns`）会影响收集/执行。
- 全仓用例数通常远大于套件清单子集；不要把子集数量当成仓库用例总数。

## 5. 环境变量与示例

| 变量 | 必填 | 说明 |
|---|---|---|
| `SNAPSHOT_DIR` | 是 | 解压后的流水线快照根目录 |
| `SUITE_NAME` | 是 | 套件目录名 |
| `FEATURE_NAME` | 是 | `run_suite.py` 中的套件别名 |
| `TEST_REPO_DIR` | 是 | 运行时克隆出的用例仓目录 |
| `TESTCASE_FILE` | 否 | 清单路径；默认 `$SNAPSHOT_DIR/test/$SUITE_NAME/testcase.txt` |

示例见 [env.example.sh](../assets/env.example.sh)，全部为占位符。
