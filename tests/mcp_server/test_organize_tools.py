import pytest_asyncio

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import Tools, build_tools
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def tools() -> Tools:
    return build_tools(ItemService(adapter=FakeAdapter()))


async def test_create_project_and_set_project(tools: Tools) -> None:
    p = await tools.create_project(name="Work")
    item = await tools.add_item(title="t")
    updated = await tools.set_project(item_id=item["id"], project_id=p["id"])
    assert updated["project_id"] == p["id"]


async def test_add_and_remove_tags(tools: Tools) -> None:
    item = await tools.add_item(title="t")
    with_tags = await tools.add_tags(item_id=item["id"], tags=["foo", "bar"])
    assert len(with_tags["tag_ids"]) == 2
    less = await tools.remove_tags(item_id=item["id"], tags=["foo"])
    assert len(less["tag_ids"]) == 1


async def test_rename_and_move_project(tools: Tools) -> None:
    p = await tools.create_project(name="P")
    c = await tools.create_project(name="C", parent_id=p["id"])
    renamed = await tools.rename_project(project_id=c["id"], name="C2")
    assert renamed["name"] == "C2"
    moved = await tools.move_project(project_id=c["id"], parent_id=None)
    assert moved["parent_id"] is None


async def test_archive_project(tools: Tools) -> None:
    p = await tools.create_project(name="P")
    assert await tools.archive_project(project_id=p["id"]) == {"ok": True}


async def test_list_projects(tools: Tools) -> None:
    await tools.create_project(name="A")
    await tools.create_project(name="B")
    out = await tools.list_projects()
    assert {p["name"] for p in out["projects"]} == {"A", "B"}


async def test_remove_dependency(tools: Tools) -> None:
    a = await tools.add_item(title="a", is_task=True)
    b = await tools.add_item(title="b", is_task=True)
    await tools.add_dependency(blocker_id=a["id"], blocked_id=b["id"])
    result = await tools.remove_dependency(blocker_id=a["id"], blocked_id=b["id"])
    assert result == {"ok": True}
