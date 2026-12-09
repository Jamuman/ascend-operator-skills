#!/bin/bash
# Build one triton-ascend wheel per main-dev commit merged on/after 2026-12-02.
# Runs inside the ta_build container (python3.12, manylinux_2_28).
set -u

REPO=/home/l30085777/triton-ascend-20261203
LOG=/home/l30085777/task_log_20261203
PKG=/home/l30085777/pkg
LLVM=/home/shared/llvm-install-f6ded0b-1128
SINCE="2026-12-02 00:00:00 +0800"

export http_proxy=http://61.254.128.211:3128
export https_proxy=http://61.254.128.211:3128
export GIT_SSL_NO_VERIFY=1
export LLVM_SYSPATH="$LLVM"
export TRITON_BUILD_WITH_CCACHE=true
export TRITON_BUILD_WITH_CLANG_LLD=true
export TRITON_BUILD_PROTON=OFF
export TRITON_BUILD_TD=ON
export TRITON_WHEEL_NAME=triton-ascend
export TRITON_APPEND_CMAKE_ARGS="-DTRITON_BUILD_UT=OFF"
export MAX_JOBS=$(( $(nproc) / 3 ))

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
  python3.12 setup.py bdist_wheel >>"$logf" 2>&1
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
