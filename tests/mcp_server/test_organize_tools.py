import pytest

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import Tools, build_tools
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def tools() -> Tools:
    return build_tools(ItemService(adapter=FakeAdapter()))


def test_create_project_and_set_project(tools: Tools) -> None:
    p = tools.create_project(name="Work")
    item = tools.add_item(title="t")
    updated = tools.set_project(item_id=item["id"], project_id=p["id"])
    assert updated["project_id"] == p["id"]


def test_add_and_remove_tags(tools: Tools) -> None:
    item = tools.add_item(title="t")
    with_tags = tools.add_tags(item_id=item["id"], tags=["foo", "bar"])
    assert len(with_tags["tag_ids"]) == 2
    less = tools.remove_tags(item_id=item["id"], tags=["foo"])
    assert len(less["tag_ids"]) == 1


def test_rename_and_move_project(tools: Tools) -> None:
    p = tools.create_project(name="P")
    c = tools.create_project(name="C", parent_id=p["id"])
    renamed = tools.rename_project(project_id=c["id"], name="C2")
    assert renamed["name"] == "C2"
    moved = tools.move_project(project_id=c["id"], parent_id=None)
    assert moved["parent_id"] is None


def test_archive_project(tools: Tools) -> None:
    p = tools.create_project(name="P")
    assert tools.archive_project(project_id=p["id"]) == {"ok": True}


def test_list_projects(tools: Tools) -> None:
    tools.create_project(name="A")
    tools.create_project(name="B")
    out = tools.list_projects()
    assert {p["name"] for p in out["projects"]} == {"A", "B"}


def test_remove_dependency(tools: Tools) -> None:
    a = tools.add_item(title="a", is_task=True)
    b = tools.add_item(title="b", is_task=True)
    tools.add_dependency(blocker_id=a["id"], blocked_id=b["id"])
    result = tools.remove_dependency(blocker_id=a["id"], blocked_id=b["id"])
    assert result == {"ok": True}
