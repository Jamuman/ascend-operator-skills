#!/bin/bash
# Build one triton-ascend wheel per commit merged on/after SINCE.
# Runs inside the build container (target Python, manylinux).
#
# Required env:
#   REPO    source clone path
#   LOG     task log dir
#   PKG     wheel output dir
#   LLVM    prebuilt LLVM install dir (must match cmake/llvm-hash.txt)
#   SINCE   git log --since value, e.g. "2026-12-02 00:00:00 +0800"
# Optional env:
#   PYTHON  interpreter (default python3)
#   PROXY   http(s) proxy URL; unset to skip
set -u

: "${REPO:?REPO is required}"
: "${LOG:?LOG is required}"
: "${PKG:?PKG is required}"
: "${LLVM:?LLVM is required}"
: "${SINCE:?SINCE is required}"
PYTHON="${PYTHON:-python3}"

export GIT_SSL_NO_VERIFY=1
export LLVM_SYSPATH="$LLVM"
export TRITON_BUILD_WITH_CCACHE=true
export TRITON_BUILD_WITH_CLANG_LLD=true
export TRITON_BUILD_PROTON=OFF
export TRITON_BUILD_TD=ON
export TRITON_WHEEL_NAME=triton-ascend
export TRITON_APPEND_CMAKE_ARGS="-DTRITON_BUILD_UT=OFF"
export MAX_JOBS=$(( $(nproc) / 3 ))
if [ -n "${PROXY:-}" ]; then
  export http_proxy="$PROXY" https_proxy="$PROXY"
fi

mkdir -p "$LOG" "$PKG"
cd "$REPO" || exit 1

echo "[$(date '+%F %T')] init submodule" | tee -a "$LOG/build_all.log"
git submodule sync --recursive >>"$LOG/build_all.log" 2>&1
git submodule update --init --depth 1 >>"$LOG/build_all.log" 2>&1

SUMMARY="$LOG/build_summary.tsv"
if [ ! -f "$SUMMARY" ]; then
  printf "commit\tstatus\twheel\tduration_s\n" > "$SUMMARY"
fi

COMMITS=$(git log --since="$SINCE" --reverse --format=%H)
for s in $COMMITS; do
  short=${s:0:12}
  logf="$LOG/build_$short.log"
  if grep -q "^$s	OK" "$SUMMARY" 2>/dev/null; then
    echo "[$(date '+%F %T')] skip $short (already OK)"
    continue
  fi
  echo "[$(date '+%F %T')] START $s" | tee -a "$logf"
  if ! git checkout -f "$s" >>"$logf" 2>&1; then
    printf "%s\tCHECKOUT_FAIL\t-\t0\n" "$s" >> "$SUMMARY"
    continue
  fi
  git submodule update --init --depth 1 >>"$logf" 2>&1
  rm -rf dist triton_ascend.egg-info
  start=$(date +%s)
  "$PYTHON" setup.py bdist_wheel >>"$logf" 2>&1
  rc=$?
  end=$(date +%s)
  dur=$((end - start))
  if [ $rc -eq 0 ]; then
    whl=$(ls -t dist/*.whl 2>/dev/null | head -1)
    if [ -n "$whl" ]; then
      cp -f "$whl" "$PKG"/
      printf "%s\tOK\t%s\t%s\n" "$s" "$(basename "$whl")" "$dur" >> "$SUMMARY"
      echo "[$(date '+%F %T')] OK $short -> $(basename "$whl") (${dur}s)" | tee -a "$logf"
    else
      printf "%s\tNO_WHEEL\t-\t%s\n" "$s" "$dur" >> "$SUMMARY"
    fi
  else
    printf "%s\tBUILD_FAIL\t-\t%s\n" "$s" "$dur" >> "$SUMMARY"
    echo "[$(date '+%F %T')] BUILD_FAIL $short rc=$rc (${dur}s)" | tee -a "$logf"
  fi
done

echo "[$(date '+%F %T')] ALL_DONE" | tee -a "$LOG/build_all.log"
