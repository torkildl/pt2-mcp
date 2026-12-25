#!/usr/bin/env bash
# Usage: scripts/build.sh [release|asan]   Output: build/<variant>/bin/pt2-clone
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; variant="${1:-release}"
prefix="$root/.deps/prefix"; multi="$(gcc -print-multiarch)"
flags=""; args=()
if [ -e "$prefix/usr/include/SDL2/SDL.h" ]; then
  flags="-isystem $prefix/usr/include -isystem $prefix/usr/include/$multi"
  args+=("-DSDL2_DIR=$prefix/usr/lib/$multi/cmake/SDL2")
fi
case "$variant" in
  release) flags="$flags -DNDEBUG" ;;
  # _DEBUG enables ASSERT() and disables the crash handler (which opens a blocking message box).
  # -O3 -ffast-math come from upstream CMakeLists.txt and still apply.
  asan) flags="$flags -D_DEBUG -g -fno-omit-frame-pointer -fsanitize=address,undefined" ;;
  *) echo "unknown variant: $variant" >&2; exit 2 ;;
esac
cmake -S "$root" -B "$root/build/$variant" "${args[@]}" -DCMAKE_C_FLAGS="$flags" \
  -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$root/build/$variant/bin" >"/dev/null"
cmake --build "$root/build/$variant" -j"$(nproc)"
