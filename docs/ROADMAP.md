# Roadmap

In order. A milestone is done when every criterion is covered by a passing test and `docs/STATUS.md` is updated.

## [x] M0 Groundwork

- [x] Upstream cloned with history; fork point tagged
- [x] Unmodified tracker builds, launches, draws, plays and exits (tested)
- [x] Source audit, architecture, API and tool specifications
- [x] MCP SDK checked in both protocol eras
- [x] Build and test scripts, CI definition

## [ ] M1 Connection: socket, framing, `hello`

- [ ] cJSON vendored at a recorded version, license added
- [ ] `PT2_MCP_API` option; hooks in `pt2_main.c` and `pt2_askbox.c` total at most 25 lines
- [ ] Without `PT2_MCP=1` no socket is created; built without the option, all baseline tests pass
- [ ] Directory 0700 and socket 0600; socket removed on normal exit; stale one replaced, live one not
- [ ] `hello` works; wrong version, unknown method, bad JSON, oversized line, deep nesting, half a line and a fifth connection each behave as specified
- [ ] 10 000 random or mutated lines under ASan/UBSan: no report, `hello` still works
- [ ] `hello` is answered while a dialog is open
- [ ] Round-trip time measured on dummy, Xvfb and, with the owner's help, a covered window on the real desktop; recorded in ARCHITECTURE and D4

## [ ] M2 Reading: `session.state`, `song.get`, `pattern.get`

- [ ] A generated module with known content reads back exactly, including non-standard periods and `M!K!` files with 100 patterns
- [ ] Etags change if and only if content changes
- [ ] Position and row are consistent with each other during playback (1000 reads)
- [ ] Reading leaves the modified flag unchanged

## [ ] M3 First usable version: Python client, reading and playback tools

- [ ] `client.py` finds one tracker; gives clear errors for none, several, and a lost connection
- [ ] Notation round trip for all 36 notes and all field values
- [ ] `transport.*` works, including `BUSY` while recording
- [ ] An MCP client can describe a loaded song and play it, tested end to end over stdio
- [ ] Checked by hand in Claude Code, and in Codex once it is logged in
- [ ] **Owner review:** is this pleasant to use?

## [ ] M4 Editing: `song.apply`, undo, `edit_song`

- [ ] Any invalid operation in a batch leaves the song byte-identical
- [ ] Edits during playback under ASan for 30 s without reports; the changed notes are heard (disk audio)
- [ ] Undo and redo restore exactly; undo after a human change to the same cells gives `CONFLICT`
- [ ] Editing the visible pattern redraws it, marks the song unsaved, and the human's undo key reverses it
- [ ] `BUSY` with an open text field; agents are warned about patterns that would not be saved

## [ ] M5 Module files

- [ ] Saved files pass the independent parser; interrupted or failed saves leave the old file intact
- [ ] No overwrite or discard without the flag; the backup reloads to identical content
- [ ] Path tests: `..`, symlinks out, relative paths, missing roots
- [ ] Truncated and mutated modules under ASan: refused, no reports

## [ ] M6 Samples

- [ ] Raw data round trip, limits, loops, undo
- [ ] File loading never opens the downsample dialog; mutated sample files under ASan give no reports
- [ ] Replacing a sample while it plays is safe
- [ ] `write_sample` makes basic waveforms at a requested pitch, checked by zero crossings

## [ ] M7 WAV rendering

- [ ] Same song gives identical files twice
- [ ] Progress, cancel and time limit work; playback has correct pitch after a cancelled render (U4)
- [ ] Modules triggering U3 are refused; mutes are reported in the result

## [ ] M8 Composition and analysis tools

- [ ] `transform_pattern`, `analyze_song`, `analyze_audio` as pure, tested Python
- [ ] An agent composes a short complete tune from an empty song. **Owner evaluates the result.**

## Later

Pattern-to-sample, chord maker, selecting what the human sees, change notifications, packaging, macOS and Windows.
