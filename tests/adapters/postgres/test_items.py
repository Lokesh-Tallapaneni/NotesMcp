from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter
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
        source="local",
    )
    base.update(overrides)
    return Item(**base)


async def test_create_then_get(adapter: PostgresAdapter) -> None:
    item = _item(title="hello", body="world")
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched == item


async def test_get_missing_raises_not_found(adapter: PostgresAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(new_item_id())


async def test_create_duplicate_raises_conflict(adapter: PostgresAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_update_item(adapter: PostgresAdapter) -> None:
    item = _item(title="orig")
    await adapter.create_item(item)
    await adapter.update_item(replace(item, title="new"))
    assert (await adapter.get_item(item.id)).title == "new"


async def test_archive_item(adapter: PostgresAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    await adapter.archive_item(item.id)
    assert (await adapter.get_item(item.id)).archived is True


async def test_find_items_filters(adapter: PostgresAdapter) -> None:
    live = _item()
    archived = _item(archived=True)
    soon = _item(due_at=_now() + timedelta(hours=1))
    later = _item(due_at=_now() + timedelta(days=5))
    for it in (live, archived, soon, later):
        await adapter.create_item(it)
    ids_default = {i.id for i in await adapter.find_items(ItemQuery())}
    assert archived.id not in ids_default
    ids_due_window = {
        i.id for i in await adapter.find_items(ItemQuery(due_before=_now() + timedelta(days=1)))
    }
    assert soon.id in ids_due_window
    assert later.id not in ids_due_window
