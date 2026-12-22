---
name: repo-daily-risk-scan
description: 对任意上游仓库做只读的跨日提交风险扫描，输出 P0–P3 分级报告、任务总结与脚本证据。
allowed-tools:
  - Bash(ssh:*)
  - Bash(docker:*)
  - Bash(curl:*)
  - Bash(git:*)
  - Bash(python3:*)
  - Bash(mkdir:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
  - skill_search
when_to_use: 当用户要求对某个仓库做“当前 vs 前一天”或指定时间窗口的提交扫描、提交风险审查、cleancode/泛化性检查、每日仓库扫描时使用；也用于合入前检查——只审查指定 commit/PR（mode=commit）或本地 patch 文件（mode=patch）。示例：“对 xxx 仓库扫描总结分析当前和前一天对比”“做一次提交风险扫描”“检查 cleancode、严重 bug、不具备泛化性的合入”“每日跑一下仓库风险扫描”“合入前帮我审一下这几个 commit”“审查这个 patch 有没有风险”。
argument-hint: "<repo_url> [date_window] [branches] [container] [output_dir] [mode] [targets]"
arguments:
  - repo_url
  - date_window
  - branches
  - container
  - output_dir
  - mode
  - targets
---

# Repo Daily Risk Scan

对上游仓库做只读的跨日提交风险扫描：先确定时间窗口与分支归属，再用 GitHub REST API 采集提交与 patch，分批审阅，对每个疑似问题回查目标分支当前文件，最后输出 P0–P3 分级报告、任务总结与脚本证据。

## 何时使用

- 需要“当前 vs 前一天”或指定时间窗口的提交风险扫描。
- 需要 cleancode / 严重 bug / 泛化性检查，输出可交付的分级报告。
- 需要每日仓库扫描并保留脚本与 patch 证据。
- **合入前检查**：只审查指定 commit/PR 列表（`mode=commit`），或审查本地 patch 文件（`mode=patch`），输出同一套 P0–P3 分级报告。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$repo_url` | 是 | 目标仓库 URL，例如 `https://github.com/<owner>/<repo>` |
| `$date_window` | 否 | 扫描窗口，默认“当前 vs 前一天”（按 committer date）；也可传 `since=YYYY-MM-DD until=YYYY-MM-DD` |
| `$branches` | 否 | 对比分支，默认 `main,main-dev`；可附加 release 分支 |
| `$container` | 否 | 执行命令的 Docker 容器名；为空则直接在宿主机执行 |
| `$output_dir` | 否 | 结果目录，默认 `./task_results_<repo>_scan` |
| `$mode` | 否 | `window`（默认，时间窗口扫描）/ `commit`（指定 commit/PR 审查，用于合入前检查）/ `patch`（本地 patch 文件审查） |
| `$targets` | 否 | mode=commit：sha 或 PR 号列表（空格分隔）；mode=patch：patch 文件路径（统一 diff 格式） |

## 目标产物

1. **风险报告**：中文、按 P0–P3 分级，每条含 `文件:行号`、触发条件、影响、修改建议。
2. **任务总结**：运行流程、遇到的问题与处理、skill 使用情况、脚本清单。
3. **脚本与证据**：采集/解析脚本、过滤后的 patch 批次文件，全部保存到 `$output_dir`。

每条结论必须满足：已回查目标分支当前文件确认问题仍存在；分支归属明确标注。

## 高层流程

1. 确认环境与约束（容器、结果目录、时间窗口或 targets、分支口径、mode）。
2. 检查可用 skill；无匹配则转入脚本化只读分析。
3. 判断本地克隆新鲜度，选择数据源（本地 git 或 GitHub API；mode=patch 可跳过）。
4. 采集提交：mode=window 按时间窗口采集并标注分支；mode=commit 直接使用 `$targets`（PR 号先解析为 sha）；mode=patch 跳过采集，直接用本地 patch 文件。
5. 逐提交拉详情并导出 patch（mode=patch 已有 patch，跳过）。
6. 分批审阅 patch，记录候选问题。
7. 回查当前分支文件，排除误报（mode=patch 时对照 patch 目标文件的当前状态，确认问题属于待合入改动本身）。
8. 撰写报告与任务总结（报告开头写明 mode 与审查对象口径）。
9. 清理临时文件（远端需先获批准）。

完整命令、API 用法、关注点清单与产物格式见 [执行细则](references/workflow.md)。

## 关键约束

- **只读**：不得对服务器上的仓库执行 `fetch` / `checkout` / `reset` / `clean` 等写操作；克隆过期或有本地修改时改用 GitHub API。
- **不删环境文件除非批准**：服务器上任何修改/删除操作必须先获得用户同意。
- **结论必须回查当前分支**：避免把已 revert 或仅 dev 分支的改动写成 main 风险。
- **main 与 main-dev 必须区分**：报告中单独标注分支归属。
- **人工确认点仅三处**：发现 P0 时、报告定稿前、清理远端临时文件前；其余环节连续执行。
- **mode=commit / patch 是合入前检查口径**：审查对象是用户指定的改动，不得为凑满报告而扩大到窗口内其他提交；报告开头必须写明 mode、targets 与“未合入/已合入”口径。
- mode=patch 只读本地文件与必要的目标分支文件，不得 `fetch`/`checkout` 改动本地克隆。
- 代理与 TLS：按环境配置代理；仅在代理证书拦截时临时使用 `curl -k`，并在报告中注明该妥协。

## 校验清单

- [ ] 报告与任务总结均已落盘。
- [ ] 每条 P0/P1 都能对应到已核验的当前分支代码。
- [ ] 结果目录包含脚本与 patch 证据。
- [ ] 分支归属、时间窗口口径已在报告开头写明；mode=commit/patch 时，mode、targets 与合入状态口径已写明。
