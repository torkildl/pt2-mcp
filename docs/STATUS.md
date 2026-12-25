# Status

Updated 2026-12-25.

**Current milestone:** M0 to M8 in `docs/ROADMAP.md` are complete. The MVP scenario passes. What is left needs the owner, see below.

**Implemented:** the tracker's JSON API (`src/api/`, 29 methods), the MCP server (`python/`, 45 tools), undo and checkpoints, conflict detection, WAV rendering, analysis, start script, example tune, user guide. Upstream files have 23 added lines, all switched off without `PT2_MCP_API`.

**Verified** (Ubuntu 26.04.1, GCC 15.2, SDL 2.32.10, Python 3.14):

- `scripts/test.sh`: 172 passed, 2 expected failures (upstream defects U1 and U2), about 15 s. Also from a fresh clone.
- The complete MVP scenario through MCP against the real tracker, with key presses for the human part, on a virtual display.
- Claude Code 2.1.358, twice, on a tracker without a real screen: composed, arranged, played, validated and saved a tune; and loaded, analysed, extended, rendered and saved the example while another client changed the same pattern. It noticed, read again and kept the other change.
- On the owner's desktop with real sound (2026-12-25): Claude Code composed, saved, rendered and played a 46-second tune with synthesized samples. The owner heard it and nothing sounded off. The automated tests still only read what would go to the sound card.

**Not verified:**

- Response time when the window is hidden or covered (D4). 17 ms at most on a virtual display.
- Codex: not logged in on this machine. Its configuration is documented but untested.
- The CI workflow: never pushed.
- Rendering with a full disk, and file systems without hard links: handled in the code, not tested.
- VBlank timing: song durations in `analyze_song` assume CIA timing, the default.

**Known defects:** none of ours. Upstream defects and how we cope with them are in `docs/UPSTREAM.md`.

**Limits by choice:** no changes while the song plays (D18), no FLAC import (D17), Linux only.

**Next task:** a trial by the owner (below), then whatever it shows. If there is nothing, the first item under "Later" in the roadmap: editing while the song plays. Begin by reading D18 and "Audio lock" in `docs/ARCHITECTURE.md`; the change is to let `apply_edits` through in `src/api/api.c` when playing, with tests that listen to the output.

**Needs the owner:**

1. Continue the trial on the desktop, following `docs/USER_GUIDE.md`; composing and playing with sound works. Cover or minimise the tracker window and ask the agent for something, to see whether it becomes slow.
2. `codex login`, so that Codex can be tested.
3. Decide whether to publish the repository; CI runs only then.

## Commands

```
scripts/bootstrap-deps.sh            # once
scripts/build.sh release             # or: asan, plain (without our code)
scripts/test.sh                      # everything; arguments go to pytest
scripts/run-tracker.sh MUSIC_DIR     # tracker with agent access to that folder
uv run --project python pt2-mcp      # MCP server on stdio
uv run --project python python scripts/make-example.py   # rebuild examples/example.mod
```
