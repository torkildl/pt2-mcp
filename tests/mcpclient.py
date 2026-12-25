"""Minimal MCP client over stdio, written against the specification rather than with the SDK that the server uses."""
import json
import subprocess
import sys


class ToolFailed(Exception):
    pass


class Mcp:
    def __init__(self, env: dict[str, str], version: str = "2025-11-25", stderr=subprocess.DEVNULL):
        self.proc = subprocess.Popen([sys.executable, "-m", "pt2_mcp.server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=stderr, text=True, env=env)
        self.id = 0
        self.init = self.request("initialize", protocolVersion=version, capabilities={}, clientInfo={"name": "test", "version": "0"})
        self.notify("notifications/initialized")

    def notify(self, method: str) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, **params) -> dict:
        self.id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            assert line, "the server closed its output"
            reply = json.loads(line)  # also checks that nothing but JSON reaches stdout
            if reply.get("id") == self.id:
                assert "error" not in reply, reply
                return reply["result"]

    def __call__(self, tool: str, /, **arguments) -> dict:
        result = self.request("tools/call", name=tool, arguments=arguments)
        if result.get("isError"):
            raise ToolFailed(result["content"][0]["text"])
        return result["structuredContent"]

    def close(self) -> None:
        self.proc.stdin.close()
        try:
            assert self.proc.wait(timeout=10) == 0
        finally:
            self.proc.kill()
            self.proc.stdout.close()
