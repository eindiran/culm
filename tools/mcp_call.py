"""
Call one tool of `bambu mcp` from the shell, for manual testing of the MCP server.

Starts this checkout's `bambu mcp` as a stdio MCP server, calls TOOL with the JSON object
ARGS and prints the result: structured content as JSON, text as it is, and an image as
its type and size (`--save-image` writes it to a file). A tool error prints its text on
stderr and exits 1. `--list` prints each tool's name, annotations and parameters.

    .venv/bin/python tools/mcp_call.py printer_status
    .venv/bin/python tools/mcp_call.py check_file '{"file": "/abs/path/cube.gcode.3mf"}'
    .venv/bin/python tools/mcp_call.py --list
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
from pathlib import Path
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError
from mcp.types import ImageContent, TextContent


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("tool", nargs="?", help="tool name")
    parser.add_argument("args", nargs="?", default="{}", help="tool arguments as a JSON object")
    parser.add_argument("--list", action="store_true", help="list the tools")
    parser.add_argument("--save-image", type=Path, help="write a returned image to this file")
    parser.add_argument("--host", help="printer address for bambu mcp (default: its config)")
    args = parser.parse_args()
    if not args.list and not args.tool:
        parser.error("give TOOL or --list")
    return args


async def _main(args: argparse.Namespace) -> int:
    server = ["-m", "bambu_tools.cli", "mcp", *([f"--host={args.host}"] if args.host else [])]
    async with Client(StdioServerParameters(command=sys.executable, args=server)) as client:
        if args.list:
            for tool in (await client.list_tools()).tools:
                hints = tool.annotations.model_dump(exclude_none=True) if tool.annotations else {}
                parameters = list(tool.input_schema.get("properties", {}))
                print(json.dumps({"name": tool.name, "annotations": hints, "input": parameters}))
            return 0
        arguments: dict[str, Any] = json.loads(args.args)
        result = await client.call_tool(args.tool, arguments)
        if result.is_error:
            print(" ".join(getattr(c, "text", "") for c in result.content), file=sys.stderr)
            return 1
        if result.structured_content is not None:
            print(json.dumps(result.structured_content, indent=2))
            return 0
        for block in result.content:
            match block:
                case TextContent():
                    print(block.text)
                case ImageContent():
                    data = base64.b64decode(block.data)
                    print(f"image: {block.mime_type}, {len(data)} bytes")
                    if args.save_image:
                        args.save_image.write_bytes(data)
        return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(_main(_parse())))
    except* (MCPError, OSError) as group:
        # The server exited before answering; its own stderr above says why.
        leaf: BaseException = group
        while isinstance(leaf, BaseExceptionGroup):
            leaf = leaf.exceptions[0]
        print(f"mcp_call: bambu mcp stopped: {leaf}", file=sys.stderr)
        sys.exit(1)
