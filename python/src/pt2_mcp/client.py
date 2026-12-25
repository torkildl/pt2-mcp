"""Connection to the tracker's socket (docs/API.md).

Each call opens its own connection, so a restarted tracker is found again without further ado.
The song itself is never stored here. What is remembered is the etag of everything the agent has
seen, so that a write can be refused if a human has changed the same thing since.
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import threading

TIMEOUT = 10.0
MAX_RESPONSE = 4 * 1024 * 1024

START_HELP = (
    "Ask the user to start the tracker from the pt2-mcp repository with scripts/run-tracker.sh, "
    "or to start it with PT2_MCP=1 in its environment. A tracker started without that cannot be controlled."
)


class TrackerError(Exception):
    """The tracker refused a request (code from docs/API.md), or could not be reached (code NO_TRACKER)."""

    def __init__(self, code: str, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data or {}


def socket_directory() -> pathlib.Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    return pathlib.Path(runtime, "pt2-mcp") if runtime.startswith("/") else pathlib.Path(f"/tmp/pt2-mcp-{os.getuid()}")


def connect(path: pathlib.Path) -> socket.socket | None:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(TIMEOUT)
    try:
        sock.connect(str(path))
    except OSError:
        sock.close()
        return None
    return sock


def open_tracker() -> tuple[pathlib.Path, socket.socket]:
    wanted = os.environ.get("PT2_MCP_SOCKET")
    paths = [pathlib.Path(wanted)] if wanted else sorted(socket_directory().glob("*.sock"))
    found = [(path, sock) for path in paths if (sock := connect(path))]
    if len(found) == 1:
        return found[0]
    for _, sock in found:
        sock.close()
    if not found:
        raise TrackerError("NO_TRACKER", f"No running tracker found. {START_HELP}")
    names = ", ".join(path.stem for path, _ in found)
    raise TrackerError("NO_TRACKER", f"Several trackers are running (process IDs {names}). Ask the user to close all but one, "
                                     "or to set PT2_MCP_SOCKET to the socket of the right one.")


class Tracker:
    def __init__(self) -> None:
        self.lock = threading.RLock()  # the MCP SDK runs tools in worker threads
        self.path: pathlib.Path | None = None
        self.empty: dict[str, str] = {}
        self.seen: dict[tuple[str, int], str] = {}  # ("pattern", 3), ("sample", 1), ("structure", 0), ("song", 0) -> etag

    def call_quietly(self, method: str, **params) -> dict:
        """As call, for data that the agent does not get to see: it still has to read that before changing it."""
        with self.lock:
            seen = dict(self.seen)
            result = self.call(method, **params)
            self.seen = seen
            return result

    def call(self, method: str, **params) -> dict:
        """Send one request. Raises TrackerError for every kind of failure."""
        with self.lock:
            path, sock = open_tracker()
            with sock:
                if path != self.path:  # another tracker, or a restarted one: nothing we saw applies to it
                    self.path, self.seen, self.empty = path, {}, {}
                request = json.dumps({"v": 1, "id": 1, "method": method, "params": params}, separators=(",", ":"))
                try:
                    sock.sendall(request.encode() + b"\n")
                    with sock.makefile("rb") as reader:
                        line = reader.readline(MAX_RESPONSE + 1)
                except TimeoutError:
                    raise TrackerError("TIMEOUT", "The tracker did not answer in time. If this was a change it may still have been "
                                                  "made: read the song again before continuing.") from None
                except OSError as error:
                    raise TrackerError("NO_TRACKER", f"The connection to the tracker was lost ({error}).") from None
            if not line.endswith(b"\n"):
                raise TrackerError("NO_TRACKER", "The tracker closed the connection before answering. It may have been closed: "
                                                 "read the song again before continuing.")
            reply = json.loads(line)
            if "error" in reply:
                raise TrackerError(reply["error"]["code"], reply["error"]["message"], reply["error"].get("data"))
            self.remember(reply["result"])
            return reply["result"]

    def remember(self, result: dict) -> None:
        # a song overview lists pattern etags too, but the agent has not seen what is in those patterns
        for kind in ("sample",) if "title" in result else ("pattern", "sample"):
            for item in result.get(kind + "s") or []:
                if isinstance(item, dict) and "etag" in item:
                    self.seen[kind, item[kind]] = item["etag"]
        if "structure_etag" in result:
            self.seen["structure", 0] = result["structure_etag"]
        # an edit must not hide that someone else changed another part of the song before it
        previous = result.get("previous_song_etag")
        if "song_etag" in result and (previous is None or previous == self.seen.get(("song", 0))):
            self.seen["song", 0] = result["song_etag"]

    def forget_content(self) -> None:
        """After the whole song was replaced: only the overview in the answer has been seen."""
        self.seen = {key: etag for key, etag in self.seen.items() if key[0] in ("structure", "song")}

    def expect(self, patterns: set[int] = frozenset(), samples: set[int] = frozenset(), structure: bool = False) -> dict:
        """The "expect" parameter for a write: what the agent last saw, or empty for what it never looked at."""
        if not self.empty:
            self.empty = self.call("get_capabilities")["empty_etags"]
        result: dict = {}
        if patterns:
            result["patterns"] = {str(n): self.seen.get(("pattern", n), self.empty["pattern"]) for n in sorted(patterns)}
        if samples:
            result["samples"] = {str(n): self.seen.get(("sample", n), self.empty["sample"]) for n in sorted(samples)}
        if structure:
            result["structure"] = self.seen.get(("structure", 0), self.empty["structure"])
        return result
