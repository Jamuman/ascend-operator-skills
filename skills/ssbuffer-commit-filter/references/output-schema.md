# 输出格式（固定 schema）

## JSON：`ssbuffer-commit-analysis/v1`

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

## Markdown：`01_ssbuffer_commits_<date>.md`

必须包含：

1. 元信息表（仓/远端/分支/窗口/标签/总数/命中数/生成日期）；
2. 窗口内**全部**提交表（含非命中，供上下文）；
3. 每个命中 commit 一节：标题/作者/时间/规模/子系统/改动文件/核心改动/显式 kernel 名/触发模式/测试改动/风险；
4. “给下游 skill 的提示”。
