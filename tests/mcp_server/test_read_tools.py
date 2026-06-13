"""Read-tool coverage. `get_item` is dual-exposed; the rest stay on Tools."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest_asyncio

from notesmcp.mcp_server.tools import Tools, build_tools
from tests.mcp_server._helpers import (
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


def _fixed_clock() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def tools() -> Tools:
    svc = await make_service(clock=_fixed_clock)
    return build_tools(svc)


async def test_find_items_returns_shape(tools: Tools) -> None:
    await add_item_via_service(tools._svc, title="a")
    await add_item_via_service(tools._svc, title="b")
    result = await tools.find_items(limit=10)
    assert "items" in result
    assert "truncated" in result
    assert len(result["items"]) == 2


async def test_get_item_expanded() -> None:
    svc = await make_service(clock=_fixed_clock)
    server = await make_server(svc)
    tools = build_tools(svc)
    p = await tools.create_project(name="Work")
    item = await add_item_via_service(svc, title="x", project_id=p["id"], tags=["foo"])
    view = await mcp_call(server, "get_item", item_id=item["id"])
    assert view["project_name"] == "Work"
    assert view["tag_names"] == ["foo"]


async def test_search(tools: Tools) -> None:
    await add_item_via_service(tools._svc, title="apple")
    await add_item_via_service(tools._svc, title="banana")
    out = await tools.search(text="apple")
    assert len(out["items"]) == 1


async def test_today_shape(tools: Tools) -> None:
    out = await tools.today()
    assert {"overdue", "due_today", "snoozed_waking_today", "recently_done"} <= set(out)


async def test_inbox(tools: Tools) -> None:
    await add_item_via_service(tools._svc, title="orphan")
    out = await tools.inbox()
    assert len(out["items"]) == 1


async def test_review_shape(tools: Tools) -> None:
    out = await tools.review(since="2026-05-10T00:00:00+00:00")
    assert {"created", "completed", "still_open", "stale"} <= set(out)
