# MCP tools

**Planned.** Only the `server_info` placeholder exists. Tools are few and batch-oriented, because each costs context and each call costs a round trip.

| Tool | Milestone | Purpose | Changes |
|---|---|---|---|
| `tracker_status` | M3 | Connected? Playing where? Unsaved? Busy? | – |
| `get_song` | M3 | Name, order, samples, used patterns | – |
| `read_patterns` | M3 | Up to 16 patterns as text, optional row and channel range | – |
| `play`, `stop`, `set_mutes` | M3 | Playback | playback |
| `edit_song` | M4 | One atomic batch: pattern text, order, names, sample settings; `dry_run` | song, undoable |
| `transform_pattern` | M8 | Transpose, copy, move, fill rows, replace sample; becomes one `edit_song` | song, undoable |
| `undo`, `redo` | M4 | Agent's own changes only | song |
| `save_module`, `load_module`, `new_song` | M5 | Files in permitted directories | files / whole song |
| `read_sample`, `load_sample`, `write_sample` | M6 | Sample summary, from file, or generated (basic waveforms, noise) | song, undoable |
| `render_wav`, `render_status`, `cancel_render` | M7 | Export | files, stops playback |
| `analyze_song`, `analyze_audio` | M8 | Notes, key estimate, density, unused material, risky effects; level and clipping of a render | – |

Annotations: reading tools are `readOnlyHint`; `load_module`, `new_song` and overwriting saves are `destructiveHint`.

## Pattern text

```
pattern 03 etag 9f2c51e07ab3d416
row | ch1        | ch2        | ch3        | ch4
00  | C-2 01 000 | --- 00 000 | E-3 03 C20 | G-3 03 C20
04  | C-2 01 000 | --- 00 A04 | --- 00 000 | --- 00 000
```

- A cell is note, sample (decimal, 01-31), then effect (hex command and two hex digits). The GUI shows sample numbers in hex; the tool descriptions must say so.
- Notes are `C-1` to `B-3`; flats are accepted on input. A period outside the table appears as `?` and its number, and can be read but not written.
- Empty rows are left out of reads, and rows left out of writes are unchanged. In writes, `.` in place of a field keeps it: `... .. C10` changes only the effect, `--- 00 000` clears the cell.

## Behaviour

- `edit_song` passes on the etags the agent saw. On `CONFLICT` the message says that a human changed those patterns and to read them again.
- Errors are raised as `ToolError` with the cause and what to do, e.g. "Row 12, channel 2: H-2 is not a note".
- Data from modules (song and sample names, often used for messages) is untrusted text and is returned as data only.
- No automatic start of the tracker; if none is found, the error explains how to start one with `PT2_MCP=1`.

## Client setup (from M3)

```
claude mcp add pt2 -- uv run --project /path/to/pt2-mcp/python pt2-mcp
codex mcp add pt2 -- uv run --project /path/to/pt2-mcp/python pt2-mcp
```

## Protocol compatibility (checked 2026-12-25)

| Component | Finding |
|---|---|
| MCP specification | Current revision 2026-07-28: no `initialize` handshake, `server/discover` instead; Roots, Sampling and Logging deprecated. We use none of the deprecated parts. |
| Python SDK | `mcp` 2.4.1. `MCPServer` replaces `FastMCP`. Over stdio it answered 2025-06-18, 2025-11-25 and 2026-07-28 correctly (`tests/test_mcp_stdio.py`). |
| Claude Code 2.1.358 | Observed: tries `server/discover` with 2026-07-28, falls back to `initialize` with 2025-11-25. A tool call to an SDK 2.4.1 server succeeded. |
| Codex CLI 0.180.0 | Not logged in on this machine, so **not tested**. Its program file contains the version strings 2025-06-18, 2025-11-25 and 2026-07-28, all of which our server speaks. |
