from datetime import UTC, datetime

import pytest_asyncio

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import Tools, build_tools
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def tools() -> Tools:
    return build_tools(
        ItemService(
            adapter=FakeAdapter(),
            clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC),
        )
    )


async def test_find_items_returns_shape(tools: Tools) -> None:
    await tools.add_item(title="a")
    await tools.add_item(title="b")
    result = await tools.find_items(limit=10)
    assert "items" in result
    assert "truncated" in result
    assert len(result["items"]) == 2


async def test_get_item_expanded(tools: Tools) -> None:
    p = await tools.create_project(name="Work")
    item = await tools.add_item(title="x", project_id=p["id"], tags=["foo"])
    view = await tools.get_item(item_id=item["id"])
    assert view["project_name"] == "Work"
    assert view["tag_names"] == ["foo"]


async def test_search(tools: Tools) -> None:
    await tools.add_item(title="apple")
    await tools.add_item(title="banana")
    out = await tools.search(text="apple")
    assert len(out["items"]) == 1


async def test_today_shape(tools: Tools) -> None:
    out = await tools.today()
    assert {"overdue", "due_today", "snoozed_waking_today", "recently_done"} <= set(out)


async def test_inbox(tools: Tools) -> None:
    await tools.add_item(title="orphan")
    out = await tools.inbox()
    assert len(out["items"]) == 1


async def test_review_shape(tools: Tools) -> None:
    out = await tools.review(since="2026-05-10T00:00:00+00:00")
    assert {"created", "completed", "still_open", "stale"} <= set(out)
