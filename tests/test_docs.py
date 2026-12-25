"""The documentation and the example module agree with the code."""
import asyncio
import re
import subprocess
import sys

from conftest import ROOT
from pt2_mcp import server


def test_example_module(tracker):
    made = tracker.files / "example.mod"
    subprocess.run([sys.executable, ROOT / "scripts/make-example.py", made], check=True, timeout=60)
    assert made.read_bytes() == (ROOT / "examples/example.mod").read_bytes(), "run scripts/make-example.py"
    api = tracker.start_api()
    assert api("check_module", path=str(made))["valid"] is True
    api("load_module", path=str(made))
    api("save_module", path=str(tracker.files / "saved.mod"))
    assert (tracker.files / "saved.mod").read_bytes() == made.read_bytes()


def test_every_tool_is_documented():
    tools = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    text = (ROOT / "docs/MCP_TOOLS.md").read_text()
    listed = set(re.findall(r"^\| `(\w+)`", text, re.MULTILINE))
    assert listed == tools


def test_links():
    for path in [ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md")]:
        if path.name == "upstream-README.md":
            continue
        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", path.read_text()):
            assert (path.parent / target).exists(), f"{path.name}: {target}"
