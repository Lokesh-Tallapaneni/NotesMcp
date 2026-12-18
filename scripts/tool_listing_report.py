"""Size of the MCP ``tools/list`` answer per toolset (full, core, search), and per tool.

Sizes are characters of compact JSON, the measure ``tests/mcp_server/test_listing_budget.py`` uses;
tokens are not measured. Per tool: total, description, input schema, the parameter ``description``
text inside the input schema, the output schema (built from the response model) and the
annotations (whose ``title`` repeats the tool's own).

    uv run python scripts/tool_listing_report.py            # all three toolsets
    uv run python scripts/tool_listing_report.py --toolset full --top 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.mcp_server._helpers import make_service
from veloce.contrib.mcp.server import MCPServer

from notesmcp.agents.mcp_instructions import INSTRUCTIONS
from notesmcp.config import Settings
from notesmcp.mcp_surface import mcp_mount_options
from notesmcp.web.app import create_app


def _size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":")))


def _param_description_chars(schema: Any) -> int:
    if isinstance(schema, dict):
        own = len(schema["description"]) if isinstance(schema.get("description"), str) else 0
        return own + sum(_param_description_chars(v) for v in schema.values())
    if isinstance(schema, list):
        return sum(_param_description_chars(v) for v in schema)
    return 0


async def _list(toolset: str) -> list[dict[str, Any]]:
    service = await make_service()
    try:
        return await _list_from(service, toolset)
    finally:
        await service.cache.close()


async def _list_from(service: Any, toolset: str) -> list[dict[str, Any]]:
    app = create_app(service=service)
    options = mcp_mount_options(Settings(mcp_toolset=toolset))  # type: ignore[arg-type]
    server = MCPServer(app, **options)
    await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "report", "version": "0"},
            },
        }
    )
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    tools: list[dict[str, Any]] = resp["result"]["tools"]
    return tools


def _report(toolset: str, tools: list[dict[str, Any]], top: int | None) -> None:
    rows = sorted(
        (
            (
                t["name"],
                _size(t),
                len(t.get("description") or ""),
                _size(t.get("inputSchema", {})),
                _param_description_chars(t.get("inputSchema", {})),
                _size(t["outputSchema"]) if "outputSchema" in t else 0,
                _size(t.get("annotations", {})),
            )
            for t in tools
        ),
        key=lambda r: r[1],
        reverse=True,
    )
    total = _size(tools)
    desc, schema, params, output, notes = (sum(r[i] for r in rows) for i in (2, 3, 4, 5, 6))
    print(f"\n## {toolset}: {len(tools)} tools, {total} chars")
    print(
        f"description {desc}, input schema {schema} (parameter descriptions {params}), "
        f"output schema {output} ({_share(output, total)}), annotations {notes}"
    )
    print(f"{'tool':28} {'total':>6} {'desc':>6} {'input':>6} {'p-desc':>6} {'output':>6}")
    for name, size, d, s, p, o, _a in rows[:top] if top else rows:
        print(f"{name:28} {size:6} {d:6} {s:6} {p:6} {o:6}")


def _share(part: int, total: int) -> str:
    return f"{round(100 * part / total)} %" if total else "0 %"


async def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--toolset", choices=["full", "core", "search"], action="append")
    parser.add_argument("--top", type=int, default=None)
    args = parser.parse_args()
    print(f"serverInfo.instructions: {len(INSTRUCTIONS)} chars")
    for toolset in args.toolset or ["full", "core", "search"]:
        _report(toolset, await _list(toolset), args.top)


if __name__ == "__main__":
    asyncio.run(_main())
