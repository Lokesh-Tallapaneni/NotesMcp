from datetime import UTC, datetime

import pytest

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def tools() -> Tools:
    return build_tools(
        ItemService(
            adapter=FakeAdapter(),
            clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC),
        )
    )


def test_mark_done(tools: Tools) -> None:
    task = tools.add_item(title="t", is_task=True)
    done = tools.mark_done(item_id=task["id"])
    assert done["done"] is True


def test_mark_done_on_note_raises(tools: Tools) -> None:
    note = tools.add_item(title="note", is_task=False)
    with pytest.raises(ToolError) as ctx:
        tools.mark_done(item_id=note["id"])
    assert ctx.value.code == "validation"


def test_mark_done_blocked(tools: Tools) -> None:
    a = tools.add_item(title="a", is_task=True)
    b = tools.add_item(title="b", is_task=True)
    tools.add_dependency(blocker_id=a["id"], blocked_id=b["id"])
    with pytest.raises(ToolError) as ctx:
        tools.mark_done(item_id=b["id"])
    assert ctx.value.code == "blocked_by_dependencies"


def test_snooze_iso(tools: Tools) -> None:
    task = tools.add_item(title="t", is_task=True)
    out = tools.snooze(item_id=task["id"], until="2026-05-18T09:00:00+00:00")
    assert out["snoozed_until"].startswith("2026-05-18")


def test_set_due_clear(tools: Tools) -> None:
    task = tools.add_item(title="t", is_task=True)
    tools.set_due(item_id=task["id"], due="2026-05-20T09:00:00+00:00")
    cleared = tools.set_due(item_id=task["id"], due=None)
    assert cleared["due_at"] is None
