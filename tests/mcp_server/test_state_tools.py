"""Wire-level coverage for dual-exposed state tools (mark_done, snooze)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.core.errors import ToolError
from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


def _fixed_clock() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


async def test_mark_done() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    task = await add_item_via_service(svc, title="t", is_task=True)
    done = await mcp_call(server, "update_item", item_id=task["id"], done=True)
    assert done["done"] is True


async def test_mark_done_on_note_raises() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    note = await add_item_via_service(svc, title="note", is_task=False)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item", item_id=note["id"], done=True)
    assert ctx.value.code == "validation"


async def test_mark_done_blocked() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="a", is_task=True)
    b = await add_item_via_service(svc, title="b", is_task=True)
    await mcp_call(
        server, "manage_dependency", action="add", blocker_id=a["id"], blocked_id=b["id"]
    )
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item", item_id=b["id"], done=True)
    assert ctx.value.code == "blocked_by_dependencies"


async def test_snooze_iso() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    task = await add_item_via_service(svc, title="t", is_task=True)
    out = await mcp_call(
        server, "update_item", item_id=task["id"], snoozed_until="2026-05-18T09:00:00+00:00"
    )
    assert out["snoozed_until"].startswith("2026-05-18")


async def test_set_due_clear() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    task = await add_item_via_service(svc, title="t", is_task=True)
    due = await mcp_call(server, "update_item", item_id=task["id"], due="2026-05-20T09:00:00+00:00")
    assert due["due_at"] is not None
    cleared = await mcp_call(server, "update_item", item_id=task["id"], due="")
    assert cleared["due_at"] is None


def test_tool_error_lives_in_core_errors() -> None:
    """ToolError now lives in core.errors as the canonical {code, message, details} shape."""
    assert issubclass(ToolError, Exception)
