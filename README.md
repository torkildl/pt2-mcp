# pt2-mcp

Lets AI agents inspect, compose, edit, arrange, analyse and play music in a running [ProTracker 2 clone](https://github.com/8bitbubsy/pt2-clone) through the Model Context Protocol, while a human uses the same window.

The agent works in the tracker itself: it writes patterns, imports or synthesises samples, arranges, plays, saves and renders, and what it does appears on your screen. It does not overwrite what you do meanwhile.

> **Early version, for trying out.** It runs on Linux, must be built from source, and has so far been used by one person on one computer. Save your songs, and please [report what goes wrong](https://github.com/torkildl/pt2-mcp/issues).

Works with Claude Code. From Codex, finding and calling the tools is tested, but not a whole session. [docs/STATUS.md](docs/STATUS.md) says what is and is not verified.

**Written by AI.** The code, tests and documentation of this fork were written by AI coding agents, directed by a person who does not write the code and looks after the project in their spare time. AI agents have also reviewed it, among them the one that wrote most of it; [docs/REVIEW.md](docs/REVIEW.md) has what they found. No programmer has reviewed it yet, and anyone who wants to is very welcome.

This is a fork of pt2-clone by Olav Sørensen (8bitbubsy). It is not an official pt2-clone release; please do not report problems with this fork upstream. The original readme is kept in [docs/upstream-README.md](docs/upstream-README.md).

## Quick start (Ubuntu)

Needs `git`, `cmake`, a C compiler and [uv](https://docs.astral.sh/uv/).

```
git clone https://github.com/torkildl/pt2-mcp && cd pt2-mcp
scripts/bootstrap-deps.sh                 # SDL2 headers and test tools into .deps/, no sudo
scripts/build.sh release
uv sync --project python --no-dev          # the MCP server and what it needs
claude mcp add --scope user pt2 -- uv run --project "$PWD/python" pt2-mcp
scripts/run-tracker.sh ~/Music            # the folder that the agent may use
```

Then ask, for instance: "Make a short tune in ProTracker with synthesised samples, and play it." More in the [user guide](docs/USER_GUIDE.md).

Agent access is off unless the tracker is started this way. It never opens a network port.

## Documentation

| File | Contents |
|---|---|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Installing, using, example prompts, troubleshooting |
| [AGENTS.md](AGENTS.md) | Rules for coding agents. Start here to develop. |
| [docs/STATUS.md](docs/STATUS.md) | Where the project stands and the exact next task |
| [docs/REVIEW.md](docs/REVIEW.md) | Review by AI agents: findings, fixes, verdict |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Ordered milestones with acceptance criteria |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Source audit and design |
| [docs/API.md](docs/API.md) | JSON API between tracker and MCP server |
| [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md) | Tools offered to agents |
| [docs/TRACKER_SEMANTICS.md](docs/TRACKER_SEMANTICS.md) | How ProTracker data and playback behave |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log |
| [docs/SECURITY.md](docs/SECURITY.md), [docs/TESTING.md](docs/TESTING.md), [docs/UPSTREAM.md](docs/UPSTREAM.md) | Security model, tests, relation to upstream |

## License

BSD 3-Clause, like upstream: see [LICENSE](LICENSE) and [LICENSES.txt](LICENSES.txt).
