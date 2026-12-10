#!/bin/bash
# Generate the commit list markdown from build_summary.tsv.
# Required env: REPO, LOG, SINCE
# Optional env: BRANCH (default main-dev), REPO_URL
set -u
: "${REPO:?REPO is required}"
: "${LOG:?LOG is required}"
: "${SINCE:?SINCE is required}"
BRANCH="${BRANCH:-main-dev}"
REPO_URL="${REPO_URL:-https://github.com/triton-lang/triton-ascend}"
OUT="$LOG/commits.md"
cd "$REPO" || exit 1

{
  echo "# triton-ascend ${BRANCH} 合入提交清单（${SINCE} 及之后）"
  echo
  echo "- 仓库: ${REPO_URL}"
  echo "- 分支: ${BRANCH}"
  echo "- 时间口径: committer date >= ${SINCE}"
  echo "- 生成时间: $(date '+%F %T %z')"
  echo "- 提交数: $(git log --since="$SINCE" --format=%H | wc -l)"
  echo
  echo "| # | 短SHA | 完整SHA | 提交时间 | 作者 | 标题 | 编译结果 | Wheel | 耗时(s) |"
  echo "|---|-------|---------|----------|------|------|----------|-------|---------|"
  i=0
  for s in $(git log --since="$SINCE" --reverse --format=%H); do
    i=$((i + 1))
    line=$(grep -m1 "^$s" "$LOG/build_summary.tsv")
    status=$(echo "$line" | cut -f2)
    whl=$(echo "$line" | cut -f3)
    dur=$(echo "$line" | cut -f4)
    date=$(git show -s --date=format:'%Y-%m-%d %H:%M:%S' --format=%cd "$s")
    author=$(git show -s --format=%an "$s")
    subj=$(git show -s --format=%s "$s" | sed 's/|/\\|/g')
    echo "| $i | ${s:0:12} | $s | $date | $author | $subj | $status | $whl | $dur |"
  done
} > "$OUT"

cat "$OUT"
