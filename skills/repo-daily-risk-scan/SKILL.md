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

## Inputs

- `$repo_url`（必填）：目标仓库 URL，例如 `https://github.com/triton-lang/triton-ascend`。
- `$date_window`（可选）：扫描窗口，默认“当前 vs 前一天”（按 committer date）；也可传 `since=YYYY-MM-DD until=YYYY-MM-DD`。
- `$branches`（可选）：要对比的分支，默认 `main,main-dev`；可附加 release 分支。
- `$container`（可选）：执行命令的 Docker 容器名；为空则直接在宿主机执行。
- `$output_dir`（可选）：本地结果目录，默认桌面 `task_results_<repo>_scan`。

## Goal

产出三样东西，缺一不可：

1. **风险报告**：中文、按 P0–P3 分级，每条含 `文件:行号`、触发条件、影响、修改建议。
2. **任务总结**：运行流程、遇到的问题与处理、skill 使用情况、脚本清单。
3. **脚本与证据**：采集/解析脚本、过滤后的 patch 批次文件，全部保存到 `$output_dir`。

每条结论必须满足：已经回查目标分支当前文件确认问题仍存在；`main` 与 `main-dev` 等分支归属明确标注。

## Hard Constraints

- **只读**：不得对服务器上的仓库执行 `fetch` / `checkout` / `reset` / `clean` 等写操作；克隆过期或有本地修改时改用 GitHub API。
- **不删环境文件除非批准**：服务器上任何修改/删除操作必须先获得用户同意。
- **curl 一律加 `-k`**：代理环境下证书校验会导致 HTTP 000，默认 `curl -sk`。
- **结论必须回查当前分支**：避免把已 revert 或仅 dev 分支的改动写成 main 风险。
- **main 与 main-dev 必须区分**：报告中单独标注分支归属。
- **人工确认点仅三处**：发现 P0 时、报告定稿前、清理远端临时文件前；其余环节连续执行，不中途暂停。

## Steps

### 1. 确认环境与约束

- 记录 `$repo_url`、`$date_window`、`$branches`、`$container`、`$output_dir`。
- 若指定 `$container`，确认容器在运行：`docker ps --format '{{.Names}}' | grep <container>`；后续所有命令在该容器内执行。
- 确认个人目录/结果目录可用；本地结果目录不存在则创建。
- 明确只读红线与人工确认点。

**Success criteria**：
- 容器已确认（或明确宿主机模式）。
- 结果目录已就绪。
- 时间窗口与分支口径已写下来。

### 2. 检查可用 skill

- 用 `skill_search` 检索“代码审查 / 提交分析 / cleancode / 仓库扫描”等关键词。
- 若有匹配 skill，按其流程执行；若无匹配，明确记录“现有 skill 不适用”，转入脚本化只读分析。

**Success criteria**：
- 要么调用了匹配的 skill，要么在任务总结中写明“未找到匹配 skill”及原因。

### 3. 判断本地克隆新鲜度，选择数据源

- 若存在本地克隆：`git -C <repo> log -1 --format='%h %ci'`、`git status --porcelain`。
- 若克隆过期（HEAD 早于窗口）或有本地修改，或没有克隆：**不要 fetch**，改用 GitHub REST API 只读。
- 代理环境先 `source /data/set_proxy.bash`（若存在），再 `curl -sk`。

**Success criteria**：
- 明确记录数据源（本地 git 或 GitHub API）及判断依据。

### 4. 采集窗口内提交并标注分支

- 逐分支拉取：`GET /repos/{owner}/{repo}/commits?sha=<branch>&since=<start>&until=<end>&per_page=100`。
- 按 `sha` 去重；记录 committer date、分支归属、标题。
- 统计每天/每分支提交数。

**Success criteria**：
- 得到去重后的提交表，包含 sha、日期、分支、标题。
- 记录窗口内各分支提交数。

**Artifacts**：`sha` 列表与分支映射，供后续步骤使用。

### 5. 逐提交拉详情并导出 patch

- 对每个 sha：`GET /repos/{owner}/{repo}/commits/<sha>` 获取文件级 patch（list API 的 `files`/`stats` 为空）。
- 过滤 docs / unittest / `.github` / 二进制（如 `.bc`）等噪声文件。
- 分批导出 patch 到 `$output_dir`（如 `patches_batch1/2/3.txt`），控制单批规模。

**Success criteria**：
- 每个关键提交的 patch 已落盘。
- 噪声文件已过滤，批次大小可控。

**Artifacts**：patch 批次文件。

### 6. 分批审阅 patch

- 逐批阅读关键 diff，记录疑似问题：`文件:行号` + 现象 + 触发条件。
- 通用关注点（按仓库实际情况取舍，不强制逐项）：
  - 控制流/IR 改写中的擦除、替换、多用户引用；
  - 异常被静默吞掉；
  - 默认行为/精度/性能策略变化；
  - 公共 API 签名或参数语义变化；
  - 白名单/门禁/禁用名单被整体删除或放宽。
- 发现 P0 时立即暂停并告知用户。

**Success criteria**：
- 形成“候选问题列表”，每条都有代码位置与触发条件。
- P0 已即时上报。

**Human checkpoint**：发现 P0 时暂停汇报。

### 7. 回查当前分支文件，排除误报

- 对每个候选问题：`GET /repos/{owner}/{repo}/contents/<path>?ref=<branch>`，base64 解码 `content`。
- 确认该逻辑在当前分支仍存在；标注分支；若已 revert 或仅 dev 分支，明确写出。
- 删除误报，保留确认项。

**Success criteria**：
- 每个候选问题标记为“确认/排除”，附当前分支 `文件:行号`。
- 误报已记录在报告附录。

**Artifacts**：确认后的风险清单（含分支归属）。

### 8. 撰写报告与任务总结

- 报告：中文、P0–P3 分级；每条含 `文件:行号`、触发条件、影响、修改建议；开头写清时间窗口与分支口径。
- 任务总结：运行流程、遇到的问题与处理、skill 使用情况、脚本清单。
- 将脚本与证据整理到 `$output_dir`。

**Success criteria**：
- 报告与任务总结均已落盘。
- 报告中的每条 P0/P1 都能对应到已核验的当前分支代码。
- 结果目录包含脚本与 patch 证据。

**Human checkpoint**：报告定稿前先展示分级结论摘要，确认后再写最终文档。

### 9. 清理临时文件

- 本地临时文件（如 askpass、临时脚本）可直接删除。
- 容器 `/tmp` 下的临时分析文件（`c_*.json`、`d_*.json`、`cur_*` 等）**必须先获得用户同意**再删除。

**Success criteria**：
- 本地临时文件已清理。
- 远端临时文件已获批准清理，或明确保留并告知用户。

**Human checkpoint**：清理远端临时文件前确认。

## Gotchas

- `curl` 返回 HTTP 000：先加 `-k`；仍失败再怀疑域名被代理阻断。
- `raw.githubusercontent.com` 常被代理阻断：改用 contents API（base64 解码）。
- commits list API 的 `files`/`stats` 为空：必须逐 commit 调详情接口。
- ssh + docker exec 嵌套 heredoc 无输出：改用本地脚本经 stdin 注入，如 `cat script | ssh ... 'docker exec -i <container> python3 -'`。
- 本地克隆过期时不要“先 fetch 一下”：直接走 API 方案，避免违反只读约束。
- 二进制文件（`.bc` 等）无法通过 patch 评审：只能标注“需精度/性能回归”，不要臆测行为。
