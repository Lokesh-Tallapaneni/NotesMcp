"""Wire-level coverage for read-side query tools.

Stage 3a moved ``find_items``, ``search``, ``today``, ``inbox``,
``review``, and ``get_item`` into the operation registry. Tests now go
through the MCP wire so they exercise the same path real clients use.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest_asyncio

from tests.mcp_server._helpers import (
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


def _fixed_clock() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def server_and_service():  # type: ignore[no-untyped-def]
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    return server, svc


async def test_find_items_returns_shape(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    await add_item_via_service(svc, title="a")
    await add_item_via_service(svc, title="b")
    result = await mcp_call(server, "find_items", limit=10)
    assert "items" in result
    assert result["next_cursor"] is None and result["limit"] == 10
    assert len(result["items"]) == 2


async def test_get_item_expanded() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    p = await mcp_call(server, "manage_project", action="create", name="Work")
    item = await add_item_via_service(svc, title="x", project_id=p["id"], tags=["foo"])
    view = await mcp_call(server, "get_item", item_id=item["id"])
    assert view["project_name"] == "Work"
    assert view["tag_names"] == ["foo"]


async def test_search(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    await add_item_via_service(svc, title="apple")
    await add_item_via_service(svc, title="banana")
    out = await mcp_call(server, "find_items", text="apple")
    assert len(out["items"]) == 1


async def test_today_shape(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _svc = server_and_service
    out = await mcp_call(server, "today")
    assert {"overdue", "due_today", "snoozed_waking_today", "recently_done"} <= set(out)


async def test_inbox(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    await add_item_via_service(svc, title="orphan")
    # inbox is HTTP-only now; find_items with no project filter is the agent path.
    out = await mcp_call(server, "find_items")
    assert any(i["title"] == "orphan" for i in out["items"])


async def test_review_shape(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _svc = server_and_service
    out = await mcp_call(server, "review", since="2026-05-10T00:00:00+00:00")
    assert {"created", "completed", "still_open", "stale"} <= set(out)
