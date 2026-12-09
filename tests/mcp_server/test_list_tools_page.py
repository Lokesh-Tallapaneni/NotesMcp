"""Every MCP tool that answers a list pages the same way (R3 of claudedocs/api-v2-plan.md)."""

from __future__ import annotations

from typing import Any

import pytest

from tests.mcp_server._helpers import make_server, make_service, mcp_call

PAGE = {"items", "next_cursor", "limit", "total"}
# One bounded page: the answer has the page fields but takes no cursor.
CAPPED = {"list_comments", "list_project_people"}
# Consumption queues and capped groups: what is read is gone or grouped, so they say ``truncated``.
# A small fixed set under its own key: one card per provider, one project's record types.
BOUNDED = {"list_sources", "list_record_types"}
NOT_PAGED = {"receive_messages", "drain_messages", "get_today", "get_review", "get_agent_context"}


async def _tools() -> dict[str, dict[str, Any]]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    return {t["name"]: t for t in resp["result"]["tools"]}


def _inputs(tool: dict[str, Any]) -> set[str]:
    return set(tool.get("inputSchema", {}).get("properties", {}))


def _outputs(tool: dict[str, Any]) -> set[str]:
    return set((tool.get("outputSchema") or {}).get("properties", {}))


async def test_every_list_and_find_tool_declares_limit_and_returns_next_cursor() -> None:
    tools = await _tools()
    named = [
        name
        for name in tools
        if name.startswith(("list_", "find_")) and name not in BOUNDED | CAPPED
    ]
    assert named
    wrong = {
        name: (sorted(_inputs(tools[name]) & {"limit", "cursor"}), sorted(_outputs(tools[name])))
        for name in named
        if not ({"limit", "cursor"} <= _inputs(tools[name]) and _outputs(tools[name]) >= PAGE)
    }
    assert wrong == {}


async def test_every_tool_with_a_list_answer_pages_by_cursor() -> None:
    wrong = []
    for name, tool in (await _tools()).items():
        out = _outputs(tool)
        if "items" not in out or name in NOT_PAGED:
            continue
        if not out >= PAGE:
            wrong.append(f"{name} answers {sorted(out)}")
        elif name not in CAPPED and not {"limit", "cursor"} <= _inputs(tool):
            wrong.append(f"{name} takes {sorted(_inputs(tool))}")
    assert wrong == []


async def test_no_tool_pages_by_offset() -> None:
    wrong = {
        name: sorted((_inputs(tool) | _outputs(tool)) & {"offset", "next_offset"})
        for name, tool in (await _tools()).items()
        if (_inputs(tool) | _outputs(tool)) & {"offset", "next_offset"}
    }
    assert wrong == {}


@pytest.mark.parametrize("tool", ["list_tags", "list_projects", "find_items"])
async def test_a_list_tool_walks_to_the_end_with_the_cursor(tool: str) -> None:
    svc = await make_service()
    server = await make_server(svc)
    for n in range(3):
        await mcp_call(server, "create_item", title=f"t{n}", tags=[f"tag{n}"])
        await mcp_call(server, "create_project", name=f"P{n}")
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):
        args: dict[str, Any] = {"limit": 1, **({"cursor": cursor} if cursor else {})}
        page = await mcp_call(server, tool, **args)
        assert page["limit"] == 1 and len(page["items"]) <= 1
        seen += [str(row.get("id") or row.get("name")) for row in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert cursor is None and len(seen) == len(set(seen)) == 3
