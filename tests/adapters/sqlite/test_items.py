from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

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


@pytest_asyncio.fixture
async def adapter(tmp_path: Path) -> AsyncIterator[SQLiteAdapter]:
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    await a.open()
    await a.migrate()
    yield a
    await a.close()


async def test_create_then_get(adapter: SQLiteAdapter) -> None:
    item = _item(title="hello", body="world")
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched == item


async def test_get_missing_raises_not_found(adapter: SQLiteAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(new_item_id())


async def test_create_duplicate_raises_conflict(adapter: SQLiteAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_update_item(adapter: SQLiteAdapter) -> None:
    item = _item(title="orig")
    await adapter.create_item(item)
    updated = replace(item, title="new")
    await adapter.update_item(updated)
    assert (await adapter.get_item(item.id)).title == "new"


async def test_archive_item(adapter: SQLiteAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    await adapter.archive_item(item.id)
    assert (await adapter.get_item(item.id)).archived is True


async def test_find_items_excludes_archived_by_default(adapter: SQLiteAdapter) -> None:
    live = _item()
    archived = _item(archived=True)
    await adapter.create_item(live)
    await adapter.create_item(archived)
    results = await adapter.find_items(ItemQuery())
    ids = {i.id for i in results}
    assert live.id in ids
    assert archived.id not in ids


async def test_find_items_filters_by_due(adapter: SQLiteAdapter) -> None:
    now = _now()
    soon = _item(due_at=now + timedelta(hours=1))
    later = _item(due_at=now + timedelta(days=5))
    await adapter.create_item(soon)
    await adapter.create_item(later)
    results = await adapter.find_items(ItemQuery(due_before=now + timedelta(days=1)))
    ids = {i.id for i in results}
    assert soon.id in ids
    assert later.id not in ids


async def test_find_items_excludes_snoozed_by_default(adapter: SQLiteAdapter) -> None:
    # snooze must be in the future relative to real wall-clock, since the
    # adapter compares snoozed_until against datetime.now(UTC), not _now()
    future_snooze = _item(snoozed_until=datetime.now(UTC) + timedelta(days=365))
    await adapter.create_item(future_snooze)
    assert future_snooze not in await adapter.find_items(ItemQuery())
    assert future_snooze in await adapter.find_items(ItemQuery(include_snoozed=True))
