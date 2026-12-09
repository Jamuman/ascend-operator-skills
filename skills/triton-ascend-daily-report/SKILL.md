---
name: triton-ascend-daily-report
description: 只读扫描 triton-ascend（或指定仓库）当前日期与前一天的合入提交，按 [功能标签]/人/组汇总并生成团队可读的中文工程报告（含影响范围与风险）。
allowed-tools:
  - Bash(git:*)
  - Bash(curl:*)
  - Bash(py:*)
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

## Inputs
- `$repo`：仓库，默认 `triton-lang/triton-ascend`（格式 `owner/name`）
- `$date`：当前日期，默认今天（本地时区），格式 `YYYY-MM-DD`
- `$branches`：分支列表，默认 `main,main-dev`
- 输出路径：**每次运行前询问用户**（不设默认）

## Goal
生成一份可直接发给团队的中文工程报告文件，满足：
- 覆盖 `$date` 与 `$date - 1` 两天、`main` 与 `main-dev` 两个分支；
- 按 `[功能标签]` / 人 / 组整理，每条提交都有影响范围说明；
- 包含总览、分组、按人、重点变更与影响分级、风险与回归建议、跨组协作观察、提交明细附录；
- **不包含**“方法与复盘”小节（用户明确不要）。

## Steps

### 1. 确认参数、时间窗口与输出路径
- 计算窗口：`since = ($date - 1)T00:00:00Z`，`until = ($date + 1)T00:00:00Z`（左闭右开，覆盖两天）。
- 默认分支 `main,main-dev`；默认仓库 `triton-lang/triton-ascend`。
- 向用户确认/询问报告输出目录与文件名（建议命名 `triton-ascend_每日工程报告_<date>.md`）。
- 说明口径：按 **committer date**（实际合入时间），不是 author date。

**Success criteria**:
- repo、date、branches、输出绝对路径均已确认。
- 窗口起止时间已算出。

**Human checkpoint**: 必须询问输出路径后才能继续写文件。

### 2. 只读获取分支头与提交清单
- 在**同一个 Bash 调用**内导出代理（shell 状态每次重置）：
  - 优先使用已有 `http_proxy/https_proxy`；没有则回退 `http://61.254.128.211:3128`。
  - 所有 curl 一律 `curl -sk`（代理证书拦截）。
- `git ls-remote https://github.com/<repo>` 确认分支存在。
- 对每个分支调用：
  ```
  /repos/<repo>/commits?sha=<branch>&since=<since>&until=<until>&per_page=100
  ```
- 结果保存到工作目录（如 `~/tmpwork/ta/commits_<branch>.json`）。

**Success criteria**:
- 每个分支的提交 JSON 已落盘。
- 已打印每个分支的提交数、SHA、committer date、标题首行。

**Artifacts**: `commits_<branch>.json`、分支头 SHA。

### 3. 拉取提交详情并按 SHA/分支去重
- 汇总所有 SHA，逐个请求 `/repos/<repo>/commits/<sha>`，保存 `detail_<sha>.json`。
- **CRLF 坑**：`py -3` 在 Windows 写出的列表文件含 `\r`，循环前先 `tr -d '\r' < shalist.txt > shalist2.txt`，否则 `curl` 报 `rc=3`（URL malformed）。
- 解析每个详情：author、committer、parents、files、additions/deletions、commit message、patch。
- 调用一次 `/repos/<repo>/compare/<base>...<head>` 判断分支关系（diverged / ahead / behind），避免把同名功能重复计数。
- 去重口径：按 SHA 唯一；同一内容若在两分支以不同 SHA 出现，按分支分别记录并注明。
- 注意 API 限流（未认证 60 次/小时）；批量落盘、本地解析，不要逐条重复请求。

**Success criteria**:
- 每个提交都有 `detail_<sha>.json`。
- 已输出“分支 → SHA → author/committer/文件数/增删行/标题”清单。
- 分支关系（是否 diverged）已确认。

**Artifacts**: `detail_*.json`、`compare.json`、提交元数据汇总。

### 4. 按 [功能标签] / 人 / 目录分组
- 从标题提取 `[标签]`（如 `[ssbuffer]`、`[TritonToLinalg]`、`[Launcher]`、`[Docs]`），作为功能组。
- 按 author 归属到人；committer 仅记录“合入动作”，不当作开发者。
- 用变更目录辅助归组；若仓库有 `.github/CODEOWNERS`，读取其组件→owner 映射作为“组”的参考。
- 产出三张表：功能组分布、按人统计、提交明细。

**Success criteria**:
- 每个提交都被归入唯一功能组和唯一作者。
- 功能组计数之和 = 提交总数。
- 已识别跨组/公共文件（如 `backend/compiler.py`、`triton_ascend.cc`）的耦合点。

### 5. 分析新增/改动功能与影响范围
- 阅读**完整 commit message**（常含详细设计说明）。
- 审阅**非文档、非 `.mlir` 的核心 patch**；测试与文档只看文件清单。
- 判定类型：`feat` / `fix` / `refactor` / `docs` / `perf`。
- 影响分级：
  - **A 架构级**：改 IR 表示、pass 流水线、launcher ABI、跨组件接口。
  - **B 行为/语义变更**：默认值、版本门控、优化覆盖面变化。
  - **C 正确性修复**：数值、缓冲复用、合并条件。
  - **D 性能/编译期优化**：缓存复用、缓冲策略、冗余消除。
- 每条给出：变更要点、影响范围、触发条件、回归建议。
- 特别关注：删除白名单/门禁、放宽条件、硬编码 kernel 名/形状、版本门控、ABI 符号移除。

**Success criteria**:
- 每个功能组都有一段影响范围说明。
- 重点提交（A/B 级）都有风险与回归建议。
- 已标注跨组耦合与需要协同回归的项。

### 6. 生成 Markdown 报告
按以下结构写中文报告（不要“方法与复盘”小节）：

```
# <repo> 每日合入工程报告
- 仓库 / 统计窗口 / 扫描时刻 / 分支口径 / 时间口径 / 数据来源

## 一、总览
（分支×指标表、功能标签分布表）

## 二、按功能组整理
（每组：参与人、代码域、提交表、影响范围）

## 三、按人整理
（人员→提交数→功能组→主要工作）

## 四、重点变更与影响分级
（A 架构级 / B 行为语义 / C 正确性 / D 性能）

## 五、风险与回归建议
（风险点 | 触发条件 | 建议）

## 六、跨组协作观察

## 七、附录：提交明细
（按分支列出 SHA/作者/标题/文件数/增删行）
```

- 报告语言：中文；保留 `[]` 标签与代码标识符原文。
- 若窗口内某天无提交，明确写出（如“当天截至扫描时刻无新合入”）。
- 写入用户指定路径后，回复文件路径与 3–5 条核心结论。

**Success criteria**:
- 文件已写入用户指定路径。
- 包含全部 7 个章节。
- 每条提交在附录可查，每个功能组有影响范围。
- 回复中给出路径与核心结论摘要。

## Rules
- **只读**：禁止 `git fetch/clone/checkout/reset` 到本地仓库，禁止修改远端；只用 `git ls-remote` + GitHub API。
- 代理必须在**同一个 Bash 调用**内 `export`；curl 一律 `-sk`。
- Windows 用 `py -3`（`python` 可能是 Store 别名）；JSON 用 `py -3 -c` 解析。
- 列表文件先 `tr -d '\r'`，避免 CRLF 导致 URL malformed。
- 未认证 API 限流 60 次/小时；批量取详情，compare 只调一次。
- 按 committer date 统计；author 归属到人；分支分别计数。
- 报告为中文、团队可读；不写方法与复盘小节。
- 不夸大未验证的结论；未读全的 patch 明确标注“基于提交说明与核心 diff”。
