"""MCP wire-level tests for the agent_context tool — shape + serialization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.mcp_server._helpers import list_tool_names, make_server, make_service, mcp_call

_EXPECTED_KEYS = {
    "generated_at",
    "overdue",
    "due_today",
    "planned_today",
    "snoozed_waking_today",
    "recently_done",
    "inbox",
    "assigned_to_me",
    "stale",
    "sources",
    "counts",
    "truncated",
    "totals",
    "next_cursor",
    "partial",
    "limits",
}


async def test_agent_context_returns_dict_shape() -> None:
    svc = await make_service()
    server = await make_server(svc)
    payload = await mcp_call(server, "get_agent_context")
    assert set(payload.keys()) == _EXPECTED_KEYS
    assert isinstance(payload["overdue"], list)
    assert isinstance(payload["counts"], dict)
    assert isinstance(payload["generated_at"], str)


async def test_agent_context_items_serialize() -> None:
    """Items must come back as JSON-ready dicts, not raw dataclasses."""
    svc = await make_service()
    yesterday = datetime.now(UTC) - timedelta(days=1)
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="overdue-item",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=yesterday,
    )
    server = await make_server(svc)
    payload = await mcp_call(server, "get_agent_context")
    assert len(payload["overdue"]) == 1
    first = payload["overdue"][0]
    assert isinstance(first, dict)
    assert first["title"] == "overdue-item"
    assert isinstance(first["due_at"], str)


async def test_the_briefing_is_the_one_entry_point_for_todays_work() -> None:
    server = await make_server(await make_service())
    names = await list_tool_names(server)
    assert "get_agent_context" in names and "get_today" not in names
