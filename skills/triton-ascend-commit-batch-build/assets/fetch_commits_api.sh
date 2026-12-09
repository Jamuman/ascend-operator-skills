#!/bin/bash
# Read-only: list main-dev commits merged on/after 2026-12-02 via GitHub REST API.
# Usage: bash fetch_commits_api.sh [since_iso]
set -u
SINCE="${1:-2026-12-01T16:00:00Z}"   # 2026-12-02 00:00:00 +08
PROXY="${PROXY:-http://61.254.128.211:3128}"
OUT="${OUT:-/tmp/triton_maindev_commits.json}"

http_proxy="$PROXY" https_proxy="$PROXY" \
  curl -sk "https://api.github.com/repos/triton-lang/triton-ascend/commits?sha=main-dev&since=${SINCE}&per_page=100" \
  -o "$OUT"
echo "saved $OUT ($(wc -c < "$OUT") bytes)"
python3 - "$OUT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("count", len(d))
for x in d:
    c = x["commit"]
    print(x["sha"][:12], c["committer"]["date"], "parents=%d" % len(x["parents"]), "|", c["message"].splitlines()[0][:90])
PY
