# Roadmap

In order. A milestone is done when every criterion is covered by a passing test and `docs/STATUS.md` is updated.

## [x] M0 Groundwork

- [x] Upstream cloned with history; fork point tagged
- [x] Unmodified tracker builds, launches, draws, plays and exits (tested)
- [x] Source audit, architecture, API and tool specifications
- [x] MCP SDK checked in both protocol eras
- [x] Build and test scripts, CI definition

## [x] M1 Local tracker API: socket, framing, reading

- [x] cJSON vendored at a recorded version, license added
- [x] `PT2_MCP_API` option; hooks in `pt2_main.c` and `pt2_askbox.c` are 33 lines
- [x] Without `PT2_MCP=1` no socket is created; built without the option, all baseline tests pass
- [x] Directory 0700 and socket 0600; socket removed on normal exit; stale one replaced, live one not
- [x] Wrong version, unknown method, bad JSON, oversized line, deep nesting, half a line and a fifth connection behave as specified
- [x] 10 000 random or mutated lines under ASan/UBSan: no report, each answered
- [x] Requests are answered while a dialog is open
- [x] A generated module with known content reads back exactly, including non-standard periods and 100 patterns
- [x] Position and pattern agree during playback; reading changes nothing

## [x] M2 MCP server

- [x] Finds one tracker; clear errors for none, several, and a lost connection; works again after a tracker restart
- [x] Typed schemas, validated arguments, structured results, logging to stderr only
- [x] Discovery and reading tested with an MCP client over stdio, and with Claude Code
- [x] Setup instructions for Claude Code and Codex
- [x] Notation round trip for all 36 notes and all field values

## [x] M3 Pattern and song editing

- [x] `new_song`, `set_note`, `set_notes`, `set_pattern`, `clear_pattern`, `copy_pattern`, `get_song_structure`, `set_order_list`, `set_song_title`, `load_module`, `save_module`, `validate_module`
- [x] Any invalid operation in a batch leaves the song unchanged
- [x] `BUSY` while playing, recording, in a dialog or a text field
- [x] Editing the visible pattern redraws it, marks the song unsaved, and the human's undo key reverses it
- [x] Saved files pass an independent parser; unsaved work and existing files are protected
- [x] Truncated and mutated modules under ASan: refused, or loaded without reports
- [x] Create, fill, arrange, save and reload a song through MCP without loss

## [x] M4 Samples

- [x] Import WAV, AIFF, IFF and raw without any dialog; mutated files under ASan give no reports; a failed import changes nothing
- [x] Export, raw data round trip, name, volume, finetune, loop with limits checked
- [x] Several imported samples used in a saved module that plays

## [x] M5 Playback control

- [x] Play song or pattern, stop, position, mute, solo, tempo; `BUSY` while a human records
- [x] The played notes are heard (captured audio); temporary settings never mark the song modified

## [x] M6 Safety and collaboration

- [x] A human edit between an agent's read and write gives `CONFLICT`, tested with real key presses
- [x] Undo and checkpoints restore exactly
- [x] Path tests: `..`, symlinks out, relative paths, missing roots, no overwriting without a flag
- [x] The complete MVP scenario passes through MCP against the real tracker

## [x] M7 Rendering and analysis

- [x] Same song renders to identical files (apart from a fraction of a sample at the first note a channel ever plays); progress, cancel and time limit work; playback has the right pitch after a cancelled render (U4)
- [x] Modules triggering U3 are refused
- [x] Channel activity, pattern, song, sample and audio analysis, effect reference, as tested Python

## [x] M8 Documentation and distribution

- [x] Installation, start script, client setup, user guide, tool reference, troubleshooting, example prompts, example module
- [x] Tested from a fresh clone

## [x] M9 Review by AI agents

- [x] Findings in `docs/REVIEW.md`; all critical, high and medium ones fixed or, for M2, documented, each with a test that failed before
- [x] Broken versions of the code (mutations) are noticed by the tests

## Next: open findings from the review

The low findings marked open in `docs/REVIEW.md`, in this order: L2, L3.

## [x] M10 Editing while the song plays

- [x] Notes, order list, title, sample settings, undo and checkpoints while playing; still refused while a human records
- [x] A steady tone has no gap or click while large edits arrive; removing the audio lock makes that test fail
- [x] Edits, undo and changed loops are heard in the output
- [x] The owner used it on a song of their own (2026-12-25), undid the change, and the song played correctly
- [x] After an undo, the agent is told that a loop is still running (this confused the owner)

## Later

Redo, pattern-to-sample, chord maker, change notifications, FLAC import, packaging, macOS and Windows.

**Needs the owner:** response time with a covered window on the real desktop (D4), a test with Codex (`codex login`), and a listening review.
