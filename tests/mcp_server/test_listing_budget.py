"""The MCP tool listing stays inside a size budget, so new tools do not bloat every session.

Sizes are characters of compact JSON (``scripts/tool_listing_report.py`` prints them per tool).
"""

from __future__ import annotations

import json
from typing import Any

from tests.mcp_server._helpers import make_server, make_service

LISTING_MAX_CHARS = 89_500
RECORD_TOOLS = {"record_types", "find_records", "write_record", "link_record"}
RECORD_TOOL_MAX_CHARS = 3_500
NEW_TOOL_MAX_CHARS = 3_000

# Ceiling per tool: its measured size plus about 5%; unlisted tools get NEW_TOOL_MAX_CHARS.
# find_items, find_records, write_record and list_links grew when their response models were typed;
# bulk_apply grew by 334 when its query took the find_items filters it lacked.
TOOL_MAX_CHARS = {
    "add_comment": 1_100,
    "add_item": 3_300,
    "agent_ack": 1_200,
    "agent_broadcast": 800,
    "agent_context": 5_800,
    "agent_drain_inbox": 1_500,
    "agent_list_agents": 1_300,
    "agent_list_messages": 1_700,
    "agent_recv": 1_800,
    "agent_register": 1_600,
    "agent_send": 1_300,
    "agent_whoami": 1_000,
    "bulk_apply": 4_534,
    "duplicate": 2_600,
    "find_items": 8_100,
    "find_records": 2_600,
    "get_comments": 1_200,
    "get_item": 6_400,
    "get_item_relationships": 3_200,
    "get_project": 1_100,
    "health": 1_200,
    "import_remote": 2_600,
    "item_history": 1_800,
    "link_record": 1_000,
    "list_links": 2_050,
    "list_projects": 1_700,
    "list_tags": 1_300,
    "manage_dependency": 1_000,
    "manage_link": 800,
    "manage_project": 1_300,
    "manage_tag": 1_200,
    "recent_activity": 1_400,
    "record_types": 700,
    "review": 3_400,
    "sources": 700,
    "stats": 1_500,
    "summarize": 1_600,
    "sync": 1_500,
    "today": 3_600,
    "update_item": 5_000,
    "write_record": 1_800,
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
