# 仓库每日风险扫描执行细则

本文件保留完整步骤、API 用法、关注点清单与产物格式。示例中的仓库/路径均为占位符，按实际环境替换。

## 1. 确认环境与约束

- 记录 `$repo_url`、`$date_window`、`$branches`、`$container`、`$output_dir`。
- 若指定 `$container`，确认容器在运行：`docker ps --format '{{.Names}}' | grep <container>`；后续所有命令在该容器内执行。
- 确认个人目录/结果目录可用；本地结果目录不存在则创建。
- 明确只读红线与人工确认点。

**Success criteria**：
- 容器已确认（或明确宿主机模式）。
- 结果目录已就绪。
- 时间窗口与分支口径已写下来。

## 2. 检查可用 skill

- 用 `skill_search` 检索“代码审查 / 提交分析 / cleancode / 仓库扫描”等关键词。
- 若有匹配 skill，按其流程执行；若无匹配，明确记录“现有 skill 不适用”，转入脚本化只读分析。

**Success criteria**：
- 要么调用了匹配的 skill，要么在任务总结中写明“未找到匹配 skill”及原因。

## 3. 判断本地克隆新鲜度，选择数据源

- 若存在本地克隆：`git -C <repo> log -1 --format='%h %ci'`、`git status --porcelain`。
- 若克隆过期（HEAD 早于窗口）或有本地修改，或没有克隆：**不要 fetch**，改用 GitHub REST API 只读。
- 代理环境先按项目约定配置代理（如 `source /data/set_proxy.bash`，存在时），再 `curl`。

**Success criteria**：
- 明确记录数据源（本地 git 或 GitHub API）及判断依据。

## 4. 采集窗口内提交并标注分支

- 逐分支拉取：`GET /repos/{owner}/{repo}/commits?sha=<branch>&since=<start>&until=<end>&per_page=100`。
- 按 `sha` 去重；记录 committer date、分支归属、标题。
- 统计每天/每分支提交数。

**Success criteria**：
- 得到去重后的提交表，包含 sha、日期、分支、标题。
- 记录窗口内各分支提交数。

**Artifacts**：`sha` 列表与分支映射，供后续步骤使用。

## 4A. 目标模式入口（mode=commit / patch，合入前检查）

`mode=commit`（审查指定 commit/PR）：

1. `$targets` 为 sha 列表时直接使用；为 PR 号时逐个 `GET /repos/{owner}/{repo}/pulls/<n>/commits` 解析为 sha。
2. 复用第 5 步逐 commit 拉详情导出 patch；过滤规则相同。
3. 分支归属：按用户给出的 `$branches`（待合入目标分支）标注；API 无法确认时标“未确认”，不臆测。
4. 第 7 步回查照旧：确认问题在**目标分支当前代码**上仍会被该改动引入。

`mode=patch`（审查本地 patch 文件）：

1. `$targets` 为统一 diff 格式的 patch 文件路径；记录每个 patch 的目标文件与行号。
2. 跳过第 3、4、5 步的 API 采集；第 6 步直接审阅本地 patch 内容，关注点清单相同。
3. 第 7 步回查：取 patch 目标文件的当前状态（本地工作区，或经 contents API 读目标分支），确认问题确实由该 patch 引入、而非既有代码已存在。
4. 报告开头注明审查对象是“未合入的本地改动”，分支口径写 `$branches` 或“待合入”。

两种 mode 的审阅、回查、分级、报告与人工确认点与 window 模式完全一致；区别仅在数据入口（4/5 步）与报告口径。**不得**因为目标是合入前检查就放宽或收紧分级标准。

## 5. 逐提交拉详情并导出 patch

- 对每个 sha：`GET /repos/{owner}/{repo}/commits/<sha>` 获取文件级 patch（list API 的 `files`/`stats` 为空）。
- 过滤 docs / unittest / `.github` / 二进制（如 `.bc`）等噪声文件。
- 分批导出 patch 到 `$output_dir`（如 `patches_batch1/2/3.txt`），控制单批规模。

**Success criteria**：
- 每个关键提交的 patch 已落盘。
- 噪声文件已过滤，批次大小可控。

**Artifacts**：patch 批次文件。

## 6. 分批审阅 patch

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

## 7. 回查当前分支文件，排除误报

- 对每个候选问题：`GET /repos/{owner}/{repo}/contents/<path>?ref=<branch>`，base64 解码 `content`。
- 确认该逻辑在当前分支仍存在；标注分支；若已 revert 或仅 dev 分支，明确写出。
- 删除误报，保留确认项。

**Success criteria**：
- 每个候选问题标记为“确认/排除”，附当前分支 `文件:行号`。
- 误报已记录在报告附录。

**Artifacts**：确认后的风险清单（含分支归属）。

## 8. 撰写报告与任务总结

- 报告：中文、P0–P3 分级；每条含 `文件:行号`、触发条件、影响、修改建议；开头写清时间窗口与分支口径。
- 任务总结：运行流程、遇到的问题与处理、skill 使用情况、脚本清单。
- 将脚本与证据整理到 `$output_dir`。

**Success criteria**：
- 报告与任务总结均已落盘。
- 报告中的每条 P0/P1 都能对应到已核验的当前分支代码。
- 结果目录包含脚本与 patch 证据。

**Human checkpoint**：报告定稿前先展示分级结论摘要，确认后再写最终文档。

## 9. 清理临时文件

- 本地临时文件（如 askpass、临时脚本）可直接删除。
- 容器 `/tmp` 下的临时分析文件（`c_*.json`、`d_*.json`、`cur_*` 等）**必须先获得用户同意**再删除。

**Success criteria**：
- 本地临时文件已清理。
- 远端临时文件已获批准清理，或明确保留并告知用户。

**Human checkpoint**：清理远端临时文件前确认。

## Gotchas

- `curl` 返回 HTTP 000：先确认代理配置；若为代理证书拦截，可临时加 `-k` 并在报告中注明。
- `raw.githubusercontent.com` 常被代理阻断：改用 contents API（base64 解码）。
- commits list API 的 `files`/`stats` 为空：必须逐 commit 调详情接口。
- ssh + docker exec 嵌套 heredoc 无输出：改用本地脚本经 stdin 注入，如 `cat script | ssh ... 'docker exec -i <container> python3 -'`。
- 本地克隆过期时不要“先 fetch 一下”：直接走 API 方案，避免违反只读约束。
- 二进制文件（`.bc` 等）无法通过 patch 评审：只能标注“需精度/性能回归”，不要臆测行为。
