from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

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


@pytest_asyncio.fixture
async def adapter(tmp_path: Path) -> AsyncIterator[SQLiteAdapter]:
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    await a.open()
    await a.migrate()
    yield a
    await a.close()


async def test_get_or_create_tag_idempotent(adapter: SQLiteAdapter) -> None:
    t1 = await adapter.get_or_create_tag("work")
    t2 = await adapter.get_or_create_tag("work")
    assert t1.id == t2.id


async def test_list_tags_sorted(adapter: SQLiteAdapter) -> None:
    await adapter.get_or_create_tag("zebra")
    await adapter.get_or_create_tag("apple")
    names = [t.name for t in await adapter.list_tags()]
    assert names == ["apple", "zebra"]


async def test_dependency_cycle_rejected(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.add_dependency(blocker=a.id, blocked=b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(blocker=b.id, blocked=a.id)


async def test_self_dependency_rejected(adapter: SQLiteAdapter) -> None:
    a = _item()
    await adapter.create_item(a)
    with pytest.raises(CycleError):
        await adapter.add_dependency(blocker=a.id, blocked=a.id)


async def test_list_blockers_and_blocked(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    c = _item()
    for it in (a, b, c):
        await adapter.create_item(it)
    await adapter.add_dependency(blocker=a.id, blocked=b.id)
    await adapter.add_dependency(blocker=a.id, blocked=c.id)
    assert sorted(await adapter.list_blocked_by_item(a.id)) == sorted([b.id, c.id])
    assert await adapter.list_blockers(b.id) == [a.id]


async def test_remove_dependency(adapter: SQLiteAdapter) -> None:
    a = _item()
    b = _item()
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.add_dependency(blocker=a.id, blocked=b.id)
    await adapter.remove_dependency(blocker=a.id, blocked=b.id)
    assert await adapter.list_blockers(b.id) == []
