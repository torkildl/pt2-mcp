#!/usr/bin/env bash
# Start the tracker so that an MCP client can control it.
# Usage: scripts/run-tracker.sh MUSIC_DIR [song.mod]
# MUSIC_DIR is the only place where the MCP client can read and write files.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
exe="$root/build/release/bin/pt2-clone"
if [ $# -lt 1 ] || [ $# -gt 2 ]; then echo "usage: $0 MUSIC_DIR [song.mod]" >&2; exit 2; fi
[ -d "$1" ] || { echo "error: $1 is not a directory" >&2; exit 1; }
[ -x "$exe" ] || { echo "error: the tracker is not built; run scripts/build.sh" >&2; exit 1; }
music="$(cd "$1" && pwd -P)"
case "$music" in *:*) echo "error: the directory name must not contain a colon" >&2; exit 1 ;; esac
song=(); if [ $# -eq 2 ]; then song=("$(realpath -e "$2")"); fi
cd "$root/release/other" # protracker.ini is read from here
PT2_MCP=1 PT2_MCP_ROOTS="$music" exec "$exe" "${song[@]}"
