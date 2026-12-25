#!/usr/bin/env bash
# Build both variants in parallel, then lint and test. Extra arguments go to pytest.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"
mkdir -p build
scripts/build.sh release >build/release.log 2>&1 & a=$!
scripts/build.sh asan >build/asan.log 2>&1 & b=$!
wait $a || { tail -30 build/release.log; exit 1; }
wait $b || { tail -30 build/asan.log; exit 1; }
uv run --project python ruff check python tests
exec timeout 180 uv run --project python pytest tests -q -n 4 "$@"
