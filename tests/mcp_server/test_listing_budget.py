"""The MCP tool listing stays inside a size budget, so new tools do not bloat every session."""

from __future__ import annotations

import json
from typing import Any

from tests.mcp_server._helpers import make_server, make_service

BASELINE_CHARS = 103_342
RECORD_TOOL_ALLOWANCE = 8_000
RECORD_TOOLS = {"record_types", "find_records", "write_record", "link_record"}
RECORD_TOOL_MAX_CHARS = 3_500


def _size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":")))


async def _listed_tools() -> list[dict[str, Any]]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    tools: list[dict[str, Any]] = resp["result"]["tools"]
    return tools


async def test_tools_list_stays_within_budget() -> None:
    tools = await _listed_tools()
    assert _size(tools) <= BASELINE_CHARS + RECORD_TOOL_ALLOWANCE


async def test_each_record_tool_entry_is_small() -> None:
    tools = await _listed_tools()
    record_tools = [t for t in tools if t["name"] in RECORD_TOOLS]
    assert all(_size(t) <= RECORD_TOOL_MAX_CHARS for t in record_tools)
