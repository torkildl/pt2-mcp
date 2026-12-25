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
