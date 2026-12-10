# 每日合入工程报告规范

示例中的路径均为占位符，按实际环境替换。

## 1. 确认参数、时间窗口与输出路径

- 计算窗口：`since = ($date - 1)T00:00:00Z`，`until = ($date + 1)T00:00:00Z`（左闭右开，覆盖两天）。
- 默认分支 `main,main-dev`；默认仓库 `triton-lang/triton-ascend`。
- 向用户确认/询问报告输出目录与文件名（建议命名 `<repo>_每日工程报告_<date>.md`）。
- 说明口径：按 **committer date**（实际合入时间），不是 author date。

**Success criteria**：
- repo、date、branches、输出绝对路径均已确认。
- 窗口起止时间已算出。

**Human checkpoint**：必须询问输出路径后才能继续写文件。

## 2. 只读获取分支头与提交清单

- 在**同一个 Bash 调用**内导出代理（shell 状态每次重置）：
  - 优先使用已有 `http_proxy/https_proxy`；没有则询问用户提供的代理，或跳过（仅当网络可直连）。
- `git ls-remote https://github.com/<repo>` 确认分支存在。
- 对每个分支调用：

```
/repos/<repo>/commits?sha=<branch>&since=<since>&until=<until>&per_page=100
```

- 结果保存到 `$work_dir`（如 `commits_<branch>.json`）。

**Success criteria**：
- 每个分支的提交 JSON 已落盘。
- 已打印每个分支的提交数、SHA、committer date、标题首行。

**Artifacts**：`commits_<branch>.json`、分支头 SHA。

## 3. 拉取提交详情并按 SHA/分支去重

- 汇总所有 SHA，逐个请求 `/repos/<repo>/commits/<sha>`，保存 `detail_<sha>.json`。
- **CRLF 坑**：Windows 解释器写出的列表文件含 `\r`，循环前先 `tr -d '\r' < shalist.txt > shalist2.txt`，否则 `curl` 报 `rc=3`（URL malformed）。
- 解析每个详情：author、committer、parents、files、additions/deletions、commit message、patch。
- 调用一次 `/repos/<repo>/compare/<base>...<head>` 判断分支关系（diverged / ahead / behind），避免把同名功能重复计数。
- 去重口径：按 SHA 唯一；同一内容若在两分支以不同 SHA 出现，按分支分别记录并注明。
- 注意 API 限流（未认证较低配额）；批量落盘、本地解析，不要逐条重复请求。

**Success criteria**：
- 每个提交都有 `detail_<sha>.json`。
- 已输出“分支 → SHA → author/committer/文件数/增删行/标题”清单。
- 分支关系（是否 diverged）已确认。

**Artifacts**：`detail_*.json`、`compare.json`、提交元数据汇总。

## 4. 按 [功能标签] / 人 / 目录分组

- 从标题提取 `[标签]`（如 `[ssbuffer]`、`[TritonToLinalg]`、`[Launcher]`、`[Docs]`），作为功能组。
- 按 author 归属到人；committer 仅记录“合入动作”，不当作开发者。
- 用变更目录辅助归组；若仓库有 `.github/CODEOWNERS`，读取其组件→owner 映射作为“组”的参考。
- 产出三张表：功能组分布、按人统计、提交明细。

**Success criteria**：
- 每个提交都被归入唯一功能组和唯一作者。
- 功能组计数之和 = 提交总数。
- 已识别跨组/公共文件（如 `backend/compiler.py`、`triton_ascend.cc`）的耦合点。

## 5. 分析新增/改动功能与影响范围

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

**Success criteria**：
- 每个功能组都有一段影响范围说明。
- 重点提交（A/B 级）都有风险与回归建议。
- 已标注跨组耦合与需要协同回归的项。

## 6. 生成 Markdown 报告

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

**Success criteria**：
- 文件已写入用户指定路径。
- 包含全部 7 个章节。
- 每条提交在附录可查，每个功能组有影响范围。
- 回复中给出路径与核心结论摘要。
