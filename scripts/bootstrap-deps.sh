#!/usr/bin/env bash
# Provide SDL2 headers and Xvfb WITHOUT root, by unpacking Ubuntu packages into .deps/.
# No-op for whatever is already installed system-wide. Nothing outside the repo is touched.
# With root, the equivalent is: sudo apt install libsdl2-dev xvfb
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
deps="$root/.deps"; prefix="$deps/prefix"; multi="$(gcc -print-multiarch)"
# Generated directories: keep them out of Dropbox sync if this checkout happens to be in Dropbox.
for d in .deps build python/.venv; do
  mkdir -p "$root/$d"
  python3 -c 'import os,sys; os.setxattr(sys.argv[1], "user.com.dropbox.ignored", b"1")' "$root/$d" 2>/dev/null || true
done
want=()
pkg-config --exists sdl2 2>/dev/null || [ -e "$prefix/usr/include/SDL2/SDL.h" ] || want+=(libsdl2-dev)
command -v Xvfb >/dev/null || [ -x "$prefix/usr/bin/Xvfb" ] || want+=(xvfb)
if [ ${#want[@]} -eq 0 ]; then echo "deps: nothing to do"; exit 0; fi
mkdir -p "$deps/debs" "$prefix"
( cd "$deps/debs" && apt-get download "${want[@]}" )
for pkg in "${want[@]}"; do dpkg-deb -x "$deps/debs/${pkg}"_*.deb "$prefix"; done
# The -dev package's libSDL2.so symlinks point at the runtime library, which lives in the system.
if [[ " ${want[*]} " == *" libsdl2-dev "* ]]; then
  runtime="/usr/lib/$multi/libSDL2-2.0.so.0"
  [ -e "$runtime" ] || { echo "error: $runtime missing; install libsdl2-2.0-0" >&2; exit 1; }
  # Both link targets are needed: with a dangling libSDL2.so CMake silently picks libSDL2.a,
  # which then fails to link (-lXss, -ldrm, ...).
  real="$(readlink -f "$runtime")"
  ln -sf "$real" "$prefix/usr/lib/$multi/libSDL2-2.0.so.0"
  ln -sf "$real" "$prefix/usr/lib/$multi/$(readlink "$prefix/usr/lib/$multi/libSDL2.so")"
fi
echo "deps: unpacked ${want[*]} into $prefix"
