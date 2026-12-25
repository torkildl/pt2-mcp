"""Raw client for the tracker's socket. Independent of python/src/pt2_mcp, so that tests of the API do not depend on it."""
from __future__ import annotations

import json
import pathlib
import socket


class ApiError(Exception):
    def __init__(self, error: dict):
        super().__init__(f"{error['code']}: {error['message']}")
        self.code = error["code"]
        self.message = error["message"]
        self.data = error.get("data") or {}


class Api:
    def __init__(self, path: pathlib.Path):
        self.path = path
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(str(path))
        self.reader = self.sock.makefile("rb")
        self.next_id = 0

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def read(self) -> dict | None:
        line = self.reader.readline()
        return json.loads(line) if line else None

    def raw(self, line: bytes) -> dict | None:
        self.send_raw(line + b"\n")
        return self.read()

    def __call__(self, method: str, **params) -> dict:
        self.next_id += 1
        reply = self.raw(json.dumps({"v": 1, "id": self.next_id, "method": method, "params": params}).encode())
        assert reply is not None, "the tracker closed the connection"
        assert reply["v"] == 1 and reply["id"] == self.next_id
        if "error" in reply:
            raise ApiError(reply["error"])
        return reply["result"]

    def close(self) -> None:
        self.reader.close()
        self.sock.close()
