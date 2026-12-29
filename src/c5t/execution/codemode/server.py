"""The MCP server (stdio) that offers c5t tools; pctx turns them into Code Mode's typed API."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import tools as toolbox


def build(tools: list[toolbox.Tool], root: Path):
    """An MCP server whose tools run c5t commands in `root` (MCP Python SDK 2.x)."""
    from mcp import types
    from mcp.server.lowlevel import Server

    by_name = {t.name: t for t in tools}

    async def on_list_tools(_ctx, _params) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t.name, description=t.description, input_schema=t.schema)
                for t in tools
            ]
        )

    async def on_call_tool(_ctx, params) -> types.CallToolResult:
        tool = by_name.get(params.name)
        if tool is None:
            answer = {"error": f"no c5t tool named {params.name!r}"}
        else:
            answer = toolbox.call(tool, dict(params.arguments or {}), root)
        text = types.TextContent(type="text", text=json.dumps(answer, sort_keys=True))
        return types.CallToolResult(content=[text], is_error="error" in answer)

    return Server("c5t", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="c5t-codemode-server", description=__doc__)
    p.add_argument("--root", type=Path, default=Path.cwd(), help="folder the tools run in")
    p.add_argument("--tools", type=Path, help="another tools file (default: built in)")
    args = p.parse_args(argv)
    import anyio
    from mcp.server.stdio import stdio_server

    server = build(toolbox.load(args.tools), args.root.resolve())

    async def run() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(run)
    return 0
