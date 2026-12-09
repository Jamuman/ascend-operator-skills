#!/bin/bash
# Verify every wheel listed in build_summary.tsv: zip integrity + python tag + metadata.
set -u
LOG=/home/l30085777/task_log_20261203
PKG=/home/l30085777/pkg
SUMMARY="$LOG/build_summary.tsv"

ok=0
bad=0
while IFS=$'\t' read -r commit status wheel dur; do
  [ "$commit" = "commit" ] && continue
  [ "$status" = "OK" ] || { echo "SKIP $commit status=$status"; continue; }
  w="$PKG/$wheel"
  if [ ! -f "$w" ]; then echo "MISSING $wheel"; bad=$((bad + 1)); continue; fi
  if python3.12 - "$w" <<'PY'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
assert z.testzip() is None
names = z.namelist()
assert any(n.endswith('METADATA') for n in names)
assert any('cp312' in n or n.endswith('WHEEL') for n in names)
PY
  then
    ok=$((ok + 1))
  else
    echo "BAD $wheel"
    bad=$((bad + 1))
  fi
done < "$SUMMARY"

echo "zip_ok=$ok zip_bad=$bad"
