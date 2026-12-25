# MCP tools

What an agent can do. The full parameter descriptions are in the tool schemas themselves (`python/src/pt2_mcp/server.py`), which the client shows to the agent. `tests/test_docs.py` checks that this list is complete.

## Numbering

Song positions, patterns (0-99) and rows (0-63) count from 0. Samples (1-31) and channels (1-4) count from 1. All numbers are decimal, although the tracker's screen shows sample numbers in hex. Only effects are written in hex, as in every tracker.

## Tools

| Tool | Purpose |
|---|---|
| **Looking** | |
| `get_tracker_status` | Version, playback, permitted directories, what is in the way of changes |
| `get_song_structure` | Title, order list, patterns with content, unsaved changes |
| `get_pattern` | Up to 4 patterns as text, optionally only some rows |
| `list_samples` | Name, length, volume, finetune and loop of all samples |
| `get_sample_info` | The same for one sample |
| `get_effect_reference` | What the effects do |
| `validate_module` | Problems in the song in the tracker, or in a file |
| **Composing** (undoable) | |
| `set_pattern` | Replace a whole pattern from text |
| `set_notes` | Change many cells, also across patterns; all or none |
| `set_note` | Change one cell |
| `clear_pattern` | Empty a pattern |
| `copy_pattern` | Copy one pattern over another |
| `set_order_list` | Arrangement and song length |
| `set_song_title` | At most 20 characters |
| **Songs and files** | |
| `new_song` | Refused if there is unsaved work, unless told to discard it. Undoable |
| `load_module` | As `new_song` |
| `save_module` | Never overwrites unless told to |
| **Samples** (undoable) | |
| `import_sample` | WAV, AIFF, IFF or raw 8-bit |
| `synthesize_sample` | Simple waveforms and drums without any file |
| `export_sample` | WAV |
| `set_sample_name` | At most 22 characters |
| `set_sample_volume` | 0-64 |
| `set_sample_finetune` | -8 to 7, in 1/8 semitones |
| `set_sample_loop` | Set or remove the loop |
| **Playback** (never changes the song) | |
| `play_song` | From any position |
| `play_pattern` | Repeats one pattern |
| `stop` | Stop playback |
| `get_playback_state` | Position, row, tempo, mutes |
| `set_playback_position` | Also to show a pattern to the user |
| `mute_channel` | Mute or unmute |
| `solo_channel` | Hear one channel, or all again |
| `set_playback_tempo` | For listening only. To change the song, write an `Fxx` effect |
| **Safety** | |
| `undo` | Newest change made through MCP |
| `create_checkpoint` | Remember the song; lasts until the tracker closes |
| `list_checkpoints` | Also lists what `undo` can take back |
| `restore_checkpoint` | Itself undoable |
| `delete_checkpoint` | At most 20 are kept |
| **Rendering and analysis** | |
| `render_wav` | Whole song to a file, faster than real time |
| `get_render_status` | For renders that take longer than the first call waits |
| `cancel_render` | Leaves no file |
| `analyze_pattern` | Notes, rhythm, samples, effects, repetition |
| `analyze_song` | Duration, estimated key, repetition, unused material |
| `get_channel_activity` | How much each channel is used, and by what |
| `analyze_sample` | Duration, levels, estimated pitch |
| `analyze_rendered_audio` | Peak, RMS, clipping, silence, loudness over time |

## Pattern text

```
00 | C-2 01 000 | --- 00 000 | E-3 03 C20 | G-3 03 C20
04 | C-2 01 000 | --- 00 A04 | --- 00 000 | --- 00 000
```

- Row number, then for each channel: note, sample (decimal, `00` is none), effect (one hex digit for the command and two for the parameter).
- Notes are `C-1` to `B-3`; `C2` and `Bb1` are also accepted. A period outside the table, which loaded files can contain, is shown as `?` and its number.
- Empty rows are left out of reads. In `set_pattern`, rows that are left out become empty: it replaces the pattern.
- In `set_note` and `set_notes`, a field that is **left out** keeps its value, and `"---"`, `0` or `"000"` **clears** it.

## Behaviour

- **Human and agent together.** The server remembers what the agent has read. If a human has changed that since, or if there is content the agent has never read, the change is refused and the agent is told to look again. This covers patterns, samples and the order list separately, so a human can work in one pattern while the agent works in another.
- **While the song plays,** notes, patterns, order list, title and sample settings can be changed, and `undo` and checkpoints work. The sound goes on; a changed row is heard when it is played next. `play_pattern` repeats one pattern, which suits trying things out. The loop goes on after `undo` and `restore_checkpoint`; their answers then contain `still_looping`, so that the agent tells the user. New songs, loading, saving, importing, exporting, making samples and rendering need playback to be stopped.
- Changes are refused while a human records, or a dialog or text field is open. The message says which.
- Only what a tool showed counts as read: reading some rows of a pattern, validating or analysing does not. Discarding unsaved work, `undo` of anything but one's own last edit, and `restore_checkpoint` need that `get_song_structure` was read since the last change.
- Arguments that a tool does not have are refused, not ignored.
- A human's undo key (Ctrl+U) also takes back an agent's change, if that pattern was on screen when it was made (UPSTREAM, U6).
- A call that the client cancels may still be carried out. Send changes that depend on each other one at a time.
- If there is no tracker, the error says how to start one. After a tracker restart the next call works again. With several trackers running, set `PT2_MCP_SOCKET` to choose.
- Song and sample names are data from strangers; the instructions tell the agent so.
- Key and pitch are statistical estimates. The key comes with a confidence and alternatives.

## Protocol compatibility (checked 2026-12-25)

| Component | Finding |
|---|---|
| MCP specification | Current revision 2026-07-28: no `initialize` handshake, `server/discover` instead; Roots, Sampling and Logging deprecated. We use none of the deprecated parts. |
| Python SDK | `mcp` 2.4.1. `MCPServer` replaces `FastMCP`. Over stdio it answered 2025-06-18, 2025-11-25 and 2026-07-28 correctly (`tests/test_mcp_stdio.py`). |
| Claude Code 2.1.358 | Observed: tries `server/discover` with 2026-07-28, falls back to `initialize` with 2025-11-25. With this server it composed, played and saved a tune using 22 tool calls. |
| Codex CLI 0.180.0 | Through its `app-server`, without login: lists the 45 tools, and `get_song_structure` returns the song, with the configuration in the user guide. It starts servers **without `XDG_RUNTIME_DIR`**, so we also look in `/run/user/<uid>`. A session with the model is not tested. |
