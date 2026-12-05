"""The MCP tool listing stays inside a size budget, so new tools do not bloat every session.

Sizes are characters of compact JSON (``scripts/tool_listing_report.py`` prints them per tool).
"""

from __future__ import annotations

import json
from typing import Any

from tests.mcp_server._helpers import make_server, make_service

LISTING_MAX_CHARS = 100_000
RECORD_TOOLS = {"record_types", "find_records", "write_record", "link_record"}
RECORD_TOOL_MAX_CHARS = 3_500
NEW_TOOL_MAX_CHARS = 3_000

# Ceiling per tool: its measured size rounded up a little; unlisted tools get NEW_TOOL_MAX_CHARS.
TOOL_MAX_CHARS = {
    "add_comment": 1_300,
    "add_item": 3_700,
    "agent_ack": 1_400,
    "agent_broadcast": 800,
    "agent_context": 6_200,
    "agent_drain_inbox": 1_900,
    "agent_list_agents": 1_600,
    "agent_list_messages": 1_900,
    "agent_recv": 2_200,
    "agent_register": 2_000,
    "agent_send": 1_600,
    "agent_whoami": 1_000,
    "bulk_apply": 4_800,
    "duplicate": 2_800,
    "find_items": 9_000,
    "find_records": 2_200,
    "get_comments": 1_300,
    "get_item": 6_400,
    "get_item_relationships": 3_400,
    "get_project": 1_100,
    "health": 1_300,
    "import_remote": 2_600,
    "item_history": 1_900,
    "link_record": 1_000,
    "list_links": 2_300,
    "list_projects": 1_900,
    "list_tags": 1_700,
    "manage_dependency": 1_200,
    "manage_link": 1_100,
    "manage_project": 1_600,
    "manage_tag": 1_300,
    "recent_activity": 1_500,
    "record_types": 700,
    "review": 3_700,
    "sources": 1_000,
    "stats": 1_500,
    "summarize": 1_900,
    "sync": 1_800,
    "today": 3_800,
    "update_item": 5_900,
    "write_record": 1_300,
}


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
    assert _size(tools) <= LISTING_MAX_CHARS


async def test_each_tool_stays_within_its_own_budget() -> None:
    tools = await _listed_tools()
    over = {
        t["name"]: _size(t)
        for t in tools
        if _size(t) > TOOL_MAX_CHARS.get(t["name"], NEW_TOOL_MAX_CHARS)
    }
    assert not over, f"tools over their listing budget (chars): {over}"


async def test_each_record_tool_entry_is_small() -> None:
    tools = await _listed_tools()
    record_tools = [t for t in tools if t["name"] in RECORD_TOOLS]
    assert all(_size(t) <= RECORD_TOOL_MAX_CHARS for t in record_tools)
