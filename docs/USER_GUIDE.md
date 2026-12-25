# User guide

pt2-mcp lets Claude Code or Codex work on music in the same ProTracker window that you use.

## Install (Ubuntu or Debian)

You need `git`, `cmake`, a C compiler and [uv](https://docs.astral.sh/uv/). None of the steps below uses `sudo`.

```
cd pt2-mcp
scripts/bootstrap-deps.sh        # SDL2 development files, unpacked inside the project
scripts/build.sh release         # builds the tracker
uv sync --project python --no-dev  # downloads the MCP SDK now, not when the agent first starts
```

Then tell your agent about the server, with the full path to this folder:

```
claude mcp add --scope user pt2 -- uv run --project /full/path/to/pt2-mcp/python pt2-mcp
codex mcp add pt2 -- uv run --project /full/path/to/pt2-mcp/python pt2-mcp
```

Or put it in a project's `.mcp.json` (Claude Code):

```
{"mcpServers": {"pt2": {"command": "uv", "args": ["run", "--project", "/full/path/to/pt2-mcp/python", "pt2-mcp"]}}}
```

or in `~/.codex/config.toml` (Codex; finding and calling the tools is tested, a whole session is not):

```
[mcp_servers.pt2]
command = "uv"
args = ["run", "--project", "/full/path/to/pt2-mcp/python", "pt2-mcp"]
```

## Start

```
mkdir -p ~/Music/tracker
scripts/run-tracker.sh ~/Music/tracker              # or with a song in it: ... ~/Music/tracker my-song.mod
```

The folder is the **only** place where the agent can read and write files, so put samples you want it to use there. It can read any file in it, so make a folder for this rather than giving it your home folder. Start the agent in another terminal, and ask it something. To use the tracker without any agent access, start `build/release/bin/pt2-clone` from `release/other` instead.

## Things to ask

- "Look at the song in ProTracker and tell me how it is built."
- "Make a slow, dark tune in A minor with bass, pad and drums. Use synthesised samples. Three patterns and an intro. Play it when you are done."
- "Import kick.wav, bass.wav and stab.wav from my tracker folder into samples 1 to 3 and make a two-pattern groove."
- "I have just written a melody in channel 4 of pattern 2. Add a bass line in channel 1 that fits it."
- "Make a checkpoint, then try a busier version of pattern 3. If I don't like it, go back."
- "Is there anything in the song that would be lost when saving?"
- "Render the song to WAV and check whether it clips."

`examples/example.mod` is a small original tune to try things on. Copy it to your music folder first.

## Working together

- Changes by the agent appear on the screen at once. Your own unsaved work counts too: the agent cannot start a new song or load another one over it without being told to.
- If you change something the agent has read, its next change to that part is refused and it must look again. It does not overwrite what you just did.
- The agent can change notes, patterns, the order list and sample settings while the song plays, and you hear it when the row comes round again. Try: "Loop pattern 0 and make the bass busier while it plays." To load, save, import samples or render, it must stop the music first. The loop goes on until you ask for the whole song, also after an undo.
- It cannot change anything while you record, or while a dialog or text field is open.
- If a song plays, the pattern on the screen changes by itself. Then Ctrl+U is even less certain to hit the right pattern: ask the agent to undo.
- To take back something the agent did, ask it to undo. Ctrl+U in the tracker does so too, **but only if that pattern was on the screen when the agent changed it**. Otherwise Ctrl+U, as in the original tracker, puts the older content of *another* pattern there; pressing it once more puts things right.
- Songs that use the effect EFx change their own sample data while they play. The agent then sees that as a change, and cannot undo what it did before.
- Undo steps and checkpoints are gone when the tracker closes. Save what you want to keep.

## Troubleshooting

| Problem | Solution |
|---|---|
| "No running tracker found" | Start it with `scripts/run-tracker.sh`. A tracker started in another way has no connection. |
| "Several trackers are running" | Close all but one, or set `PT2_MCP_SOCKET` for the MCP server to one of the sockets listed in the message. |
| The agent may not read or write a file | It must be in the folder given to `run-tracker.sh`. Links that lead out of it are refused. |
| Everything is refused as busy | Answer the open dialog, finish typing in the text field, or stop the song. |
| "did not answer in time" | The tracker is frozen or the computer is overloaded. |
| "cut off" when loading a module | It has samples above 64 KiB. Set `64K_LIMIT=FALSE` in `release/other/protracker.ini` and restart, or let the agent shorten them. |
| No sound | Check that ordinary playback works in the tracker. Settings are in `release/other/protracker.ini`. |
| `run-tracker.sh` says it is not built | `scripts/build.sh release` |
| The agent still behaves as before an update | Restart both the tracker and the agent. |
| The build does not find SDL2 | `scripts/bootstrap-deps.sh`, or on systems other than Debian and Ubuntu install the SDL2 development package. |
| A FLAC file is refused | Convert it to WAV. The tracker's FLAC reader is unsafe with damaged files. |
| The program does not quit on `kill` | Use Ctrl+C or the window's close button (a known upstream defect). |

## Remove

`claude mcp remove pt2` or `codex mcp remove pt2`, then delete the folder. Nothing is installed elsewhere.
