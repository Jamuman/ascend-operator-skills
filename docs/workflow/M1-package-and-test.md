# M1 出包与测试基座

> 依据：设计文档 4.1 M1 行、4.2 排序第 1（P0、起点）、2.2 节点映射（确定用例标杆、基于分支出包、环境准备/测试代码、测试）。
> 依赖：无（起点）。
> 阶段：S1.1 用例标杆注册 → S1.2 出包 → S1.3 环境准备 → S1.4 测试。

## 1. 模块定位

循环的输入与执行基座：确定"优化哪个用例、标杆是什么"，产出可测试的 wheel 与可复现环境，跑出本次性能 CSV。
不做基线对比与判定（M2）、不做产物归档（M2）、不写结论报告。

## 2. 承载单元

| 阶段 | 单元 | 职责 |
|---|---|---|
| S1.1 | [ascend-benchmark-registry](../../skills/ascend-benchmark-registry/SKILL.md)（scripts/registry.py） | 待优化用例清单、优先级、状态、基线引用管理；导出循环工作队列 |
| S1.1 基线采集 | operator-perf-run + ascend-verdict baseline | 跑出基线 CSV 并登记 sha256、日期、阈值 |
| S1.2 | triton-ascend-replay-package（+ triton-ascend-commit-batch-build） | 分支 cherry-pick 回放出包 |
| S1.3 | repo-repro-test + ascend-environment | 可复现测试环境、环境快照、身份核对 |
| S1.4 | [operator-perf-run](../../skills/operator-perf-run/SKILL.md) | 指定 wheel + 用例 → 本次性能 CSV |

## 3. 输入内容框架

| 输入 | 格式 | 来源 | 必填 |
|---|---|---|---|
| 用例标杆注册表 | `cases.json`：`{"cases":[{case_id, test_id, suite?, priority, status, threshold_pct?, baseline?}]}` | S1.1 建立与维护 | 是 |
| 基线与阈值 | 基线 CSV（`perf_<repo>_<run_id>.csv`）+ `threshold_pct`（默认 5.0） | 基准版本上 operator-perf-run 跑出 | 是（active 用例） |
| 分支与回放参数 | repo、server、bisect_dir、out、branch、base、source、`sync_trailer`（默认 Stage3-Original） | 调用方 | 是（S1.2） |
| 环境声明 | manifest / profile、目标 wheel、测试仓 | repo-repro-test / ascend-environment | 是（S1.3） |
| 测试参数 | wheel 路径、用例清单（`$testcases`）、`dry_run`、suite 目录 | S1.1 的 test_id + 调用方 | 是（S1.4） |
| suite profile（可选复用） | `suite_profile.json`：runner_script、runner_md5、testcases{kind,value,md5}、confirmed_at | 首次确认后写入 `$workspace` | 否 |

## 4. 输出内容框架

| 产物 | 生产者 | 内容框架 |
|---|---|---|
| cases.json | registry.py | cases[]：case_id、test_id、suite、priority（P0..P3）、status（candidate/active/done/parked）、threshold_pct、baseline{csv, sha256, captured_at}、notes；按 priority、case_id 排序 |
| queue.json | registry.py export | `{exported_at, count, cases[]}`（按 status / priority 过滤的工作队列） |
| wheel 与构建记录 | triton-ascend-replay-package | wheel 文件名含 sha8；config.sh 已恢复；diff 为空 |
| 环境快照 | repo-repro-test | manifest.snapshot.json、rerun.sh、provenance.sha256、日志与 JUnit |
| 身份记录 | ascend-environment | capture_identity.py 输出：Python、发行包 metadata、文件 SHA |
| perf CSV | operator-perf-run | `perf_<repo>_<run_id>.csv`：用例、算子/kernel、耗时、设备、run_id、版本等；不含基线列与判定结论 |
| 每用例日志与 profiling 目录 | operator-perf-run | 每用例原始日志、profiling 输出 |
| suite_profile.json | operator-perf-run | runner_script、runner_md5、testcases、confirmed_at |
| plan_<run_id>.md | operator-perf-run（`dry_run=1`） | 执行计划：执行脚本、用例清单、空闲卡分配、将执行命令、预期 CSV 路径 |

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S1.1 用例标杆注册 | 有候选用例（case_id、test_id） | `registry.py init/add`；基线跑出后 `set-baseline`，`set-status active`；`export` 出队列 | 至少 1 条 `status=active` 且 baseline 的 csv/sha256/captured_at 已登记、`threshold_pct` 已定；case_id 唯一 | 无基线 → 先在基准版本实跑基线再 set-baseline；重复 case_id → 拒绝，改用 set-* |
| S1.2 出包 | 分支与 base/source、bisect_dir、sync_trailer（未知时先 trailer census） | replay-package 回放流程，产出 wheel | success artifacts 三件全满足：diff 为空；wheel 名含 sha8；config.sh 已恢复 | trailer 不符 / L 定位为空 → 重跑 census 确认 sync_trailer；分支异常 → 修复后重试 |
| S1.3 环境准备 | 环境声明 + 目标 wheel | repo-repro-test 复现环境；ascend-environment 核对 JIT / IR 阶段 / override / lowering / launcher ABI | manifest.snapshot.json、rerun.sh、provenance.sha256 落盘；身份核对完成 | 环境或身份不匹配 → 记 unknowns，停在 S1.3 修复，不得跳过直接测试 |
| S1.4 测试 | wheel + 用例清单（suite_profile 命中复用，未命中确认后写入）+ `$dry_run` | 先 `dry_run=1` 产 `plan_<run_id>.md` 核对（严格只读）；确认后实跑：独立 TRITON_CACHE_DIR 与 profiling 目录，空闲卡并行 | 非 dry-run 模式产出 `perf_<repo>_<run_id>.csv`，行仅本次运行、无基线列与对比结论；隔离 cache 存在；未使用非空闲卡 | 无空闲卡 / 版本不符 → 计划阶段即暴露；用例失败 → 记日志与退出码并写 unknowns |

M1 → M2 转换：perf CSV + 隔离 TRITON_CACHE_DIR + suite_profile.json + manifest 就绪 → 进入 [M2](M2-artifact-and-verdict.md) S2.1。

## 6. 需要收集的信息

- 用例：case_id、test_id、suite、priority、status、阈值、基线 sha256 与 captured_at。
- 出包：repo、分支与 commit、sync_trailer、wheel 路径与 sha8、构建日志、config.sh 恢复状态、diff 是否为空。
- 环境：Python / 编译器 / 发行包身份（capture_identity）、manifest 快照、IR lowering 阶段与 launcher ABI、provenance sha256。
- 测试：run_id、wheel 版本、用例清单、suite_profile fingerprint、空闲卡与并行度、每用例耗时行、原始日志、profiling 目录、TRITON_CACHE_DIR 路径。
- 门禁：每阶段 evidence.json 与退出码。
- 异常：unknowns（环境不匹配、无空闲卡、用例失败原因）。

## 7. 能力与控制边界

能力：

- 声明式用例与基线管理、工作队列导出。
- 分支回放出包与成功产物自检。
- 可复现环境快照与身份记录。
- 隔离 cache / profiling 的多卡并行性能测试。

控制边界（不可越过）：

- operator-perf-run 只产 CSV：不做基线对比、不做劣化或优化判定、不写分析报告（属 M2）。
- `dry_run=1` 严格只读：不安装 wheel、不改 `setenv.bash`、不建或删 cache 与 profiling 目录、不执行用例。
- 只使用空闲 NPU 卡，并行度不超过空闲卡数。
- suite profile fingerprint 不一致必须重新确认，禁止静默沿用过期 profile。
- 凭据由用户当场提供，不落盘、不入 memory。
- 基线 CSV 与阈值必须留档（sha256 登记）；出包不得跳过 success artifacts 检查。
- 不在 M1 做仿真定位（属 M3 / M4）。
