from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item, ItemQuery


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(**overrides: Any) -> Item:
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
    base.update(overrides)
    return Item(**base)


@pytest.fixture
def adapter(tmp_path: Path):
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    a.open()
    a.migrate()
    yield a
    a.close()


def test_create_then_get(adapter: SQLiteAdapter) -> None:
    item = _item(title="hello", body="world")
    adapter.create_item(item)
    fetched = adapter.get_item(item.id)
    assert fetched == item


def test_get_missing_raises_not_found(adapter: SQLiteAdapter) -> None:
    with pytest.raises(NotFoundError):
        adapter.get_item(new_item_id())


def test_create_duplicate_raises_conflict(adapter: SQLiteAdapter) -> None:
    item = _item()
    adapter.create_item(item)
    with pytest.raises(ConflictError):
        adapter.create_item(item)


def test_update_item(adapter: SQLiteAdapter) -> None:
    item = _item(title="orig")
    adapter.create_item(item)
    from dataclasses import replace

    updated = replace(item, title="new")
    adapter.update_item(updated)
    assert adapter.get_item(item.id).title == "new"


def test_archive_item(adapter: SQLiteAdapter) -> None:
    item = _item()
    adapter.create_item(item)
    adapter.archive_item(item.id)
    assert adapter.get_item(item.id).archived is True


def test_find_items_excludes_archived_by_default(adapter: SQLiteAdapter) -> None:
    live = _item()
    archived = _item(archived=True)
    adapter.create_item(live)
    adapter.create_item(archived)
    results = adapter.find_items(ItemQuery())
    ids = {i.id for i in results}
    assert live.id in ids
    assert archived.id not in ids


def test_find_items_filters_by_due(adapter: SQLiteAdapter) -> None:
    now = _now()
    soon = _item(due_at=now + timedelta(hours=1))
    later = _item(due_at=now + timedelta(days=5))
    adapter.create_item(soon)
    adapter.create_item(later)
    results = adapter.find_items(ItemQuery(due_before=now + timedelta(days=1)))
    ids = {i.id for i in results}
    assert soon.id in ids
    assert later.id not in ids


def test_find_items_excludes_snoozed_by_default(adapter: SQLiteAdapter) -> None:
    future_snooze = _item(snoozed_until=_now() + timedelta(days=1))
    adapter.create_item(future_snooze)
    assert future_snooze not in adapter.find_items(ItemQuery())
    assert future_snooze in adapter.find_items(ItemQuery(include_snoozed=True))
