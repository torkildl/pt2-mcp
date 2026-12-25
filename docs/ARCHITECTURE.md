# Architecture

## Overview

```
MCP client (Claude Code / Codex)
      | MCP over stdio
Python server, python/src/pt2_mcp      formats, translates, explains; holds no song state
      | newline-delimited JSON over a private Unix socket (docs/API.md)
C API, src/api/                        validates, applies, keeps undo; authoritative
      | plain function calls on the main thread
pt2-clone: data structures, replayer, loaders, MOD2WAV
```

The proposed architecture fits the code. One simplification is adopted: **there is no IPC thread**. The tracker already has a main loop running at about 60 Hz, and polling a non-blocking socket there once per frame makes every operation run on the right thread by construction. The cost is up to one frame (about 17 ms) per round trip, which is why the API favours batches.

## Source audit

Line numbers refer to the fork point. † marks assumptions to re-check when merging upstream.

### Data

`song` (`pt2_structs.h`, `module_t`) is one heap object holding header, 31 sample descriptors, 4 channel states and 100 pattern pointers of 256 `note_t`. All patterns are always allocated, so any pattern can be written without allocation. Sample data is one buffer with fixed slots. `editor`, `ui`, `cursor`, `audio` and `config` are global structs. GUI number displays hold raw pointers into `song`, which `setupLoadedMod()` re-targets after a load.

### Threads

| Thread | Touches |
|---|---|
| Main | Everything: input, editing, loading, drawing |
| SDL audio callback (`pt2_audio.c:340`) | Reads patterns and samples; writes channel state, `song->row/currRow/currPos/currPattern`, `editor.songPlaying/currMode/playMode`, `ui.update*`, and sample data for `EFx`/`E8x` |
| Scope thread (`pt2_scopes.c`) | Reads sample data for the oscilloscopes |
| MOD2WAV thread (`pt2_mod2wav.c`) | Runs the replayer instead of the callback while `editor.mod2WavOngoing` |
| Disk Op. file lister | Its own list; `diskop.isFilling` |

The main thread is the only writer of patterns, order list and sample settings.

### Main loop †

`pt2_main.c:355`: input, key repeat, `renderFrame()`, `flipFrame()`. Frame pacing is VSync or a sleep to 60 Hz. The poll call goes right before `renderFrame()`, so edits appear in the same frame. A round trip takes one frame (measured under Xvfb: median 16.7 ms, maximum 16.9 ms). How far the rate drops when the window is hidden or covered under Wayland/XWayland is not measured; it needs the real desktop.

### Blocking operations †

- **Dialogs.** `askBox()` (`pt2_askbox.c:157`) runs its own event and drawing loop inside the caller, so the main loop stops until the user answers. There are about 30 call sites, including the overwrite and unsaved-song questions and the "downsample?" question in all WAV, AIFF, IFF and FLAC loaders.
- **PAT2SMP** renders on the main thread; MOD2WAV setup and file loading also run there but are short.
- **Quit** during MOD2WAV waits for the render thread.
- On a crash, `showErrorMsgBox()` opens a blocking message box.

Two hooks solve this. A poll call inside the `askBox()` loop keeps the API responsive, answering reads and refusing changes with `BUSY`, because the interrupted caller may hold pointers into the song. A guard at the top of `askBox()` returns a predetermined answer if it is reached from within an API call, so an API call can never block on a dialog.

### Audio lock

`lockAudio()` takes SDL's recursive device lock, which waits for a running callback to finish. The replayer's tick runs inside the callback, so a batch under the lock is atomic with respect to playback. It also resets the scope queue, which is harmless but visible as a brief flicker if done constantly; therefore reads of the playback position do not lock but read twice until stable.

Upstream guards with `if (!audio.locked) lockAudio()`. The callback itself can change that flag (UPSTREAM, U8), so we always lock.

Our longest hold is under 3 ms, for a request of the largest size; the sound buffer lasts 21 ms by default. Notes that sound keep pointers and lengths of their loop, so `apiFollowLoops()` updates them when a loop changes.

Upstream's own pattern edits do not lock. Ours do, since batches are large. Replacing sample data also calls `turnOffVoices()` first, as upstream's loaders do.

### Playback

Starting a song means setting `editor.playMode`, `modPlay()`, `editor.currMode`, `pointerSetMode()` and `statusAllRight()`, in that order (`pt2_mouse.c`, `PTB_PLAY`). Stopping is the same with `modStop()`. The API repeats these sequences. `F00` and compo mode can stop playback from the audio thread.

### Editing, GUI and the modified flag

Pattern edits write `note_t` directly, then call `updateWindowTitle(MOD_IS_MODIFIED)` (which is what sets `song->modified`) and set `ui.updatePatternData`. Order edits also set `ui.updateSongLength`, `updateSongPattern`, `updateSongSize` and `updatePosEd`. Sample edits call `updateCurrSample()`. There is no central change notification: about 100 places set the modified flag.

Text and number fields (`ui.editTextFlag`) keep pointers into the song, so the API must not replace the song or change names, order or sample settings while one is open.

### Undo

Pattern undo is one pattern-sized buffer without a pattern number (U6). Sample "redo" (`fillSampleRedoBuffer()`) restores a sample as it was when loaded. Nothing covers order list or names. Not sufficient for agents, hence our own copies.

### Files

`modLoad()` returns a new module without touching the current one, and reports errors only as GUI text. Replacing means `modStop()`, `modFree()`, assign, `setupLoadedMod()`, `song->loaded = true`, `displayMainScreen()`. `modSave()` takes a path, writes in place, and marks the song unmodified. `loadSample()` loads into `editor.currSample`. Disk Op. uses the process working directory, so API paths must be absolute and the API must never call `chdir()`.

`mod2WavRender(path)` starts a detached thread; progress is `song->rowsCounter / rowsInTotal`, and completion is handled by the main loop in `updateMod2WavDialog()`. Whether every module makes it terminate is not proven, so the API imposes a time limit.

### Startup and shutdown

Only `argv[1]` is read, as a module path, so the API is configured through environment variables rather than options. API start goes just before the main loop and shutdown just before `cleanUp()`. The working directory changes to `~/Desktop` or the configured folder during startup.

## C side (`src/api/`)

| File | Responsibility |
|---|---|
| `api.c` | Start, poll, stop; state checks (`BUSY`); dispatch table |
| `api_socket.c` | Socket, connections, framing, limits. The only POSIX-specific file, so a Windows named-pipe version can replace it. |
| `api_song.c` | Read song and patterns; validate and apply edits |
| `api_history.c` | Undo and checkpoints (whole-song copies) |
| `api_play.c`, `api_file.c`, `api_render.c` | Transport; module and sample files; WAV |
| `third_party/cJSON.[ch]` | JSON |

The poll serves waiting requests in turn for at most about 4 ms per frame and reads and writes only what the socket accepts, so it cannot stall drawing.

**Edits** arrive as one list. Everything is parsed and validated first; then the whole song is copied for undo, the audio locked, the changes applied, the lock released and the GUI flags set. If the visible pattern is touched, upstream's `saveUndo()` is called too, so the human's own undo key reverses the agent's change.

**Concurrent human edits** are detected with content hashes. Reads return an `etag` per pattern, per sample and for the structure (title, length, order); a write states the etags it was based on and fails with `CONFLICT` if anything changed meanwhile. This needs no hooks in the 100 places upstream marks changes.

**Undo** puts the previous song back, and refuses with `CONFLICT` if anything has changed since the edit (D15).

## Python side (`python/src/pt2_mcp/`)

`client.py` (socket and discovery), `notation.py` (periods ↔ note names, text patterns), `analysis.py` (pure functions on song data), `server.py` (MCP tools). `mcp` SDK 2.x serves both MCP eras over stdio.

## Portability

Sockets and peer checks are isolated in `api_socket.c`. macOS needs `getpeereid()` in place of `SO_PEERCRED`. Windows has Unix sockets but lacks peer credentials, so a named pipe is the likely choice there.
