#!/bin/bash
# Read-only: list commits on a branch merged on/after SINCE via GitHub REST API.
# Usage: bash fetch_commits_api.sh [since_iso]
# Env: REPO_SLUG (default triton-lang/triton-ascend), BRANCH (default main-dev),
#      PROXY (optional), OUT (default /tmp/<slug>_commits.json)
set -u
SINCE="${1:-2026-12-01T16:00:00Z}"
REPO_SLUG="${REPO_SLUG:-triton-lang/triton-ascend}"
BRANCH="${BRANCH:-main-dev}"
OUT="${OUT:-/tmp/$(echo "$REPO_SLUG" | tr '/' '_')_${BRANCH}_commits.json}"

if [ -n "${PROXY:-}" ]; then
  http_proxy="$PROXY" https_proxy="$PROXY" \
    curl -s "https://api.github.com/repos/${REPO_SLUG}/commits?sha=${BRANCH}&since=${SINCE}&per_page=100" -o "$OUT"
else
  curl -s "https://api.github.com/repos/${REPO_SLUG}/commits?sha=${BRANCH}&since=${SINCE}&per_page=100" -o "$OUT"
fi
echo "saved $OUT ($(wc -c < "$OUT") bytes)"
python3 - "$OUT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("count", len(d))
for x in d:
    c = x["commit"]
    print(x["sha"][:12], c["committer"]["date"], "parents=%d" % len(x["parents"]), "|", c["message"].splitlines()[0][:90])
PY
