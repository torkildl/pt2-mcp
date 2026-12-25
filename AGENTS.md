# Instructions for coding agents

The documentation in this repository is the project's memory. Do not rely on conversation history.

## Starting

1. Run `git status` and `git log --oneline -10`. Uncommitted changes may be someone's unfinished work.
2. Read `docs/STATUS.md` (it names the next task), then that milestone in `docs/ROADMAP.md`.
3. Before touching C code, read `docs/ARCHITECTURE.md`. Before touching musical logic, read `docs/TRACKER_SEMANTICS.md`.
4. Run `scripts/bootstrap-deps.sh` once and `scripts/test.sh` to confirm a green start.

## Layout

| Path | Owner |
|---|---|
| `src/`, `release/`, `vs2026_project/`, `pt_pal_editor/`, `make-*.sh` | Upstream. Change as little as possible. |
| `src/api/` | Ours: the C side of the API |
| `python/` | Ours: the MCP server |
| `tests/`, `scripts/`, `docs/`, `examples/`, `.github/` | Ours |

## Rules for C code

- All song and editor access happens on the tracker's main thread, from `apiPoll()`. There is no IPC thread. Do not add one.
- Wrap every change to patterns, order list or samples in `lockAudio()`/`unlockAudio()`. Call them unconditionally; do not copy upstream's `if (!audio.locked)` idiom (see ARCHITECTURE, "Audio lock").
- Validate the whole request before changing anything. A request succeeds completely or has no effect.
- Never let an API call reach a blocking dialog, `chdir()`, or an unbounded loop.
- Every edit in an upstream file sits inside `#ifdef PT2_MCP_API` and is listed in `docs/UPSTREAM.md`. Building without that define must give upstream behaviour.
- Upstream style in C: tabs, Allman braces, camelCase. Do not reformat upstream code.
- Do not fix upstream bugs in place. Guard against them in our code and record them in `docs/UPSTREAM.md`.

## Rules for Python code

- Python translates and formats; it holds no song state. The running tracker is authoritative.
- Nothing except MCP messages may go to stdout. Log to stderr.
- Dependencies: only `mcp` at run time unless `docs/DECISIONS.md` records why another is needed.

## Working method

- One milestone at a time, in roadmap order. It is done when every acceptance criterion has a passing test.
- Run `scripts/test.sh` before each commit. Never delete, skip or loosen a test to get green.
- The repository is public (`torkildl/pt2-mcp`). Commit with the owner's GitHub noreply address, the one in `git log -1 --format=%ae`, never a private one, and keep personal details out of files and messages.
- Small commits, imperative English summary of at most about 60 characters, with the reason in the body when it is not obvious. Stage files by name.
- With each milestone, update `docs/STATUS.md` and tick `docs/ROADMAP.md`. Record significant choices in `docs/DECISIONS.md`. A change to the wire format changes `docs/API.md` in the same commit.
- Write prose in Markdown with one paragraph per line.

## Not without the owner's permission

Pushing, adding remotes, rewriting history, discarding changes, merging upstream, `sudo`, changing files outside this repository (including user MCP configuration), or starting the tracker on the owner's desktop and speakers. Tests use dummy or virtual displays and audio.
