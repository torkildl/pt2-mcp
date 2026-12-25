# Testing

`scripts/test.sh` builds three variants in parallel, runs `ruff`, then all tests on up to 14 workers (about 25 s on 22 cores). Extra arguments go to pytest: `scripts/test.sh -k pitch`.

## Builds

| Variant | Flags | Use |
|---|---|---|
| `release` | upstream flags, `NDEBUG` | Audio and GUI tests, daily use |
| `asan` | AddressSanitizer, UBSan, `_DEBUG` | Everything else. `_DEBUG` enables upstream's `ASSERT` and turns off its crash handler, which would open a blocking message box. |
| `plain` | as release, without `PT2_MCP_API` | Shows that the tracker without our code still builds and behaves the same |

## Without screen or speakers

- `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`: no window, but main loop and audio callback run normally.
- `SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=out.raw`: writes the real callback output (48 kHz, 16-bit stereo) in real time, about 11 MB a minute.
- `Xvfb` with `SDL_VIDEODRIVER=x11` and ImageMagick's `import` for screenshots.
- `HOME` points to a temporary folder, so no user configuration is read. `protracker.ini` is read from the working directory.

## Pitfalls

- Stop the tracker with SIGINT, not SIGTERM (UPSTREAM, U1). With unsaved changes SIGINT opens a dialog, so tests that modify must then use SIGKILL.
- A process started with `&` in a non-interactive shell ignores SIGINT. Start it from Python.
- Xvfb needs `-noreset`: otherwise it restarts when its last client leaves, and a tracker starting at that moment finds no display.
- SDL shows error boxes from a forked child, so tests kill whole process groups.
- Every wait needs a time limit. The `tracker` fixture kills what it started.

## What is tested where

| File | Covers |
|---|---|
| `test_baseline.py` | The tracker itself, with and without our code: window, pitch of the sound, clean exit |
| `test_api_connection.py` | Socket start, stop, stale and duplicate sockets, malformed and oversized input, 10 000 mutated lines, limits, timeouts, reading during playback and dialogs |
| `test_api_edit.py` | Batches, 33 kinds of invalid operation, busy states, save and load of all 100 patterns, damaged modules, paths, overwriting, unsaved work, conflicts, undo, checkpoints, leaks |
| `test_api_sample.py` | All import formats, damaged files, limits, export |
| `test_api_play.py` | Playback control, and what is heard |
| `test_api_render.py` | Repeatable output, limits, cancelling, quitting during a render |
| `test_mcp_stdio.py`, `test_mcp_tools.py` | The MCP server through a real pipe: three protocol versions, missing, restarted and frozen tracker, messages, two agents, **the complete MVP scenario** |
| `test_analysis.py` | Known answers; and against the tracker's own renderer: durations of songs with any mix of jumps, breaks, loops and delays, and how much of the time a channel is heard |
| `test_python_units.py`, `test_docs.py` | Notation, effects, synthesis; documentation and example module |

Every test uses the real tracker; nothing is mocked. "Human" input is real key presses and mouse clicks (XTEST) in a window on a virtual display. Files are checked with `tests/modfile.py` and `tests/soundfile.py`, which share no code with the tracker. All music and sound is synthetic.

**Is a test worth anything?** Break the code on purpose and see whether it fails. The review did so in 29 places; the results are in `docs/REVIEW.md`. Run a new regression test against the code before the fix as well.

**Not covered by automatic tests:** a real desktop, sound card and ears. The "sound" tests read what SDL would send to the sound card. A test with a real agent costs model use and is done by hand: start `scripts/run-tracker.sh`, then `claude -p "..." --mcp-config file.json --strict-mcp-config --allowedTools mcp__pt2`.

Known upstream defects are strict `xfail` tests: if one starts passing, the run fails and `docs/UPSTREAM.md` must be updated.

CI (`.github/workflows/ci.yml`) runs the same script. It has not run yet, since nothing is pushed.
