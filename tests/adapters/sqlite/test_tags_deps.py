from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.core.errors import CycleError
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(**kw: Any) -> Item:
    base: dict[str, Any] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(kw)
    return Item(**base)


@pytest.fixture
def adapter(tmp_path: Path):
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    a.open()
    a.migrate()
    yield a
    a.close()


def test_get_or_create_tag_idempotent(adapter: SQLiteAdapter) -> None:
    t1 = adapter.get_or_create_tag("work")
    t2 = adapter.get_or_create_tag("work")
    assert t1.id == t2.id


def test_list_tags_sorted(adapter: SQLiteAdapter) -> None:
    adapter.get_or_create_tag("zebra")
    adapter.get_or_create_tag("apple")
    names = [t.name for t in adapter.list_tags()]
    assert names == ["apple", "zebra"]


def test_dependency_cycle_rejected(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    adapter.create_item(a)
    adapter.create_item(b)
    adapter.add_dependency(blocker=a.id, blocked=b.id)
    with pytest.raises(CycleError):
        adapter.add_dependency(blocker=b.id, blocked=a.id)


def test_self_dependency_rejected(adapter: SQLiteAdapter) -> None:
    a = _item()
    adapter.create_item(a)
    with pytest.raises(CycleError):
        adapter.add_dependency(blocker=a.id, blocked=a.id)


def test_list_blockers_and_blocked(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    c = _item()
    for it in (a, b, c):
        adapter.create_item(it)
    adapter.add_dependency(blocker=a.id, blocked=b.id)
    adapter.add_dependency(blocker=a.id, blocked=c.id)
    assert sorted(adapter.list_blocked_by_item(a.id)) == sorted([b.id, c.id])
    assert adapter.list_blockers(b.id) == [a.id]


def test_remove_dependency(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    adapter.create_item(a)
    adapter.create_item(b)
    adapter.add_dependency(blocker=a.id, blocked=b.id)
    adapter.remove_dependency(blocker=a.id, blocked=b.id)
    assert adapter.list_blockers(b.id) == []
