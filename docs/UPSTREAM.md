# Relation to upstream

| | |
|---|---|
| Repository | https://github.com/8bitbubsy/pt2-clone |
| Fork point | `c33799a35c859fdaa0512b41ca333c68fc51b0bb` (2026-12-12), branch `master` |
| Version | 1.95 (`PROG_VER_STR` in `src/pt2_header.h`), some commits after tag `v1.95` |
| Local tag | `upstream-baseline-1.95-c33799a` |
| Remote | `upstream`, full history, push URL set to `DISABLED` |
| Our branch | `main` |

See everything we changed: `git diff upstream-baseline-1.95-c33799a -- src CMakeLists.txt`.

## License

pt2-clone is BSD 3-Clause, © 2010-2026 Olav Sørensen. `LICENSE` and `LICENSES.txt` are unmodified and must stay in source and binary distributions. Clause 3 forbids using the author's name to endorse this fork. miniflac has its own notice in `src/smploaders/miniflac license.txt`; SDL2 is dynamically linked (zlib license). Our additions use the same BSD 3-Clause license. cJSON is MIT-licensed; its notice is beside it.

## Changes to upstream files

| File | Change |
|---|---|
| `README.md` | Moved to `docs/upstream-README.md`; ours took its place |
| `.gitignore` | Lines appended |
| `CMakeLists.txt` | Option `PT2_MCP_API` (off by default) adding `src/api/` |
| `src/pt2_main.c` | Start, one poll per frame, end of a render before the quit question, stop; inside `#ifdef PT2_MCP_API` |
| `src/pt2_mod2wav.c` | The thread ends the render if it cannot reopen the file for the fade-out (U12); inside `#ifdef` |
| `src/pt2_askbox.c` | One poll per frame in the dialog loop, and a guard so that API calls never open a dialog; inside `#ifdef` |
| `LICENSES.txt` | One line for cJSON |

`src/api/third_party/` holds cJSON 1.7.19 unmodified (MIT), from the tag `v1.7.19` of https://github.com/DaveGamble/cJSON.



## Updating from upstream (ask the owner first)

1. `git fetch upstream && git log --oneline main..upstream/master`
2. Merge on a branch, `merge-upstream-<version>`. Upstream README edits conflict with ours: apply them to `docs/upstream-README.md`.
3. Re-check the assumptions marked † in `ARCHITECTURE.md`, above all the main loop and `askBox()` loop. Run `scripts/test.sh`.
4. Update the table above.

## Upstream defects we must live with

"Verified" means reproduced here. None are fixed in place (decision D9). Reporting them upstream is the owner's call.

| # | Defect | Evidence | How we cope |
|---|---|---|---|
| U1 | On Linux SIGTERM is swallowed the first time and kills without saving the second time. `sigaction(SIGILL \| SIGABRT \| SIGFPE \| SIGSEGV)` in `pt2_main.c` ORs the numbers to 15 = SIGTERM. | Verified, `test_sigterm_exits` | Stop the tracker with SIGINT, which SDL turns into a normal quit (and an "are you sure" dialog when unsaved) |
| U2 | Module loaders never check that the file is long enough; truncated files cause heap over-reads in `loadMod31()` (`memcpy` from the file buffer). `loadMod15()` explicitly ignores the size, so it has the same problem by reading; it was not tested. | Verified with ASan, `test_truncated_module_is_memory_safe` | Check signature and exact size before calling `modLoad()` |
| U3 | MOD2WAV indexes `rowVisitTable[8192]` out of bounds when a row holds `Bxx` with a large target and a later channel holds `E6x` with x > 0. `Bxx` sets the position before the table is used (`calcMod2WavTotalRows()`, and by reading also `jumpLoop()`). | Verified with UBSan: index 16192 | Refuse to render when a row has `B00` or a `Bxx` above `B80` followed by such an `E6x` in a later channel |
| U4 | After cancelling MOD2WAV the thread clears `mod2WavOngoing` itself, so the main loop skips `handleMod2WavEnd()`: the tracker goes on playing with the mixer at the render rate and the dialog stays. | Verified: without our repair `test_cancel_leaves_a_working_tracker` fails | `apiRenderPoll()` notices the state and lets the clean-up run, also when a human cancelled |
| U5 | `modSave()` ignores write errors and reports success, for instance on a full disk. | From reading only | Save to a temporary file, check its size, then rename |
| U6 | Pattern undo is one unlabelled buffer. Undo after switching pattern overwrites the other pattern. | Verified with key presses: pattern 5 got the content of pattern 0 | Own undo with whole songs (D15); a warning in the user guide |
| U7 | `modLoad()` leaks the file handle on some error paths. | From reading only | Pre-validation avoids those paths |
| U8 | The audio callback itself can set and clear `audio.locked` (via `doStopIt()`), so main-thread code that tests the flag may skip a needed lock. | From reading only | Always lock unconditionally |
| U9 | FLAC loading without downsampling writes up to twice the slot size, into the next sample; a frame with more channels than the header says writes through missing buffers. | From reading only | FLAC refused in the API (D17) |
| U10 | 24-bit AIFF data is read misaligned, giving noise, unless the number of values is a multiple of 4. | From reading only | 24-bit AIFF refused in the API |
| U11 | Quitting waits for `mod2WavOngoing` to become false, but the thread only clears it if it saw `abortMod2Wav`. If the render finished by itself since the last frame, the program hangs forever. | Verified: 4 of 4 with a one-row song; `test_quit_just_after_a_short_render` | `apiEndRender()` completes the render before upstream's wait |
| U12 | The MOD2WAV thread does not check that it can reopen the file for the fade-out. If the file was deleted meanwhile, the program crashes. | Verified with ASan by deleting our temporary file during a render with `fade_seconds` | A check in place, inside `#ifdef`: our code cannot guard the thread from outside. The render ends as failed |
| U13 | `updatePaulaLoops()` counts the new loop from `n_start`, which 9xx has moved, so the loop can point behind the sample. | From reading only | Our edits use `apiFollowLoops()`, which counts from the start of the sample |

## Build notes

- Upstream's `make-linux.sh` needs system-wide SDL2 headers. We use CMake through `scripts/build.sh`.
- With the unpacked `libsdl2-dev`, `libSDL2.so` dangles because the runtime library is in the system. CMake then silently chooses `libSDL2.a` and linking fails on `-lXss -ldrm -lgbm ...`. `bootstrap-deps.sh` creates the missing links.
- GCC 15 gives 73 `-Wunused-result` warnings in upstream code. They are expected.
