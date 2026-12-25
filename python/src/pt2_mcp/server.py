"""MCP entry point (stdio). Skeleton only: tracker tools arrive with milestones M3+ in docs/ROADMAP.md."""

from mcp.server import MCPServer

from pt2_mcp import __version__

mcp = MCPServer("pt2-mcp", version=__version__)


@mcp.tool()
def server_info() -> dict[str, str]:
    """Report the pt2-mcp server version and implementation status."""
    return {"version": __version__, "status": "skeleton: no tracker connection implemented yet"}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
