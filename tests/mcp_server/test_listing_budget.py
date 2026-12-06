"""The MCP tool listing stays inside a size budget, so new tools do not bloat every session.

Sizes are characters of compact JSON (``scripts/tool_listing_report.py`` prints them per tool).
"""

from __future__ import annotations

import json
from typing import Any

from tests.mcp_server._helpers import make_server, make_service

LISTING_MAX_CHARS = 76_500
RECORD_TOOLS = {"record_types", "find_records", "write_record", "link_record"}
RECORD_TOOL_MAX_CHARS = 3_500
NEW_TOOL_MAX_CHARS = 3_000

# Ceiling per tool: its measured size plus about 5%, rounded up to 50; unlisted tools get
# NEW_TOOL_MAX_CHARS. Re-measured when generated schema titles were dropped (-12,000 chars), and
# for the idempotency_key and expected_updated_at arguments API v2 added to five tools, and for
# the paging fields (next_cursor, limit, total) four list tools gained in API v2.
TOOL_MAX_CHARS = {
    "add_comment": 1_050,
    "add_item": 2_850,
    "agent_ack": 1_050,
    "agent_broadcast": 900,
    "agent_context": 4_700,
    "agent_drain_inbox": 1_350,
    "agent_list_agents": 1_400,
    "agent_list_messages": 1_600,
    "agent_recv": 1_650,
    "agent_register": 1_350,
    "agent_send": 1_300,
    "agent_whoami": 850,
    "bulk_apply": 3_900,
    "duplicate": 2_300,
    "find_items": 7_050,
    "find_records": 2_400,
    "get_comments": 1_250,
    "get_item": 5_200,
    "get_item_relationships": 2_650,
    "get_project": 950,
    "health": 1_050,
    "import_remote": 2_150,
    "item_history": 1_800,
    "link_record": 1_000,
    "list_links": 1_750,
    "list_projects": 1_500,
    "list_tags": 1_150,
    "manage_dependency": 1_000,
    "manage_link": 800,
    "manage_project": 1_450,
    "manage_tag": 1_050,
    "recent_activity": 1_200,
    "record_types": 650,
    "review": 2_900,
    "sources": 650,
    "stats": 1_300,
    "summarize": 1_500,
    "sync": 1_400,
    "today": 2_950,
    "update_item": 4_500,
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
