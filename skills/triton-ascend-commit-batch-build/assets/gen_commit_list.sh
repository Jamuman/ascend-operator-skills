#!/bin/bash
# Generate the commit list markdown for main-dev commits merged on/after 2026-12-02.
set -u
REPO=/home/l30085777/triton-ascend-20261203
LOG=/home/l30085777/task_log_20261203
SINCE="2026-12-02 00:00:00 +0800"
OUT="$LOG/commits.md"
cd "$REPO" || exit 1

{
  echo "# triton-ascend main-dev 合入提交清单（2026-12-02 及之后）"
  echo
  echo "- 仓库: https://github.com/triton-lang/triton-ascend"
  echo "- 分支: main-dev"
  echo "- 时间口径: committer date >= 2026-12-02 00:00:00 +0800"
  echo "- 生成时间: $(TZ=Asia/Shanghai date '+%F %T %z')"
  echo "- 提交数: $(git log --since="$SINCE" --format=%H | wc -l)"
  echo
  echo "| # | 短SHA | 完整SHA | 提交时间(+08) | 作者 | 标题 | 编译结果 | Wheel | 耗时(s) |"
  echo "|---|-------|---------|---------------|------|------|----------|-------|---------|"
  i=0
  for s in $(git log --since="$SINCE" --reverse --format=%H); do
    i=$((i + 1))
    line=$(grep -m1 "^$s" "$LOG/build_summary.tsv")
    status=$(echo "$line" | cut -f2)
    whl=$(echo "$line" | cut -f3)
    dur=$(echo "$line" | cut -f4)
    date=$(TZ=Asia/Shanghai git show -s --date=format:'%Y-%m-%d %H:%M:%S' --format=%cd "$s")
    author=$(git show -s --format=%an "$s")
    subj=$(git show -s --format=%s "$s" | sed 's/|/\\|/g')
    echo "| $i | ${s:0:12} | $s | $date | $author | $subj | $status | $whl | $dur |"
  done
} > "$OUT"

cat "$OUT"
