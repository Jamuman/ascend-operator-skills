# ssbuffer-impact-workflow 控制流细则

示例中的路径/服务器均为占位符，按实际环境替换。

## 控制流

```
[0] 前置检查
     ├─ 连接远端容器，确认 repo_path/test_repo 存在
     ├─ 按项目约定配置代理（如 source /data/set_proxy.bash，存在时），git ls-remote 验证远端可达
     └─ 记录时间窗口口径（committer date, 含时区）
        │
        ▼
[1] 调用 skill:ssbuffer-commit-filter
     ├─ git fetch <remote> <branch>:refs/remotes/upstream/<branch>
     ├─ git log 窗口内提交 → 过滤 tag
     ├─ 逐 commit 采集 stat/diff/显式 kernel 名/测试改动/触发模式
     └─ 产出 01_ssbuffer_commits_<date>.json + .md
        │
        ▼
[2] 门禁校验（Gate-1）
     ├─ matched_commits == commits 数量？
     ├─ 每个 commit 有 files/subsystem/trigger_pattern？
     └─ 失败 → 回到 [1] 补齐，不进入 [3]
        │
        ▼
[3] 调用 skill:ssbuffer-impact-analyzer
     ├─ 显式 kernel 名 → grep 测试仓 + 代码仓
     ├─ 无显式名 → 按 subsystem/trigger_pattern 套规则表
     ├─ 关联 testcase.txt/test_list.txt 索引
     └─ 产出 02_affected_cases_operators_<date>.md
        │
        ▼
[4] 门禁校验（Gate-2）
     ├─ 每个 commit 都有“算子 + 用例 + 判定依据”？
     ├─ 精确命中与模式命中已区分？
     └─ 失败 → 回到 [3] 补齐
        │
        ▼
[5] 输出任务总结
     ├─ 03_task_summary_<date>.md：输入/输出/流程/结论/经验
     └─ 向用户汇报：命中 commit 数、受影响算子、P0 回归项
```

## 产物

| 文件 | 生产者 | 消费者 |
|---|---|---|
| `01_ssbuffer_commits_<date>.json` | skill1 | skill2 |
| `01_ssbuffer_commits_<date>.md` | skill1 | 人工 |
| `02_affected_cases_operators_<date>.md` | skill2 | 人工/回归选型 |
| `03_task_summary_<date>.md` | workflow | 人工 |

## 失败处理

- **远端不可达**：先按项目约定配置代理，`git ls-remote` 验证；仍失败则报告网络/代理问题，不进入 skill1。
- **窗口内无命中**：确认 tag 拼写与日期口径；在总结中明确“当日无 `[ssbuffer]` 提交”。
- **工作区脏**：只 fetch 更新 ref，禁止 checkout/reset；用 `git show <sha>` 读取对象。
- **无显式 kernel 名**：必须由 skill1 给出 `trigger_pattern`，否则 Gate-1 不通过。
- **权限/审批超时**：停止重试需要审批的命令，向用户报告进展并等待放行。

## 约束

- 远端只读分析；新增输出文件写用户目录或本地。
- 时间窗口、分支、tag 口径在每份产物开头写明。
- 精确命中与模式推断必须区分，避免把面广回归写成精确结论。

## 快速命令参考

```bash
# 取最新 ref（不 checkout）
git fetch https://github.com/<owner>/triton-ascend main-dev:refs/remotes/upstream/main-dev

# 窗口内提交
git log upstream/main-dev --format='%H|%ci|%s' \
  --since='2026-12-03 00:00:00' --until='2026-12-04 00:00:00'

# 过滤标签
... | grep -i '\[ssbuffer\]'

# 单 commit 详情
git show --stat --format=fuller <sha>
git show <sha>

# 测试仓定位
grep -rl '<kernel>' <test_repo> --include=*.py --include=*.txt | grep -v __pycache__
git -C <code_repo> grep -l '<kernel>' upstream/main-dev -- '*.py' '*.mlir' '*.cpp' '*.h'
```
