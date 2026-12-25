# Decision log

All dated 2026-12-25. New decisions are added at the end; replaced ones are marked, not removed.

**D1. Fork with upstream history at the repository root.** Merging stays an ordinary `git merge` and history is intact. A submodule with patches, or a subtree, would make each merge and each C change harder. Cost: our files sit beside upstream's, and the README had to move.

**D2. Work on `main`, compare with a baseline tag.** Avoids confusion with upstream's `master`.

**D3. Unix socket with one JSON object per line.** Simple to inspect and to implement in C. D-Bus, HTTP and shared memory add dependencies or complexity without benefit; TCP would expose the tracker to other users.

**D4. No IPC thread; poll from the main loop.** *Changes the proposed design.* The proposal assumed an IPC thread handing work to the main thread. A per-frame poll removes the queue, its locks and its shutdown problems, and makes it impossible to touch the song from the wrong thread. Cost: up to one frame of delay per request, more if the window system throttles drawing. If M1 measures delays above 250 ms with a hidden window, revisit.

**D5. Vendor cJSON (MIT, two files).** Parsing untrusted input is the wrong place for our own code. jsmn only tokenises; json-c and Jansson would be linked dependencies. Upstream already vendors miniflac in the same way.

**D6. Raw periods on the wire, note names in Python.** Periods are lossless for modules with non-standard pitches and keep music formatting out of C.

**D7. Own undo journal and content hashes.** Upstream's undo holds one unlabelled pattern. Hashes detect human edits without touching the roughly 100 places that mark the song modified. A revision counter in `updateWindowTitle()` was rejected: it also fires without changes, and playback effects that alter samples bypass it.

**D8. The tracker enforces file and safety rules, not Python.** Any program run by the user can connect, so the authoritative side must check.

**D9. Guard against upstream defects instead of fixing them.** Keeps the difference from upstream minimal. Fixes can be offered upstream if the owner wishes.

**D10. Configuration by environment variables.** The tracker treats `argv[1]` as a file name, so options would mean changing argument handling.

**D11. `mcp` SDK 2.x.** Serves both protocol eras over stdio, tested. SDK 1.x is in maintenance. Python 3.11 is the SDK's minimum.

**D12. Compile-time switch `PT2_MCP_API`, on in our builds.** Upstream's own build scripts do not list our files and must keep working; without the switch the program is upstream's.

**D13. Dependencies unpacked into `.deps/`.** `sudo` was not authorised. Works on Debian and Ubuntu; others install SDL2 headers normally.

**D14. The API uses explicit method names and no handshake.** *Changes the first specification.* The owner's development brief names the operations (`get_pattern`, `play_song`, ...), so API and MCP tools use the same words, and `hello` is replaced by `get_version` and `get_capabilities`. With no handshake each request stands alone, and a client can reconnect freely after a tracker restart.

**D15. Undo and checkpoints keep whole songs.** *Replaces the cell journal of D7; the content hashes stay.* A song without sample data is 150 kB, so copying it takes well under a frame, and one mechanism serves undo, checkpoints, failed imports, `new_song` and `load_module`. A journal of cells could have undone an agent's change while keeping later human changes elsewhere; now that gives `CONFLICT`. In-memory copies also replace the planned backup files.

**D16. A malformed line does not close the connection.** The line framing is intact, so nothing is gained by closing. Several waiting requests are served per frame, limited to about 4 ms.

**D17. FLAC import is refused.** Upstream's decoder call can write past its buffers when a frame claims more channels than the header, and past the sample slot for long files. WAV, AIFF and IFF files are checked before upstream's loaders see them.

**D18. Edits only while playback is stopped, for now.** Required by the brief for the first version. Replaced by D22.

**D19. Analysis in Python without NumPy.** The song walk, key and pitch estimates and WAV levels need no more than the standard library and take well under a second for ordinary songs. `analyze_rendered_audio` reads the WAV file in Python, after checking the path against the tracker's permitted directories.

**D20. The MCP server remembers what the agent has seen.** Every write carries the etags of the last read, and anything never read is expected to be empty. The agent does not have to handle etags, and cannot forget them. Only what a tool really shows counts as seen: not data fetched for analysis or checks, not a pattern of which only some rows were read (review finding H1). `undo` and `restore_checkpoint` need that the song overview has been read, except `undo` of the agent's own last edit. Discarding unsaved work is tied to the etag too.

**D21. A small synthesiser for samples (`synthesize_sample`).** Not in the brief, but without it an agent cannot make any sound unless the user supplies files. Waveforms and simple drums only, deterministic.

**D22. Edits while the song plays.** Replaces D18. The replayer reads the patterns row by row in the audio callback, so changes under the audio lock are safe and are heard when the row comes round. Allowed for `apply_edits`, `undo` and checkpoints. Not for sample data, files and new songs: they silence the voices or replace what is being heard, and stopping first is no loss there. While a human records, nothing may be changed. *Alternative:* queue the changes until the pattern starts again; that gives a cleaner moment, but the agent could then not read back what it wrote.
