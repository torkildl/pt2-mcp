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

pt2-clone is BSD 3-Clause, © 2010-2026 Olav Sørensen. `LICENSE` and `LICENSES.txt` are unmodified and must stay in source and binary distributions. Clause 3 forbids using the author's name to endorse this fork. miniflac has its own notice in `src/smploaders/miniflac license.txt`; SDL2 is dynamically linked (zlib license). Our additions use the same BSD 3-Clause license. When cJSON is vendored (M1), its MIT notice must be added to `LICENSES.txt`.

## Changes to upstream files

| File | Change |
|---|---|
| `README.md` | Moved to `docs/upstream-README.md`; ours took its place |
| `.gitignore` | Lines appended |

Planned for M1, all inside `#ifdef PT2_MCP_API`: `CMakeLists.txt` (option and one source glob), `src/pt2_main.c` (init, one poll call in the main loop, shutdown) and `src/pt2_askbox.c` (one poll call in the dialog loop, and a guard so API calls never open a dialog).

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
| U3 | MOD2WAV indexes `rowVisitTable[8192]` out of bounds when a row holds `Bxx` with a large target and a later channel holds `E6x` with x > 0. `Bxx` sets the position before the table is used (`calcMod2WavTotalRows()`, and by reading also `jumpLoop()`). | Verified with UBSan: index 16192 | Refuse to render when any row has `Bxx` followed by such an `E6x` in a later channel |
| U4 | Cancelling MOD2WAV looks racy: the thread clears `mod2WavOngoing` itself, so the main loop may skip `handleMod2WavEnd()`, leaving the dialog up and the mixer at the render rate. | From reading only | Test in M7 before exposing cancel |
| U5 | `modSave()` ignores write errors and reports success, for instance on a full disk. | From reading only | Save to a temporary file, check its size, then rename |
| U6 | Pattern undo is one unlabelled buffer. Undo after switching pattern overwrites the other pattern. | From reading only | Own undo journal (D7) |
| U7 | `modLoad()` leaks the file handle on some error paths. | From reading only | Pre-validation avoids those paths |
| U8 | The audio callback itself can set and clear `audio.locked` (via `doStopIt()`), so main-thread code that tests the flag may skip a needed lock. | From reading only | Always lock unconditionally |

## Build notes

- Upstream's `make-linux.sh` needs system-wide SDL2 headers. We use CMake through `scripts/build.sh`.
- With the unpacked `libsdl2-dev`, `libSDL2.so` dangles because the runtime library is in the system. CMake then silently chooses `libSDL2.a` and linking fails on `-lXss -ldrm -lgbm ...`. `bootstrap-deps.sh` creates the missing links.
- GCC 15 gives 73 `-Wunused-result` warnings in upstream code. They are expected.
