# Review by AI agents

2026-12-25, of commit `cea5fb1` (version 0.1.0). Fixes are in the commits after it.

**How independent?** The review was led by the same AI agent that wrote most of the code. To make up for that, two other agent instances reviewed the C code and the MCP server, music semantics, tests and user experience without being told any conclusions, each in its own copy. Findings were only accepted after a reproduction, or are marked *by reading*. A review by a person has not taken place.

## Verdict: WORKING MVP

What was observed:

- **It builds and passes from a clean checkout** (34 s including the build), before and after the fixes. The suite is now 232 tests plus 2 expected failures that record upstream defects.
- **The complete scenario works from a clean checkout with the official MCP SDK client**, which shares no code with our tests: inspect, new song, three imported samples, three patterns, arrangement, play, stop, save, reload with equal content, keys pressed in the real window, and a refused edit after that intervention.
- **The saved file is a valid module for others too:** libopenmpt (through ffmpeg) reads it and gives 30.72 s, the same as our own render.
- **Codex finds and calls the tools** with the configuration from the user guide, after fix H2.
- **The owner has heard it play** on the real desktop (before this review).
- No memory error was found that an ordinary file or request can trigger: about 1050 hostile modules played or rendered, and 10 000 mutated requests, under ASan and UBSan.

Not READY FOR PUBLIC RELEASE, because:

- Three high-severity defects were found in a version that its documentation called complete. All are fixed, but the fixes are new and have had no use by people.
- The tests were much weaker than claimed: they missed 23 of 29 deliberate defects (see below).
- Not one person other than the owner has installed it, CI has never run, and it is tried on one computer only.
- The points under "Not verified" are open.

## Critical

None found.

## High (all fixed)

### H1. Protection of the user's changes was switched off by harmless calls

- **Where:** `python/src/pt2_mcp/client.py` `remember()`; `server.py` `get_pattern`, `validate_module`, `effect_warnings`, `set_sample`, `get_sample_info`, `known_song`.
- **Issue:** every answer from the tracker counted as read by the agent, including data it was never shown.
- **Why it matters:** the main promise is that the agent does not overwrite what the user just did. Found separately by two reviewers.
- **Reproduction:** the user changes the order list; the agent calls `set_note` with any effect; its `set_order_list`, refused before, is now accepted. The same with patterns after `validate_module` or after reading *some* rows, and with samples after `get_sample_info` of another. In a new session `undo` and `restore_checkpoint` had no check.
- **Fix:** only a tool that shows something marks it as read. `undo` of another's work, and `restore_checkpoint`, need that the song was looked at.
- **Tests:** `test_only_what_was_shown_counts_as_read`, `test_edits_do_not_count_as_reading_the_rest`, `test_song_must_be_looked_at_before_it_is_taken_back`.

### H2. The documented Codex setup never worked

- **Where:** `client.py` `socket_directories()`; `docs/USER_GUIDE.md`.
- **Issue:** Codex starts servers without `XDG_RUNTIME_DIR`, so ours looked for the tracker in the wrong folder.
- **Why it matters:** a main client failed every time, with advice (start the tracker) that did not help. The documentation did say it was untested.
- **Reproduction:** Codex 0.180.0 `app-server` with the documented configuration: 45 tools listed, every call "No running tracker found".
- **Fix:** without the variable, `/run/user/<uid>` and `/tmp` are searched.
- **Tests:** `test_where_trackers_are_looked_for`; the reproduction with the real Codex now returns the song. That run is not automated, because it needs Codex.

### H3. Closing the window during a render hid the question, or hung

- **Where:** `src/api/api_render.c` `apiRenderPoll()`; `handleSigTerm()` in `src/pt2_main.c`; hook in `src/pt2_askbox.c`.
- **Issue:** (a) our own repair of an upstream defect removed the "REALLY QUIT ?" dialog while it was still waiting for a key. (b) Upstream waits forever if the render had finished a moment before (UPSTREAM, U11).
- **Why it matters:** (a) an ordinary-looking screen on which the key Y, also a note key, throws away unsaved work; the agent could edit behind it. (b) The program must be killed.
- **Reproduction:** unsaved song, `start_render`, SIGINT (what the close button does). For (b) a one-row song: 4 of 4.
- **Fix:** the render is completed before the question opens, and never handled while a dialog waits.
- **Tests:** `test_quit_question_during_a_render` (compares screenshots), `test_quit_just_after_a_short_render`.

## Medium

| # | Where | Issue and why it matters | Reproduction | Solution | Test |
|---|---|---|---|---|---|
| M1 | `server.py` `tool()` | Unknown arguments were dropped. `clear_pattern(channel=2)` emptied the whole pattern; `set_sample_loop(loop_start, loop_length)` turned the loop off | Those calls | Refused in all tools; the loop arguments have the names that `list_samples` shows | `test_unknown_arguments_are_refused` |
| M2 | `api_edit.c`, upstream `undoLastChange()` | The guide sent users to Ctrl+U, which puts *another* pattern's content on screen if the agent changed a pattern that was not shown (U6) | Real keys: pattern 5 replaced by pattern 0. Pressing again restores | **Documented, not fixed:** upstream has one unlabelled buffer. The guide now says when Ctrl+U is right | `test_humans_undo_key_takes_back_the_agents_change` (the case that works) |
| M3 | `api_file.c` `apiLoadModule()` | Samples above 64 KiB were cut without a word; saving over the file made it final | A 122 108-byte file became 67 642 bytes | Refused unless `truncate`; reported by `validate_module` | `test_long_samples_are_not_cut_silently` |
| M4 | `api_file.c`, `api_sample.c` | The file was checked, then read again by upstream's unsafe loader | File swapped in a loop: heap over-read under ASan within seconds | The checked bytes are handed over in a private memory file (Linux) | `test_file_that_changes_while_it_is_loaded` |
| M5 | `analysis.py` `activity()` | `analyze_song` crashed on valid songs, with no reason given | A volume effect with the number of an empty sample | Rewritten; internal errors now say what happened | `test_reports_survive_any_module` |
| M6 | `analysis.py` `walk()` | Wrong with `EEx` beside `Bxx`, `Dxx` or `E6x`; and nothing warned that the row jumped to is skipped, or that the loop never ends. The old test avoided these cases on purpose, and did not say so in the results | `D00`+`EE1`: 9.12 s against 9.00 s rendered | Keeps the replayer's own state; warnings | `test_any_combination_of_flow_effects`: 60 random songs, equal to the renderer within 4 ms |
| M7 | `analysis.py` `activity()` | Cut, delay, offset, slides at other speeds and finetune were ignored: 100 % reported for silence | Compared with the rendered sound | Followed; `validate_module` lists notes that are never heard | `test_activity_agrees_with_what_is_heard` |
| M8 | `server.py` `new_song`, `load_module` | `discard_unsaved` also discarded work done after the user had agreed | Edit between the refusal and the second call | Tied to the song the agent last saw | `test_discarding_only_what_was_seen` |
| M9 | `modPlay()` upstream | Speed and tempo stay from the last playback, so a song that does not set them first sounds different the second time. Nothing said so | `F01` on row 2, play twice | Documented; `validate_module` warns | `test_doubtful_effects_are_reported` |
| M10 | `server.py` `get_pattern` | 16 patterns gave 117 kB. A client that cuts the answer leaves the agent believing it saw everything. *Size measured; cutting by clients is assumed* | 16 full patterns | At most 4 at a time | `test_reading_some_rows` |
| M11 | `tests/` | The tests missed 23 of 29 deliberate defects; nine tools were never successfully called through MCP | See below | New tests | See below |

## Low

| # | Issue | State |
|---|---|---|
| L1 | A render with fade-out crashes if its temporary file is deleted meanwhile (`pt2_mod2wav.c`, U12). Reproduced | Fixed later (2026-12-25) with a check inside the upstream file, `test_file_deleted_during_a_render` |
| L2 | A song with `EFx` changes its samples while it plays. That counts as a change by someone else and blocks `undo` | **Open**, documented. Restoring the samples after playing would change how the tracker behaves: the owner's decision |
| L3 | Four clients that stay connected without doing anything lock out a fifth (`api_socket.c`) | **Open.** Our server connects for each call, so it is not affected |
| L4 | `overwrite` replaced write-protected files and reset permissions | Fixed, `test_overwriting_respects_permissions`. Hard links are still separated |
| L5 | The first edit after a tracker restart was refused as changed by someone else (`client.py` `expect()`) | Fixed, `test_nothing_is_remembered_across_a_restart`. With a fixed `PT2_MCP_SOCKET` it still happens; harmless |
| L6 | API undo erased bytes behind the end of shortened samples, and RESTORE SAMPLE brought back what had been undone (`api_history.c`) | Fixed, `test_undo_leaves_other_samples_alone`, `test_undo_and_the_humans_restore_sample` |
| L7 | After saving with `allow_pattern_loss` the song counted as saved | Fixed, `test_song_with_lost_patterns_is_still_unsaved` |
| L8 | One request with 40 000 etags held up the tracker for 2.5 s | Fixed, `test_odd_requests` |
| L9 | Text with a backslash before `u0000` was refused as bad JSON | Fixed, `test_odd_requests` |
| L10 | `original_pitch_note` was wrong above about 32 kHz; silence at the ends of a WAV depended on the order of the channels; `B80` and above gave a wrong warning | Fixed, `test_every_remaining_tool`, `test_wav_report`, `test_effects` |
| L11 | Error texts blamed "a human" for other causes; "several trackers" did not name the sockets; a wrong `PT2_MCP_SOCKET` said to start the tracker | Fixed |
| L12 | A path in a missing folder outside the permitted ones gives another error than one in an existing folder, so a client can learn which folders exist | **Open**, harmless for the same user |
| L13 | Loaded modules may show loop values on an empty sample | **Open**, harmless |
| L14 | A cancelled tool call may still be carried out; cancelling `render_wav` does not stop the render (`cancel_render` does). Parallel calls may be done in another order | **Open**, documented; the instructions tell agents to send dependent changes one at a time |
| L15 | Installation: the first start of the server downloaded packages, the README left out what is needed and registered the server for one folder only, and a song name was not looked up in the music folder | Fixed in `README.md`, `docs/USER_GUIDE.md`, `scripts/run-tracker.sh` |

## Suggestions

- **S1.** Give the Codex check and a session with a real model a script of their own, run by hand before a release.
- **S2.** Report U6, U11 and U12 to the upstream author. The owner's decision.
- **S3.** `forbid_unknown_arguments()` uses an internal part of the MCP SDK. Its version is locked and a test watches it; look for a public way at each update.
- **S4.** Without `memfd` (macOS) M4 is not fixed. To be solved with a port.
- **S5.** Run ThreadSanitizer once. That there are no data races is so far concluded from reading.

## How good are the tests?

The code was broken on purpose in 29 places, chosen where the tests looked weak, so this is not a fair sample. Each time the tests were run.

| | Before | After |
|---|---|---|
| Defects noticed | 6 of 29 | **27 of 29** |
| Tracker side (12) | 4 | 10 |
| MCP server and analysis (17) | 2 | 17 |

Not noticed at the time of the review, but both are since M10 (`test_edits_do_not_break_the_sound`, `test_changed_loop_is_heard_at_once`):

- Changing patterns without the audio lock. It is a race that would show rarely; since edits are refused during playback, little can go wrong today. It must be solved before editing during playback is allowed (S5).
- Not silencing a note played by hand when the loop of its sample is changed.

A first run after the fixes was thrown away: its copies had tests that failed without any defect. The figures are from copies in which the unbroken code passed everything three times.

Tests that promised more than they checked: the comparison of durations left out the hard cases and allowed 0.06 s; the texts about effects were only checked to exist; several key-press tests failed on a busy computer, because they did not wait until the tracker was drawing. All corrected.

## Judged sound

- **Architecture:** no thread of its own, tracker as the only truth, thin Python side, 26 lines in two upstream C files (33 in three since L1) plus the build option; the tracker without them still behaves as upstream. A merge from upstream has not been tried.
- **C:** requests are checked completely before anything changes; the audio lock covers all changes; no call can open a dialog; paths, symlinks, special files, `..` and dangling links; parsing limits.
- **Protocol:** three protocol versions, clean stdout, end when the client goes away.
- **ProTracker semantics:** periods, numbering, order list of 128 slots, `M.K.`/`M!K!`, first bytes of unlooped samples, finetune, decimal `Dxx`, all effects compared with the replayer.

## Not verified, and how to do it by hand

| What | How |
|---|---|
| The sound after these changes | Restart tracker and agent. `scripts/run-tracker.sh ~/Music/tracker`, ask for a short tune, listen. Nobody has listened since the fixes; the tests only read what goes to the sound card |
| Speed with a hidden window | Minimise the tracker, ask "what is the title of the song in ProTracker?". It should take no longer than with the window visible. Then cover it completely with another window and repeat |
| The question when quitting | Change something, ask the agent to render the song with `loops` 50, and close the window at once. "ARE YOU SURE?" must be visible. Answer NO; the tracker must go on working |
| A session with Codex | `codex login`, set it up as in the user guide, ask it for a short tune |
| CI | Done since: passed at the first push, 2026-12-25 |
| Full disk, file systems without hard links | By reading only |
