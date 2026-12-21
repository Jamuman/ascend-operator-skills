#!/usr/bin/env bash
# Discover the runner script and testcase list for a perf test repo.
# Usage: discover_suite.sh [suite_dir] <test_repo_name> [override_list]
#   suite_dir      default: current directory
#   test_repo_name repo/dir name used in the runner's `git clone` line
#   override_list  optional user-supplied case list / -k expression
set -u

if [ $# -lt 1 ]; then
  echo "usage: $0 [suite_dir] <test_repo_name> [override_list]" >&2
  exit 2
fi

if [ -d "$1" ]; then
  suite_dir=$1
  repo_name=${2:-}
  override=${3:-}
else
  suite_dir=.
  repo_name=$1
  override=${2:-}
fi
[ -n "$repo_name" ] || { echo "missing test_repo_name" >&2; exit 2; }

cd "$suite_dir" || exit 1
echo "== suite: $(pwd)"
echo "== repo:  $repo_name"

echo
echo "== runner candidates (scripts containing 'git clone')"
grep -rIl --include='*.sh' --include='*.bash' 'git clone' . 2>/dev/null | while IFS= read -r f; do
  if grep -q -- "$repo_name" "$f"; then
    echo "SCRIPT $f"
    grep -n -- "$repo_name" "$f" | sed 's/^/    /'
  else
    echo "SCRIPT? $f (has git clone, repo name not found)"
  fi
done

echo
echo "== case-list candidates (*.txt with test/case in name)"
find . -maxdepth 4 -type f -name '*.txt' \( -iname '*test*' -o -iname '*case*' \) 2>/dev/null | sort

echo
echo "== references to lists / pytest in scripts"
grep -rIn --include='*.sh' --include='*.bash' -E '(test_list|TEST_LIST|CASE_LIST|pytest|\.txt)' . 2>/dev/null | head -60

if [ -n "$override" ]; then
  echo
  echo "== user override: $override"
fi
