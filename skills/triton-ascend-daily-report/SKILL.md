---
name: triton-ascend-daily-report
description: 只读扫描 triton-ascend（或指定仓库）当前日期与前一天的合入提交，按 [功能标签]/人/组汇总并生成团队可读的中文工程报告（含影响范围与风险）。
allowed-tools:
  - Bash(git:*)
  - Bash(curl:*)
  - Bash(py:*)
  - Bash(python3:*)
  - Bash(tr:*)
  - Bash(ls:*)
  - Read
  - Write
  - Glob
  - Grep
when_to_use: Use when the user wants a daily/cross-day engineering report of merged commits for triton-ascend or a similar repo, organized by group/person/feature with impact analysis. Examples: "每日仓库报告", "分析 triton-ascend 今天和昨天合入的代码", "按组/人/功能整理提交", "生成团队可读的工程报告", "分析新增或改动功能的影响范围".
argument-hint: "[repo] [date] [branches]"
arguments:
  - repo
  - date
  - branches
context: fork
---

# triton-ascend 每日合入工程报告

对指定 GitHub 仓库做**只读**跨日提交扫描：覆盖“当前日期 + 前一天”，按 `[功能标签]`、作者、组件目录归组，分析新增/改动功能及其影响范围，输出团队可读的中文 Markdown 工程报告。适用于多项目组、跨部门协作的仓库。

## 何时使用

- 需要 triton-ascend（或类似仓库）的每日/跨日合入工程报告。
- 需要按功能标签/人/组汇总，并给出影响范围与回归建议。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `$repo` | 否 | 仓库，默认 `triton-lang/triton-ascend`（格式 `owner/name`） |
| `$date` | 否 | 当前日期，默认今天（本地时区），格式 `YYYY-MM-DD` |
| `$branches` | 否 | 分支列表，默认 `main,main-dev` |
| `$work_dir` | 否 | 中间 JSON/脚本目录，默认系统临时目录 |
| 输出路径 | 是 | **每次运行前询问用户**，不设默认 |

## 目标

生成一份可直接发给团队的中文工程报告文件，满足：

- 覆盖 `$date` 与 `$date - 1` 两天、`main` 与 `main-dev` 两个分支；
- 按 `[功能标签]` / 人 / 组整理，每条提交都有影响范围说明；
- 包含总览、分组、按人、重点变更与影响分级、风险与回归建议、跨组协作观察、提交明细附录；
- **不包含**“方法与复盘”小节（用户明确不要）。

## 高层流程

1. 确认参数、时间窗口与输出路径。
2. 只读获取分支头与提交清单（`git ls-remote` + GitHub API）。
3. 拉取提交详情并按 SHA/分支去重。
4. 按 `[功能标签]` / 人 / 目录分组。
5. 分析新增/改动功能与影响范围。
6. 生成 Markdown 报告。

完整命令、报告章节模板、跨平台注意事项见 [报告规范](references/report-spec.md)。

## 关键约束

- **只读**：禁止 `git fetch/clone/checkout/reset` 到本地仓库，禁止修改远端；只用 `git ls-remote` + GitHub API。
- 代理必须在**同一个 Bash 调用**内 `export`；优先使用已有 `http_proxy/https_proxy`，无则询问用户或跳过。
- 跨平台：Windows 用 `py -3` 或 `python`（`python` 可能是 Store 别名）；Linux/macOS 用 `python3`。JSON 用对应解释器解析。
- 列表文件先 `tr -d '\r'`，避免 CRLF 导致 URL malformed。
- 未认证 API 限流较低；批量取详情，compare 只调一次。
- 按 committer date 统计；author 归属到人；分支分别计数。
- 报告为中文、团队可读；不写方法与复盘小节。
- 不夸大未验证的结论；未读全的 patch 明确标注“基于提交说明与核心 diff”。

## 校验清单

- [ ] 文件已写入用户指定路径，包含全部 7 个章节。
- [ ] 每条提交在附录可查，每个功能组有影响范围。
- [ ] 回复中给出路径与 3–5 条核心结论摘要。
