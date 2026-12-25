# Testing

`scripts/test.sh` builds release and ASan variants in parallel, runs `ruff`, then all tests on 4 workers (about 6 s now). Extra arguments go to pytest: `scripts/test.sh -k pitch`.

## Builds

| Variant | Flags | Use |
|---|---|---|
| `release` | upstream flags, `NDEBUG` | Audio and GUI tests, daily use |
| `asan` | AddressSanitizer, UBSan, `_DEBUG` | Everything else. `_DEBUG` enables upstream's `ASSERT` and turns off its crash handler, which would open a blocking message box. |

## Without screen or speakers

- `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`: no window, but main loop and audio callback run normally.
- `SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=out.raw`: writes the real callback output (48 kHz, 16-bit stereo) in real time, about 11 MB a minute.
- `Xvfb` with `SDL_VIDEODRIVER=x11` and ImageMagick's `import` for screenshots.
- `HOME` points to a temporary folder, so no user configuration is read. `protracker.ini` is read from the working directory.

## Pitfalls

- Stop the tracker with SIGINT, not SIGTERM (UPSTREAM, U1). With unsaved changes SIGINT opens a dialog, so tests that modify must then use SIGKILL.
- A process started with `&` in a non-interactive shell ignores SIGINT. Start it from Python.
- Every wait needs a time limit. The `tracker` fixture kills what it started.

## Layers

| Layer | Status |
|---|---|
| Baseline behaviour of the tracker (`test_baseline.py`) | Exists |
| MCP over stdio in both eras (`test_mcp_stdio.py`) | Exists |
| API against a real tracker, one file per milestone | From M1 |
| Notation and analysis, pure Python | From M3 |
| Saved modules checked by the independent parser in `tests/modfile.py` (which so far only writes) | From M5 |
| Fuzzing of requests and files under ASan | M1, M5, M6 |
| Build without `PT2_MCP_API` stays identical in behaviour | From M1 |

Known upstream defects are strict `xfail` tests: if one starts passing, the run fails and `docs/UPSTREAM.md` must be updated.

CI (`.github/workflows/ci.yml`) runs the same script. It has not run yet, since nothing is pushed.
