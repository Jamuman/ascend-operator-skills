#!/usr/bin/env bash
# Extract bishengir from a triton-ascend wheel and report how to use it.
# Usage: ensure_bishengir.sh <wheel> [out_root]
#   wheel     path to triton_ascend-*.whl
#   out_root  extraction root, default: ./.bishengir
# Prints the bin directory; does NOT edit setenv.bash or PATH.
set -eu

[ $# -ge 1 ] || { echo "usage: $0 <wheel> [out_root]" >&2; exit 2; }
wheel=$1
out_root=${2:-./.bishengir}

[ -f "$wheel" ] || { echo "wheel not found: $wheel" >&2; exit 1; }
command -v unzip >/dev/null 2>&1 || { echo "unzip not found" >&2; exit 1; }

tag=$(basename "$wheel" .whl | tr '+' '_' | tr -c 'A-Za-z0-9._-' '_')
dest="$out_root/$tag"
mkdir -p "$dest"

unzip -q -o "$wheel" 'triton/backends/ascend/bishengir/*' -d "$dest"
bin="$dest/triton/backends/ascend/bishengir/bin"
[ -x "$bin/bishengir-compile" ] || { echo "bishengir-compile not found under $bin" >&2; exit 1; }

echo "== current PATH binary"
if command -v bishengir-compile >/dev/null 2>&1; then
  echo "path: $(command -v bishengir-compile)"
  bishengir-compile --version 2>&1 | head -3 || true
else
  echo "path: (not found)"
fi

echo
echo "== wheel binary"
echo "path: $bin/bishengir-compile"
"$bin/bishengir-compile" --version 2>&1 | head -3 || true

echo
echo "PREPEND_PATH=$bin"
echo "If different from the current binary, add this line near the top of script/setenv.bash:"
echo "export PATH=$bin:\$PATH"
