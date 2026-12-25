#!/usr/bin/env bash
# Build all variants in parallel, then lint and test. Extra arguments go to pytest.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"
mkdir -p build
declare -A jobs
for v in release asan plain; do scripts/build.sh $v >build/$v.log 2>&1 & jobs[$v]=$!; done
for v in "${!jobs[@]}"; do wait "${jobs[$v]}" || { tail -30 build/$v.log; exit 1; }; done
uv run --project python ruff check python tests
jobs_count=$(nproc); [ "$jobs_count" -le 14 ] || jobs_count=14
exec timeout 180 uv run --project python pytest tests -q -n "$jobs_count" --dist worksteal "$@"
