# pt2-mcp

Lets AI agents inspect, compose, edit, arrange, analyse and play music in a running [ProTracker 2 clone](https://github.com/8bitbubsy/pt2-clone) through the Model Context Protocol, while a human uses the same window.

**Status: groundwork only.** The unmodified tracker builds and runs, and the design is settled, but no agent functionality exists yet. See [docs/STATUS.md](docs/STATUS.md).

This is a fork of pt2-clone by Olav Sørensen (8bitbubsy). It is not an official pt2-clone release; please do not report problems with this fork upstream. The original readme is kept in [docs/upstream-README.md](docs/upstream-README.md).

## Quick start (Ubuntu)

```
scripts/bootstrap-deps.sh     # SDL2 headers + Xvfb into .deps/, no sudo
scripts/build.sh release      # -> build/release/bin/pt2-clone
scripts/test.sh               # builds, lints and runs all tests
```

To start the tracker by hand: `cd release/other && ../../build/release/bin/pt2-clone [song.mod]` (it reads `protracker.ini` from the current directory).

## Documentation

| File | Contents |
|---|---|
| [AGENTS.md](AGENTS.md) | Rules for coding agents. Start here to develop. |
| [docs/STATUS.md](docs/STATUS.md) | Where the project stands and the exact next task |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Ordered milestones with acceptance criteria |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Source audit and design |
| [docs/API.md](docs/API.md) | JSON API between tracker and MCP server |
| [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md) | Tools offered to agents |
| [docs/TRACKER_SEMANTICS.md](docs/TRACKER_SEMANTICS.md) | How ProTracker data and playback behave |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log |
| [docs/SECURITY.md](docs/SECURITY.md), [docs/TESTING.md](docs/TESTING.md), [docs/UPSTREAM.md](docs/UPSTREAM.md) | Security model, tests, relation to upstream |

## License

BSD 3-Clause, like upstream: see [LICENSE](LICENSE) and [LICENSES.txt](LICENSES.txt).
