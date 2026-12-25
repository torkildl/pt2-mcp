# Internal API, version 1

Between tracker (server) and MCP server (client). **Specified, not yet implemented**; the milestone that implements each method is in brackets. Until M4 is complete the format may change freely. After that, additions keep version 1 and incompatible changes raise it.

## Transport

- Unix stream socket, `$XDG_RUNTIME_DIR/pt2-mcp/<pid>.sock`. Directory mode 0700, socket 0600. Connections from another user ID are closed.
- Enabled by `PT2_MCP=1` in the tracker's environment. `PT2_MCP_ROOTS` is a colon-separated list of absolute directories in which files may be read and written; without it, all file methods return `FORBIDDEN`. `PT2_MCP_SOCKET` overrides the path.
- One JSON object per line, UTF-8, ending in `\n`.
- Limits: request 1 MiB, response 4 MiB, nesting 16, 4 connections, one outstanding request per connection. An oversized or malformed line gets an error and the connection is closed. A line not completed within 5 s closes the connection.
- The client should time out after 5 s. Because a timed-out edit may still have been applied, the client must then reconnect and re-read, not resend.

```
-> {"v":1,"id":7,"method":"transport.play","params":{"mode":"song","position":2}}
<- {"v":1,"id":7,"result":{"playing":true}}
<- {"v":1,"id":7,"error":{"code":"BUSY","message":"a dialog is open in the tracker","data":{"reason":"dialog"}}}
```

`id` is an integer. Unknown parameters are rejected with `INVALID`, so typing mistakes are not ignored.

## Errors

| Code | Meaning |
|---|---|
| `PARSE`, `VERSION`, `UNKNOWN_METHOD` | Not JSON or wrong envelope; unsupported `v`; no such method |
| `INVALID` | Bad parameters. `data.path` points to the offending one, e.g. `ops[3].cells[12]` |
| `TOO_LARGE` | A limit is exceeded |
| `BUSY` | Not possible now. `data.reason`: `dialog`, `text_edit`, `rendering`, `sampling`, `disk_op`, `mouse_drag`. Retry later. |
| `CONFLICT` | An etag did not match. `data.changed` lists what differs |
| `UNSAVED` | Would discard unsaved work |
| `EXISTS`, `NOT_FOUND`, `FORBIDDEN`, `IO`, `FORMAT` | File exists; missing; outside the allowed directories; read/write failure; not a usable file |
| `UNSAFE` | Refused because upstream would misbehave (U3) |
| `INTERNAL` | A bug |

An error always means nothing was changed.

## Data types

- **Cell:** `[period, sample, command, param]`, integers. Empty is `[0,0,0,0]`. Written periods must be 0 or one of the 36 standard ones. In writes, `null` in any position leaves that field unchanged.
- **Etag:** 16 hex digits, FNV-1a 64 of the content. Opaque to clients.
- **Sample settings:** `{"name","volume","finetune","loop_start","loop_length"}`; finetune is -8..7, positions are even byte offsets.

## Methods

### Session

- `hello {client}` [M1] → `{api, tracker, pid, limits, roots, methods}`. Must come first.
- `session.state {}` [M2] → `{playing, mode, play_mode, position, pattern, row, speed, tempo, modified, current_sample, muted:[4], busy, playback_seconds}`. `mode` is idle/edit/play/record; `busy` is null or a reason. Always answered, also while a dialog is open.

### Reading

- `song.get {}` [M2] → `{name, length, order:[128], order_etag, patterns_saved, patterns_used:[...], samples:[31 × settings + length + etag], file_size}`. `patterns_used` lists patterns with any content; those at or above `patterns_saved` would be lost on saving.
- `pattern.get {patterns:[1..16 numbers]}` [M2] → `{patterns:[{pattern, etag, cells:[256 cells, row by row]}]}`.
- `sample.get_data {sample, offset?, length?}` [M6] → `{data: base64 of signed 8-bit, etag}`.

### Editing

- `song.apply {ops:[1..256], expect?, label?, dry_run?}` [M4] → `{transaction, changed:{cells, patterns:[{pattern, etag}], order, samples}, order_etag, warnings:[...]}`. All or nothing.

  | Op | Fields |
  |---|---|
  | `cells` | `pattern`, `cells`: list of `[row, channel, period, sample, command, param]`. At most 25600 in one request, no duplicates. |
  | `order` | `order`: 1-128 pattern numbers. Sets the length. Remaining slots are kept unless `clear_rest` is true. |
  | `name` | `name` |
  | `sample` | `sample`, plus any sample settings except data |

  `expect` is `{patterns:{"3":etag}, order:etag, samples:{"1":etag}}`. `dry_run` validates and reports without changing. Warnings include patterns that would not be saved.
- `history.list {}`, `history.undo {transaction?}`, `history.redo {}` [M4]. Undo takes the newest transaction only; naming one asserts which is meant. At most 100 transactions or 64 MiB; the oldest are dropped. Loading or clearing the song empties the journal.
- `sample.set_data {sample, data, settings, expect?}` [M6]. Even length within the tracker's limit. Undoable.

### Transport [M3]

- `transport.play {mode:"song"|"pattern", position?, pattern?, row?}`, `transport.stop {}`.
- `transport.mute {channels:[bool × 4]}`.
- `transport.audition {sample, note:0..35, channel}`.

`BUSY` while recording, so an agent cannot interrupt a human's take; `transport.stop {force:true}` overrides.

### Files

Paths are absolute, resolved with symlinks followed, and must lie within a permitted directory.

- `module.save {path, overwrite?=false}` [M5] → `{path, bytes, patterns_lost:[...]}`. Writes a temporary file beside the target, checks its size, then renames.
- `module.load {path, discard_unsaved?=false}` and `module.new {discard_unsaved?=false}` [M5]. Without the flag, unsaved work gives `UNSAVED`. With it, a backup is first written to `$XDG_STATE_HOME/pt2-mcp/backups/` and its path returned. Packed modules are refused.
- `sample.load_file {sample, path, downsample?=true, expect?}` [M6].
- `render.start {path, overwrite?=false, loops?=0, fade_seconds?=0, max_seconds?=600}`, `render.status {}`, `render.cancel {}` [M7]. One render at a time. Status is `{state:"idle"|"running"|"done"|"failed"|"cancelled", percent, path, seconds}`.
