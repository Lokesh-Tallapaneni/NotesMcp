"""update_item is the one tool for changing an item: completion and snooze are fields of it."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from veloce.contrib.mcp.server import MCPServer

from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


def _fixed_clock() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


async def _raw(server: MCPServer, tool: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    resp = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result = resp["result"]
    return bool(result.get("isError")), json.loads(result["content"][0]["text"])


async def _task(*, moving_clock: bool = False) -> tuple[MCPServer, Any, dict[str, Any]]:
    """A server with one task; a frozen clock unless the test needs edits to change updated_at."""
    svc = await make_service() if moving_clock else await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    return server, svc, await mcp_call(server, "create_item", title="t", is_task=True)


async def test_done_true_completes_and_done_false_reopens() -> None:
    server, _, task = await _task()
    done = await mcp_call(server, "update_item", item_id=task["id"], done=True)
    assert done["done"] is True
    reopened = await mcp_call(server, "update_item", item_id=task["id"], done=False)
    assert reopened["done"] is False


async def test_done_on_a_note_is_refused_and_no_other_field_changes() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    note = await add_item_via_service(svc, title="note", is_task=False)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item", item_id=note["id"], done=True, title="renamed")
    assert ctx.value.code == "validation"
    assert "turn it into a task" in str(ctx.value)
    assert (await mcp_call(server, "get_item", item_id=note["id"]))["item"]["title"] == "note"


async def test_done_is_blocked_by_open_blockers_unless_forced() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="a", is_task=True)
    b = await add_item_via_service(svc, title="b", is_task=True)
    await mcp_call(
        server, "create_link", from_item_id=a["id"], to_item_id=b["id"], link_type="blocks"
    )
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item", item_id=b["id"], done=True)
    assert ctx.value.code == "blocked_by_dependencies"
    forced = await mcp_call(server, "update_item", item_id=b["id"], done=True, force=True)
    assert forced["done"] is True


async def test_done_and_other_fields_apply_together() -> None:
    server, _, task = await _task()
    out = await mcp_call(
        server, "update_item", item_id=task["id"], done=True, title="finished", add_tags=["x"]
    )
    assert out["done"] is True
    assert out["title"] == "finished"


async def test_snoozed_until_snoozes_and_an_empty_value_clears() -> None:
    server, _, task = await _task()
    snoozed = await mcp_call(
        server, "update_item", item_id=task["id"], snoozed_until="2026-05-18T09:00:00+00:00"
    )
    assert snoozed["snoozed_until"].startswith("2026-05-18")
    cleared = await mcp_call(server, "update_item", item_id=task["id"], snoozed_until=None)
    assert cleared["snoozed_until"] is None


async def test_a_snooze_in_the_past_is_refused_and_no_other_field_changes() -> None:
    server, _, task = await _task()
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(
            server, "update_item", item_id=task["id"], title="renamed", snoozed_until="2026-05-01"
        )
    assert ctx.value.code == "validation"
    assert "must be in the future" in str(ctx.value)
    assert (await mcp_call(server, "get_item", item_id=task["id"]))["item"]["title"] == "t"


@pytest.mark.parametrize(
    "fields",
    [
        {"done": True},
        {"done": False},
        {"snoozed_until": "2099-01-01"},
        {"snoozed_until": None},
        {"archived": True},
        {"archived": False},
    ],
    ids=["done", "undone", "snooze", "unsnooze", "archive", "restore"],
)
async def test_a_stale_state_edit_is_a_409_with_the_current_value(fields: dict[str, Any]) -> None:
    server, _, task = await _task(moving_clock=True)
    old = task["updated_at"]
    edited = await mcp_call(server, "update_item", item_id=task["id"], title="t2")
    is_error, payload = await _raw(
        server, "update_item", item_id=task["id"], expected_updated_at=old, **fields
    )
    assert is_error and payload["code"] == "stale_write"
    assert payload["details"]["current_updated_at"] == edited["updated_at"]


@pytest.mark.parametrize(
    "tool",
    [
        "complete_item",
        "snooze",
        "unsnooze",
        "archive_item",
        "restore_item",
        "link_items",
        "unlink_items",
    ],
)
async def test_the_single_purpose_state_tools_are_gone(tool: str) -> None:
    server = await make_server(await make_service(clock=_fixed_clock))
    resp = await server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in resp["result"]["tools"]}
    assert "update_item" in names
    assert tool not in names


async def test_archived_true_archives_and_false_restores() -> None:
    server, _, task = await _task()
    archived = await mcp_call(server, "update_item", item_id=task["id"], archived=True)
    assert archived["archived"] is True
    restored = await mcp_call(server, "update_item", item_id=task["id"], archived=False)
    assert restored["archived"] is False


async def test_an_archive_and_another_field_apply_together() -> None:
    server, _, task = await _task()
    out = await mcp_call(server, "update_item", item_id=task["id"], archived=True, title="gone")
    assert out["archived"] is True and out["title"] == "gone"


async def test_links_have_one_create_and_one_delete_tool() -> None:
    server = await make_server(await make_service(clock=_fixed_clock))
    resp = await server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in resp["result"]["tools"]}
    assert {"create_link", "delete_link"} <= names
    assert not {n for n in names if n.startswith("manage_")}
