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
when_to_use: 当用户要求对某个仓库做“当前 vs 前一天”或指定时间窗口的提交扫描、提交风险审查、cleancode/泛化性检查、每日仓库扫描时使用。示例：“对 xxx 仓库扫描总结分析当前和前一天对比”“做一次提交风险扫描”“检查 cleancode、严重 bug、不具备泛化性的合入”“每日跑一下仓库风险扫描”。
argument-hint: "<repo_url> [date_window] [branches] [container] [output_dir]"
arguments:
  - repo_url
  - date_window
  - branches
  - container
  - output_dir
---

# Repo Daily Risk Scan

对上游仓库做只读的跨日提交风险扫描：先确定时间窗口与分支归属，再用 GitHub REST API 采集提交与 patch，分批审阅，对每个疑似问题回查目标分支当前文件，最后输出 P0–P3 分级报告、任务总结与脚本证据。

## 何时使用

- 需要“当前 vs 前一天”或指定时间窗口的提交风险扫描。
- 需要 cleancode / 严重 bug / 泛化性检查，输出可交付的分级报告。
- 需要每日仓库扫描并保留脚本与 patch 证据。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$repo_url` | 是 | 目标仓库 URL，例如 `https://github.com/<owner>/<repo>` |
| `$date_window` | 否 | 扫描窗口，默认“当前 vs 前一天”（按 committer date）；也可传 `since=YYYY-MM-DD until=YYYY-MM-DD` |
| `$branches` | 否 | 对比分支，默认 `main,main-dev`；可附加 release 分支 |
| `$container` | 否 | 执行命令的 Docker 容器名；为空则直接在宿主机执行 |
| `$output_dir` | 否 | 结果目录，默认 `./task_results_<repo>_scan` |

## 目标产物

1. **风险报告**：中文、按 P0–P3 分级，每条含 `文件:行号`、触发条件、影响、修改建议。
2. **任务总结**：运行流程、遇到的问题与处理、skill 使用情况、脚本清单。
3. **脚本与证据**：采集/解析脚本、过滤后的 patch 批次文件，全部保存到 `$output_dir`。

每条结论必须满足：已回查目标分支当前文件确认问题仍存在；分支归属明确标注。

## 高层流程

1. 确认环境与约束（容器、结果目录、时间窗口、分支口径）。
2. 检查可用 skill；无匹配则转入脚本化只读分析。
3. 判断本地克隆新鲜度，选择数据源（本地 git 或 GitHub API）。
4. 采集窗口内提交并标注分支。
5. 逐提交拉详情并导出 patch。
6. 分批审阅 patch，记录候选问题。
7. 回查当前分支文件，排除误报。
8. 撰写报告与任务总结。
9. 清理临时文件（远端需先获批准）。

完整命令、API 用法、关注点清单与产物格式见 [执行细则](references/workflow.md)。

## 关键约束

- **只读**：不得对服务器上的仓库执行 `fetch` / `checkout` / `reset` / `clean` 等写操作；克隆过期或有本地修改时改用 GitHub API。
- **不删环境文件除非批准**：服务器上任何修改/删除操作必须先获得用户同意。
- **结论必须回查当前分支**：避免把已 revert 或仅 dev 分支的改动写成 main 风险。
- **main 与 main-dev 必须区分**：报告中单独标注分支归属。
- **人工确认点仅三处**：发现 P0 时、报告定稿前、清理远端临时文件前；其余环节连续执行。
- 代理与 TLS：按环境配置代理；仅在代理证书拦截时临时使用 `curl -k`，并在报告中注明该妥协。

## 校验清单

- [ ] 报告与任务总结均已落盘。
- [ ] 每条 P0/P1 都能对应到已核验的当前分支代码。
- [ ] 结果目录包含脚本与 patch 证据。
- [ ] 分支归属、时间窗口口径已在报告开头写明。
