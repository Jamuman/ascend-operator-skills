---
name: ssbuffer-commit-filter
description: 从指定代码仓的分支中筛选某一天/某时间窗口内带指定标签（如 [ssbuffer]）的全部提交，并按固定 schema 输出可被下游影响面分析消费的 commit 改动文件（JSON + Markdown）。适用于 Ascend/Triton 远端容器内的 git 只读分析场景。
---

# ssbuffer-commit-filter

按“时间窗口 + 标题标签”筛选某组提交，输出**固定格式**的 commit 改动分析文件，供 `ssbuffer-impact-analyzer` 消费。

## 何时使用
- 需要“某分支最后一天/某日期合入的带 `[ssbuffer]` 标签的 commit 清单与改动摘要”。
- 下游要按 commit 粒度分析受影响用例/算子，需要机器可读的改动文件。

## 输入
| 参数 | 必填 | 示例 | 说明 |
|---|---|---|---|
| `repo_path` | 是 | `/data/l30085777/git-repo/triton-lang/triton-ascend` | 容器内代码仓路径 |
| `remote_url` | 是 | `https://github.com/triton-lang/triton-ascend` | 用于 fetch 最新状态 |
| `branch` | 是 | `main-dev` | 分析分支 |
| `since` / `until` | 是 | `2026-12-03 00:00:00` / `2026-12-04 00:00:00` | 提交窗口（按 committer date，含 +0800） |
| `tag` | 是 | `[ssbuffer]` | 标题子串，忽略大小写 |
| `container` | 否 | `triton_CI_op_...` | 远端 Docker 容器名 |
| `out_dir` | 否 | 本地目录 | 输出目录 |

## 执行流程
1. **连接与环境**：在用户指定 Docker 容器内执行；先 `source /data/set_proxy.bash`（GitHub 需代理）。
2. **取最新状态**：`git fetch <remote_url> <branch>:refs/remotes/upstream/<branch>`（只更新 ref，不 checkout，不影响脏工作区）。
3. **列窗口内提交**：
   ```bash
   git log upstream/<branch> --format='%H|%ci|%s' \
     --since="<since>" --until="<until>"
   ```
4. **过滤标签**：对标题做子串匹配（`grep -i '<tag>'`）。
5. **逐 commit 采集**：`git show --stat --format=fuller <sha>` 与 `git show <sha>`，提取：
   - 元信息：sha、时间、标题、作者、PR 号；
   - 改动规模：文件数 / 增删行；
   - 改动文件列表；
   - 核心改动（从 commit message 的要点 + diff 关键 hunk 归纳）；
   - **显式 kernel 名**（在 diff/标题中出现的 `*_kernel`、`kernel_*`、已知 kernel 标识）；
   - 改动的测试文件（`*test*`、`*.mlir`、`unittest/`）；
   - 触发模式（一句话描述 pass 触发条件）。
6. **输出**：写 `01_ssbuffer_commits_<date>.json` 与 `.md`（格式见下）。

## 输出格式（固定 schema）

### JSON：`ssbuffer-commit-analysis/v1`
```json
{
  "schema_version": "ssbuffer-commit-analysis/v1",
  "meta": {
    "repo_path": "", "remote": "", "branch": "",
    "commit_window": {"since": "", "until": ""},
    "filter": {"tag": "[ssbuffer]", "match": "substring, case-insensitive"},
    "total_commits_in_window": 0, "matched_commits": 0,
    "generated_at": "", "generated_by": "skill:ssbuffer-commit-filter"
  },
  "commits": [{
    "sha": "", "short_sha": "", "date": "", "title": "",
    "author": "", "pr": "",
    "stat": {"files": 0, "insertions": 0, "deletions": 0},
    "files": [""],
    "subsystem": "",
    "summary": "",
    "key_changes": [""],
    "explicit_kernel_names": [""],
    "trigger_pattern": "",
    "test_files_changed": [""],
    "risk": ""
  }]
}
```

### Markdown：`01_ssbuffer_commits_<date>.md`
必须包含：
1. 元信息表（仓/远端/分支/窗口/标签/总数/命中数/生成日期）；
2. 窗口内**全部**提交表（含非命中，供上下文）；
3. 每个命中 commit 一节：标题/作者/时间/规模/子系统/改动文件/核心改动/显式 kernel 名/触发模式/测试改动/风险；
4. “给下游 skill 的提示”。

## 约束
- 只做 `fetch` 更新 ref，**不 checkout、不 reset、不修改工作区**；工作区可能有本地修改。
- 所有命令在容器内执行；远端写操作（新建输出文件）放在用户目录或本地。
- 时间窗口按 **committer date**，报告开头写明口径。
- 无显式 kernel 名的 commit 必须给出 `trigger_pattern`，供 skill2 做模式匹配。

## 校验清单
- [ ] `matched_commits` 等于 JSON 中 commits 数量；
- [ ] 每个 commit 的 `files` 与 `git show --stat` 一致；
- [ ] 显式 kernel 名已去重；
- [ ] 测试文件改动已单列；
- [ ] 窗口内非命中提交也记录在 MD，便于核对。
