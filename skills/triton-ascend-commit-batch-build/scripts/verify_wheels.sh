#!/bin/bash
# Verify every wheel listed in build_summary.tsv: zip integrity + metadata.
# Required env: LOG, PKG
# Optional env: PYTHON (default python3)
set -u
: "${LOG:?LOG is required}"
: "${PKG:?PKG is required}"
PYTHON="${PYTHON:-python3}"
SUMMARY="$LOG/build_summary.tsv"

ok=0
bad=0
while IFS=$'\t' read -r commit status wheel dur; do
  [ "$commit" = "commit" ] && continue
  [ "$status" = "OK" ] || { echo "SKIP $commit status=$status"; continue; }
  w="$PKG/$wheel"
  if [ ! -f "$w" ]; then echo "MISSING $wheel"; bad=$((bad + 1)); continue; fi
  if "$PYTHON" - "$w" <<'PY'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
assert z.testzip() is None
names = z.namelist()
assert any(n.endswith('METADATA') for n in names)
assert any(n.endswith('WHEEL') for n in names)
PY
  then
    ok=$((ok + 1))
  else
    echo "BAD $wheel"
    bad=$((bad + 1))
  fi
done < "$SUMMARY"

echo "zip_ok=$ok zip_bad=$bad"
