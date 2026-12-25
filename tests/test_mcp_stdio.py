"""The server must speak both MCP eras over stdio: Claude Code probes 2026-07-28 and falls back to 2025-11-25."""
import json
import subprocess
import sys

import pytest

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"}}


def exchange(*messages: dict) -> list[dict]:
    payload = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    proc = subprocess.Popen([sys.executable, "-m", "pt2_mcp.server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)
    try:
        proc.stdin.write(payload)
        proc.stdin.flush()
        replies = [json.loads(proc.stdout.readline()) for m in messages if "id" in m]
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0, "server must exit when stdin closes"
        return replies
    finally:
        proc.kill()


@pytest.mark.parametrize("version", ["2025-06-18", "2025-11-25"])
def test_handshake_era(version):
    init, call = exchange(
        {"id": 0, "method": "initialize", "params": {"protocolVersion": version, "capabilities": {},
                                                      "clientInfo": {"name": "test", "version": "0"}}},
        {"method": "notifications/initialized"},
        {"id": 1, "method": "tools/call", "params": {"name": "get_effect_reference", "arguments": {"effect": "C40"}}})
    assert init["result"]["protocolVersion"] == version
    assert call["result"]["structuredContent"]["effects"][0]["effect"] == "Cxx"


def test_stateless_era():
    discover, call = exchange(
        {"id": 0, "method": "server/discover", "params": {"_meta": META}},
        {"id": 1, "method": "tools/call", "params": {"name": "get_effect_reference", "arguments": {"effect": "C40"}, "_meta": META}})
    assert "2026-07-28" in discover["result"]["supportedVersions"]
    assert call["result"]["structuredContent"]["effects"][0]["effect"] == "Cxx"
