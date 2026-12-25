# Status

Updated 2026-12-25.

**Current milestone:** M0 complete. M1 not started.

**Implemented:** build, dependency and test scripts; baseline tests; a Python MCP server with one placeholder tool; the documentation. The tracker's source code is unmodified.

**Verified** (Ubuntu 26.04.1, GCC 15.2, SDL 2.32.10):

- The unmodified tracker builds with CMake, draws its window under Xvfb, plays a test module at the expected 518 Hz, and exits cleanly on SIGINT, also under ASan/UBSan.
- The MCP skeleton works with protocol versions 2025-06-18, 2025-11-25 and 2026-07-28. Claude Code called a tool on a test server built with the same SDK.

**Not verified:** the tracker on a real desktop with real audio; Codex (not logged in here); the CI workflow (never pushed); upstream's `make-linux.sh` (needs SDL2 headers system-wide).

**Known defects:** none of ours. Eight upstream defects in `docs/UPSTREAM.md`, three of them reproduced.

**Unresolved:**

- Response time when the window is hidden or covered (D4; measured in M1)
- Whether cancelling a render leaves the tracker in a good state (U4; M7)
- Whether rendering always ends for every module (handled by a time limit)

**Next task:** M1 in `docs/ROADMAP.md`. Begin with the `PT2_MCP_API` CMake option, an `apiPoll()` that does nothing, and the three hooks; confirm that all tests pass with the option on and off. Then the socket and `hello`.

## Commands

```
scripts/bootstrap-deps.sh            # once
scripts/build.sh release             # or: asan
scripts/test.sh                      # everything; arguments go to pytest
cd release/other && ../../build/release/bin/pt2-clone [song.mod]   # run the tracker
uv run --project python pt2-mcp      # MCP server on stdio
```
