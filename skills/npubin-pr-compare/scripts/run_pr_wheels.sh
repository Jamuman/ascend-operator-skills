#!/bin/bash
# Locate the wheels where npubin changes across an ordered PR wheel list,
# then emit a concise change report. No agent required.
#
# Default strategy (BISECT=1): run only the two endpoints first; if their
# npubin differ, binary-search the ordered list to find every change boundary.
# This avoids running every wheel when there are many PRs.
#
# Usage:
#   run_pr_wheels.sh <wheels.tsv> <test_id> [repo_dir]
#
# wheels.tsv: tab-separated, one wheel per line, in PR order:
#   tag<TAB>prs<TAB>commit<TAB>whl_path
#   (lines starting with '#' and the header line are skipped)
#
# Environment:
#   WORK_ROOT    output root (default: $PWD/npubin_compare_runs/<ts>)
#   VENV_ROOT    venv root   (default: $WORK_ROOT/venvs)
#   CACHE_ROOT   cache root  (default: $WORK_ROOT/results)
#   PERF_ROOT    profiler output root (default: $WORK_ROOT/perf)
#   BISECT=1     endpoint + binary search (default)
#   BISECT=0     run every wheel
#   SKIP_RUN=1   do not install/run; reuse $CACHE_ROOT/cache_<tag>
#   FORCE_RUN=1  re-run wheels even when SKIP_RUN=1
#   PYTHON       python used to create venvs (default: python3)
#   PERF_*       profiler CSV format adapter, passed through to
#                npubin_perf_summary.py (defaults keep the current format):
#                  PERF_FILE_NAME     (kernel_details.csv)
#                  PERF_NAME_COL      (Name)
#                  PERF_SKIP_PREFIX   (acln; empty disables the filter)
#                  PERF_DURATION_COL  (Duration(us))
#                  PERF_METRIC_COLS   (aiv_vec_ratio,aiv_mte2_ratio,aic_mte2_ratio)
#
# Outputs under $WORK_ROOT:
#   results/cache_<tag>/          TRITON_CACHE_DIR per executed wheel
#   logs/pytest_<tag>.log         pytest log per executed wheel
#   results/npubin_compare/
#       npubin_bisect_report.md         primary: boundaries + run trace
#       npubin_change_report.md         grouping of baseline/change wheels
#       npubin_change_concise.csv       one row per identity, grouped wheels
#       npubin_change_by_wheel.csv      full wide table (selected wheels)
#       npubin_perf_summary.csv         single combined table: npubin + perf
#       npubin_pairwise.csv / npubin_summary_by_kernel.csv / npubin_long.csv
#       bisect_log.txt / compare_stdout.txt / report_stdout.txt
#   wheels.csv, run_meta.txt
set -u

if [ $# -lt 2 ]; then
  sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
fi

CONFIG=$1
TEST_ID=$2
REPO=${3:-$PWD}
HERE=$(cd "$(dirname "$0")" && pwd)
CMP=$HERE/npubin_compare.py
DIFF=$HERE/npubin_diff_count.py
REPORT=$HERE/npubin_change_report.py
SUMMARIZE=$HERE/npubin_perf_summary.py
PYTHON=${PYTHON:-python3}

WORK_ROOT=${WORK_ROOT:-$PWD/npubin_compare_runs/$(date +%Y%m%d_%H%M%S)}
VENV_ROOT=${VENV_ROOT:-$WORK_ROOT/venvs}
RES=$WORK_ROOT/results
LOGS=$WORK_ROOT/logs
OUT=$RES/npubin_compare
CACHE_ROOT=${CACHE_ROOT:-$RES}
PERF_ROOT=${PERF_ROOT:-$WORK_ROOT/perf}
BISECT=${BISECT:-1}
SKIP_RUN=${SKIP_RUN:-0}
FORCE_RUN=${FORCE_RUN:-0}
mkdir -p "$RES" "$LOGS" "$OUT" "$PERF_ROOT"

SETENV=${SETENV:-/data/setenv.bash}
[ -f "$SETENV" ] && source "$SETENV" >/dev/null 2>&1
cd "$REPO" || exit 1

TAG=(); PRS=(); COMMIT=(); WHL=()
while IFS=$'\t' read -r tag prs commit whl; do
  tag=$(echo "$tag" | tr -d '\r' | xargs)
  [ -z "$tag" ] && continue
  case "$tag" in \#*|tag) continue ;; esac
  TAG+=("$tag")
  PRS+=("$prs")
  COMMIT+=("$commit")
  WHL+=("$(echo "$whl" | tr -d '\r')")
done < "$CONFIG"

N=${#TAG[@]}
if [ "$N" -lt 2 ]; then
  echo "need at least 2 wheels, got $N" >&2
  exit 1
fi

LOG=$OUT/bisect_log.txt
: > "$LOG"
FAILED=0
declare -A RAN=()
RUN_ORDER=()

log() { echo "$@" | tee -a "$LOG"; }
fail() { echo "ERROR: $*" >&2; exit 1; }

run_wheel() {
  local i=$1
  local tag=${TAG[$i]}
  local cache="$CACHE_ROOT/cache_$tag"
  local logf="$LOGS/pytest_$tag.log"
  local venv="$VENV_ROOT/$tag"
  if [ -n "${RAN[$i]:-}" ]; then return 0; fi
  log "=== run idx=$i tag=$tag (${PRS[$i]}) ==="
  if [ "$SKIP_RUN" != "1" ] || [ "$FORCE_RUN" = "1" ]; then
    if [ ! -x "$venv/bin/python" ]; then
      "$PYTHON" -m venv --system-site-packages "$venv" || { FAILED=1; return 1; }
    fi
    "$venv/bin/pip" install -q --no-deps --force-reinstall "${WHL[$i]}" \
      || { log "[$tag] pip install failed"; FAILED=1; return 1; }
    rm -rf "$cache"
    mkdir -p "$PERF_ROOT/$tag" "$REPO/result_dir"
    local marker="$WORK_ROOT/.run_marker_$tag"
    touch "$marker"
    TRITON_CACHE_DIR="$cache" \
    ASCEND_RT_VISIBLE_DEVICES=${ASCEND_RT_VISIBLE_DEVICES:-0} \
    PYTHONPATH="$REPO" \
      "$venv/bin/python" -m pytest -q "$TEST_ID" \
        --junitxml="$RES/junit_$tag.xml" > "$logf" 2>&1
    local rc=$?
    while IFS= read -r -d '' perf_dir; do
      mv "$perf_dir" "$PERF_ROOT/$tag/"
    done < <(find "$REPO/result_dir" -mindepth 1 -maxdepth 1 -type d \
               -newer "$marker" -print0 2>/dev/null)
    rm -f "$marker"
    [ $rc -ne 0 ] && FAILED=1
  else
    if [ ! -d "$cache" ]; then
      log "[$tag] missing cache: $cache"
      FAILED=1
      return 1
    fi
  fi
  RAN[$i]=1
  RUN_ORDER+=("$i")
  local n
  n=$(find "$cache" -name '*.npubin' 2>/dev/null | wc -l)
  log "[$tag] npubin=$n  $(grep -E '[0-9]+ (passed|failed)' "$logf" 2>/dev/null | tail -1)"
  return 0
}

# returns 0 = same, 1 = differs, 2 = run/compare error
same_state() {
  local i=$1 j=$2 out rc
  run_wheel "$i" || return 2
  run_wheel "$j" || return 2
  out=$(python3 "$DIFF" \
    "A=$CACHE_ROOT/cache_${TAG[$i]}" "B=$CACHE_ROOT/cache_${TAG[$j]}" 2>&1)
  rc=$?
  log "[cmp] ${TAG[$i]} vs ${TAG[$j]}: $out"
  return $rc
}

# returns 0 = differs, 1 = same, 2 = error
state_diff() {
  same_state "$1" "$2"
  local rc=$?
  case $rc in
    0) return 1 ;;
    1) return 0 ;;
    *) return 2 ;;
  esac
}

FOUND=""
# Find the first index in (lo, hi] whose state differs from state[lo].
# Sets FOUND; returns 0 if found, 1 if state[lo] == state[hi].
find_next_change() {
  local lo=$1 hi=$2 mid rc
  FOUND=""
  state_diff "$lo" "$hi"; rc=$?
  [ $rc -eq 2 ] && fail "compare idx $lo vs $hi"
  [ $rc -eq 1 ] && return 1
  while [ $((hi - lo)) -gt 1 ]; do
    mid=$(( (lo + hi) / 2 ))
    state_diff "$lo" "$mid"; rc=$?
    [ $rc -eq 2 ] && fail "compare idx $lo vs $mid"
    if [ $rc -eq 0 ]; then
      hi=$mid
    else
      lo=$mid
    fi
  done
  FOUND=$hi
  return 0
}

CHANGES=()
ENDPOINT_RESULT="SAME"
if [ "$BISECT" = "1" ]; then
  log "[bisect] endpoint ${TAG[0]} vs ${TAG[$((N-1))]}"
  state_diff 0 $((N-1)); rc=$?
  case $rc in
    0) ENDPOINT_RESULT="DIFF" ;;
    1) ENDPOINT_RESULT="SAME" ;;
    *) fail "endpoint comparison failed" ;;
  esac
  log "[bisect] endpoints: $ENDPOINT_RESULT"
  if [ "$ENDPOINT_RESULT" = "DIFF" ]; then
    start=0
    while [ "$start" -lt $((N-1)) ]; do
      if find_next_change "$start" $((N-1)); then
        CHANGES+=("$FOUND")
        log "[change] first change after idx $start is idx $FOUND (${TAG[$FOUND]}, ${PRS[$FOUND]})"
        start=$FOUND
      else
        break
      fi
    done
  fi
else
  for i in $(seq 0 $((N-1))); do
    run_wheel "$i" || true
  done
  for i in $(seq 1 $((N-1))); do
    state_diff $((i-1)) "$i"; rc=$?
    [ $rc -eq 2 ] && fail "compare idx $((i-1)) vs $i"
    [ $rc -eq 0 ] && CHANGES+=("$i")
  done
  [ ${#CHANGES[@]} -gt 0 ] && ENDPOINT_RESULT="DIFF"
fi

# Wheels used by the final report: baseline + every change boundary + last.
KEY=()
add_key() {
  local x=$1 k
  for k in "${KEY[@]:-}"; do
    [ "$k" = "$x" ] && return
  done
  KEY+=("$x")
}
if [ "$BISECT" = "1" ]; then
  add_key 0
  for c in ${CHANGES[@]+"${CHANGES[@]}"}; do add_key "$c"; done
  add_key $((N-1))
else
  for i in $(seq 0 $((N-1))); do add_key "$i"; done
fi

WHEELS_CSV=$WORK_ROOT/wheels.csv
{
  echo "tag,prs,commit,whl_md5,whl_path"
  for i in $(seq 0 $((N-1))); do
    printf '"%s","%s","%s","%s","%s"\n' \
      "${TAG[$i]}" "${PRS[$i]}" "${COMMIT[$i]}" \
      "$(md5sum "${WHL[$i]}" 2>/dev/null | awk '{print $1}')" "${WHL[$i]}"
  done
} > "$WHEELS_CSV"

ARGS=()
for i in "${KEY[@]}"; do
  ARGS+=("wheel_${TAG[$i]}=$CACHE_ROOT/cache_${TAG[$i]}")
done

python3 "$CMP" "${ARGS[@]}" \
  -o "$OUT/npubin_change_by_wheel.csv" \
  --long-csv "$OUT/npubin_long.csv" \
  --summary-csv "$OUT/npubin_summary_by_kernel.csv" \
  --pairwise-csv "$OUT/npubin_pairwise.csv" \
  > "$OUT/compare_stdout.txt" 2>&1

python3 "$REPORT" "${ARGS[@]}" \
  --meta "$WHEELS_CSV" \
  --test-id "$TEST_ID" \
  --md "$OUT/npubin_change_report.md" \
  --csv "$OUT/npubin_change_concise.csv" \
  > "$OUT/report_stdout.txt" 2>&1

python3 "$SUMMARIZE" \
  --wheels "$WHEELS_CSV" \
  --cache-root "$CACHE_ROOT" \
  --perf-root "$PERF_ROOT" \
  --out "$OUT/npubin_perf_summary.csv" \
  > "$OUT/perf_summary_stdout.txt" 2>&1

# Primary concise artifact: change boundaries and the wheels actually executed.
{
  echo "# npubin 二分定位报告"
  echo
  echo "- 用例: \`$TEST_ID\`"
  echo "- wheel 总数: $N"
  echo "- 实际运行: ${#RUN_ORDER[@]}"
  echo "- 运行顺序: $(for i in ${RUN_ORDER[@]+"${RUN_ORDER[@]}"}; do printf '%s ' "${TAG[$i]}"; done)"
  echo "- 端点对比: \`${TAG[0]}\` vs \`${TAG[$((N-1))]}\` → **$ENDPOINT_RESULT**"
  echo
  if [ ${#CHANGES[@]} -eq 0 ]; then
    echo "## 结论"
    echo
    if [ "$ENDPOINT_RESULT" = "SAME" ]; then
      echo "端点 npubin 一致，未发现变化（二分假设：区间内不存在 A→B→A 的短暂回退）。"
    else
      echo "端点不一致但未定位到边界，请检查运行日志。"
    fi
  else
    echo "## 变化边界"
    echo
    echo "| # | 前一状态 wheel | 变化 wheel | PR | commit | 变化身份数 |"
    echo "|---|---|---|---|---|---|"
    prev=0
    n=0
    for c in ${CHANGES[@]+"${CHANGES[@]}"}; do
      n=$((n + 1))
      out=$(python3 "$DIFF" \
        "A=$CACHE_ROOT/cache_${TAG[$prev]}" "B=$CACHE_ROOT/cache_${TAG[$c]}" 2>&1)
      changed=$(echo "$out" | sed -n 's/.*changed=\([0-9]*\).*/\1/p')
      total=$(echo "$out" | sed -n 's/.*variants=\([0-9]*\).*/\1/p')
      echo "| $n | \`${TAG[$prev]}\` | \`${TAG[$c]}\` | ${PRS[$c]} | ${COMMIT[$c]:0:8} | ${changed:-?}/${total:-?} |"
      prev=$c
    done
    echo
    echo "结论：npubin 在以上 \`变化 wheel\` 处首次与前一状态不同；其后直至下一个边界保持不变。"
  fi
  echo
  echo "## 产物"
  echo
  echo "- \`npubin_perf_summary.csv\`：**综合表**（npubin 状态 + 性能）"
  echo "- \`npubin_change_report.md\`：基线/边界 wheel 的等价分组"
  echo "- \`npubin_change_concise.csv\`：每身份一行，含 wheel 分组"
  echo "- \`npubin_change_by_wheel.csv\`：所选 wheel 的完整 md5 集合表"
} > "$OUT/npubin_bisect_report.md"

{
  echo "test_id=$TEST_ID"
  echo "repo=$REPO"
  echo "repo_commit=$(git -C "$REPO" rev-parse HEAD 2>/dev/null)"
  echo "python=$("$PYTHON" -V 2>&1)"
  echo "device=ASCEND_RT_VISIBLE_DEVICES=${ASCEND_RT_VISIBLE_DEVICES:-0}"
  echo "bisect=$BISECT"
  echo "skip_run=$SKIP_RUN"
  echo "wheels_total=$N"
  echo "wheels_run=${#RUN_ORDER[@]}"
  echo "changes=$(for c in ${CHANGES[@]+"${CHANGES[@]}"}; do printf '%s ' "${TAG[$c]}"; done)"
} > "$WORK_ROOT/run_meta.txt"

cat "$OUT/npubin_bisect_report.md"
echo
cat "$OUT/perf_summary_stdout.txt"
echo "RESULT_DIR=$OUT"
[ $FAILED -ne 0 ] && exit 1
exit 0
