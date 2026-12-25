# Security

## What we protect

The user's unsaved music and existing files, against mistakes by an agent and against hostile content in modules and samples. Another program running as the same user is **not** defended against: it can already read and write the same files.

## Measures

| Risk | Measure |
|---|---|
| Unwanted access | Off unless `PT2_MCP=1`. Unix socket only, never TCP. Directory 0700, socket 0600, peer user ID checked. |
| Files outside the project | The tracker itself enforces `PT2_MCP_ROOTS`, so a client that bypasses the Python server gains nothing. Paths are resolved with `realpath()` (parent directory for new files) before the check. No roots means no file access. There remains a short gap between check and use, acceptable since only the same user could exploit it. |
| Lost work | No overwriting or discarding without an explicit parameter; the previous song is kept in memory for undo; etags; files are written under a temporary name first |
| Malformed requests | Limits on size, nesting, count and time; strict types; unknown fields rejected; fuzzing under ASan and UBSan |
| Malformed modules and samples | Upstream loaders are not memory-safe (UPSTREAM, U2). Modules are checked for signature and size first and packed ones refused. WAV, AIFF and IFF files are checked too, and FLAC is refused (D17). Files a human opens in the GUI take the ordinary upstream path. |
| Text in modules | Sample names may contain instructions aimed at an AI. Returned as data; tool descriptions say so. |
| Endless rendering | Time limit, cancelling, one render at a time; songs that never end or trigger U3 are refused |
| Frozen GUI | Requests get about 4 ms per frame, non-blocking I/O, API calls never open dialogs |

## Socket lifecycle

The path is unlinked at normal exit. At start, a leftover socket is removed only if it is owned by us and refuses connections. The API opens no network connections and keeps no secrets.

## Reporting

Report problems in this fork to its owner, not to the upstream author.
