# Internal API, version 1

Between the tracker (server, `src/api/`) and the MCP server (client, `python/`). Until the first release the format may change freely; after that, additions keep version 1 and incompatible changes raise it. The milestone that brings each method is in brackets; `get_capabilities` lists what a running tracker actually offers.

## Transport

- Unix stream socket, `$XDG_RUNTIME_DIR/pt2-mcp/<pid>.sock` (without that variable: `/tmp/pt2-mcp-<uid>/<pid>.sock`). Directory mode 0700, socket 0600. Connections from another user ID are closed.
- Enabled by `PT2_MCP=1` in the tracker's environment. `PT2_MCP_ROOTS` is a colon-separated list of absolute directories in which files may be read and written; without it, all file methods return `FORBIDDEN`. `PT2_MCP_SOCKET` overrides the socket path.
- One JSON object per line, UTF-8, ending in `\n`. Requests may be pipelined; answers come in order.
- Limits: request 1 MiB, response 4 MiB, nesting 16, 4 connections. A malformed line gets an error and the connection stays usable; an oversized one also closes it. A line not completed within 5 s, or an answer not read within 5 s, closes the connection.
- The client should time out after about 10 s. Because a timed-out edit may still have been applied, the client must then re-read, not resend.

```
-> {"v":1,"id":7,"method":"play","params":{"mode":"song","position":2}}
<- {"v":1,"id":7,"result":{"playing":true, ...}}
<- {"v":1,"id":7,"error":{"code":"BUSY","message":"...","data":{"reason":"dialog"}}}
```

`id` is a non-negative integer. Unknown parameters are rejected with `INVALID`, so typing mistakes are not ignored.

## Numbering

**Every number is the one the tracker shows on screen.** Song positions, patterns and rows count from 0 (positions 0-127, patterns 0-99, rows 0-63). Samples count from 1 (1-31, 0 in a cell means none) and channels from 1 (1-4).

## Errors

| Code | Meaning |
|---|---|
| `PARSE`, `VERSION`, `UNKNOWN_METHOD` | Not a JSON object; unsupported `v`; no such method |
| `INVALID` | Bad parameters. `data.path` points to the offending one, e.g. `ops[3].cells[12]` |
| `TOO_LARGE` | A limit is exceeded |
| `BUSY` | Not possible now. `data.reason`: `playing`, `recording`, `dialog`, `text_edit`, `rendering`, `sampling`, `disk_op`, `mouse_drag` |
| `CONFLICT` | Content is not what the client expected. `data.changed` lists what differs |
| `UNSAVED` | Would discard unsaved work |
| `PATTERN_LOSS` | Saving would leave out patterns. `data.patterns` lists them |
| `UNSUPPORTED` | The song cannot be rendered |
| `EXISTS`, `NOT_FOUND`, `FORBIDDEN`, `IO`, `FORMAT` | File exists; file or object missing; outside the allowed directories; read/write failure; not a usable file |
| `UNSAFE` | Refused because upstream would misbehave (UPSTREAM U3) |
| `INTERNAL` | Out of memory or a bug |

An error always means that the song was not changed.

## When requests are accepted

Reading is always answered, also while a dialog is open. Playback control needs that no dialog, text field, mouse drag, sampling or rendering is in the way. `apply_edits`, `undo`, `create_checkpoint` and `restore_checkpoint` also need that no human is recording, but the song may play: it goes on, a changed row is heard when it is played next, a changed order list from the next position on, and a changed loop at once. Everything else that changes the song, and everything with files, also needs playback to be stopped.

## Etags

16 hex digits, a hash of the content; opaque to clients. There is one per pattern, one per sample (settings and data), one for the structure (title, length, order list) and `song_etag` for everything. They come from the content itself, so they reveal every change, whoever made it.

Methods that change the song take `expect`: `{"patterns":{"3":etag}, "samples":{"1":etag}, "structure":etag, "song":etag}`, all optional. On any mismatch nothing happens and the answer is `CONFLICT`. `get_capabilities` gives `empty_etags` (`pattern`, `sample`, `structure`), with which a client can require that something is still empty.

## Reading [M1]

- `ping {}` → `{pong}`; `get_version {}` → `{api, tracker, pid}`; `get_capabilities {}` → `{methods, limits, roots, empty_etags}`.
- `get_song_info {}` → `{title, order, patterns:[{pattern, etag}], samples_used, patterns_saved, patterns_not_saved, file_bytes, modified, structure_etag, song_etag}`. `patterns` lists those with content. `patterns_not_saved` would be lost on saving, see TRACKER_SEMANTICS.
- `get_pattern {patterns:[1..16 numbers]}` → `{patterns:[{pattern, etag, cells}]}`. `cells` has 256 entries, row by row, each `[period, sample, command, param]`.
- `list_samples {}` → `{samples:[31 × {sample, name, length, volume, finetune, loop_start, loop_length, looped, etag}]}`. Finetune is -8..7; lengths and positions are bytes.
- `get_playback_state {}` → `{playing, mode, play_mode, position, pattern, row, speed, tempo, timing, seconds, current_sample, modified, muted:[4], busy}`. `mode` is idle/edit/play/record, `play_mode` song/pattern, `busy` null or a reason.

## Editing [M3]

- `apply_edits {ops:[1..256], label?, expect?, dry_run?}` → a change report. All or nothing. Operations take effect in order.

  | Op | Fields |
  |---|---|
  | `cells` | `pattern`, `cells`: list of `[row, channel, period, sample, command, param]`. `null` leaves a field unchanged. Periods must be 0 or one of the 36 standard ones. |
  | `clear_pattern` | `pattern` |
  | `copy_pattern` | `from`, `to` |
  | `order` | `order`: 1-128 pattern numbers. Sets the length; the remaining slots become 0. |
  | `title` | `title`, at most 20 characters |
  | `sample` | `sample`, and any of `name` (at most 22 characters), `volume`, `finetune`, `loop_start`, `loop_length` |

- `new_song {discard_unsaved?, keep_samples?, expect?}`. Without the flag, unsaved work gives `UNSAVED`. `expect` is only checked if there is unsaved work, so that nothing newer than the client has seen is discarded.

A **change report** is `{changed, patterns:[{pattern, etag}], samples:[as list_samples], structure_etag?, previous_song_etag, song_etag, patterns_not_saved}` (only `{changed:false}` if nothing differs), listing what this request touched. After `new_song`, `load_module`, `undo` and `restore_checkpoint` it is instead the full `get_song_info` answer.

## Files [M3, samples M4]

Paths are absolute, resolved with symlinks followed, and must lie within a permitted directory. Files are written to a temporary file beside the target, checked, then renamed. Module names must end in `.mod` or start with `mod.`; exports must end in `.wav`.

- `load_module {path, discard_unsaved?, truncate?, expect?}`. Samples too long for a slot (64 KiB unless `protracker.ini` says otherwise) give `TOO_LARGE` unless `truncate`. Unpacked modules with 31 samples and up to 4 channels only; the size is checked first.
- `check_module {path}` → `{valid, problems, title, length, patterns, samples_used, channels, file_bytes, expected_bytes, samples_too_long}`, without loading. Samples that would be cut off are a problem.
- `save_module {path, overwrite?, allow_pattern_loss?}` → `{path, bytes, patterns_not_saved}`.
- `import_sample {sample, path, format?, downsample?, truncate?, expect?}` → change report plus `{source_rate, sample_rate, truncated}`. WAV, AIFF (8/16/32 bit) and IFF; `format:"raw"` for headerless signed 8-bit. `downsample` halves the rate (default: when above 22050 Hz). A sample too long for a slot is refused unless `truncate`.
- `export_sample {sample, path, overwrite?}` → `{path, bytes}`. WAV, 8-bit, with loop and volume.
- `get_sample_data {sample, offset?, length?}` → `{data, offset, length, etag}`; `data` is base64 of signed 8-bit.
- `set_sample_data {sample, data, name?, volume?, finetune?, loop_start?, loop_length?, expect?}` → change report.

## Playback [M5]

All return the playback state.

- `play {mode:"song"|"pattern", position?, pattern?, row?}`; `stop {}`.
- `set_position {position?, pattern?, row?}`, `set_mutes {muted:[4 booleans]}`, `set_tempo {tempo?, speed?}`. These are settings of the running tracker, never part of the song.

`play` and `stop` answer `BUSY` while a human records, unless `force` is true.

## Undo and checkpoints [M6]

Every change through the API first keeps the whole previous song in memory: at most 100 states or 64 MiB, the oldest dropped first.

- `undo {expect?}` takes back the newest API change, whichever client made it (so a client should state the `song` etag it knows); `CONFLICT` if anything has changed since. `get_history {}` → `{undo:[labels, newest first], checkpoints:[{id, label, checkpoint_etag}]}`.
- `create_checkpoint {label}` → `{id, label, checkpoint_etag}`, at most 20. `restore_checkpoint {id, expect?}` is itself undoable. `delete_checkpoint {id}`.

They live as long as the tracker runs and are not a replacement for saving.

## Rendering [M7]

`start_render {path, overwrite?, loops? 0-50, fade_seconds? 0-60, max_seconds? 1-3600, default 600}`, `get_render_status {}` and `cancel_render {}` all return the status: `{state:"idle"}`, or `{state:"running"|"done"|"failed"|"cancelled", path, seconds, sample_rate, percent (while running), message (if failed)}`.

- The file is written beside the destination under a temporary name and appears there only when it is complete. Longer than `max_seconds`, cancelled (also by the human's CANCEL button), or a full disk: no file.
- `UNSUPPORTED` if the renderer cannot handle the song (UPSTREAM, U3) or the song never ends.
- While it runs, everything but reading and the two other calls gives `BUSY` with reason `rendering`.
- Sample data that `EFx` or `E8x` altered during the render is put back. Mutes, stereo separation, Amiga model and filter apply as in upstream; `F00` does not end a render.
- The same song gives identical files, except that the first note a channel ever plays after program start begins a fraction of a sample off.
