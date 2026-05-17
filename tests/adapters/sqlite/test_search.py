from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest_asyncio

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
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


async def test_search_title(adapter: SQLiteAdapter) -> None:
    await adapter.create_item(_item(title="buy groceries"))
    results = await adapter.search("groceries")
    assert len(results) == 1


async def test_search_body(adapter: SQLiteAdapter) -> None:
    await adapter.create_item(_item(title="t", body="quarterly review notes"))
    assert len(await adapter.search("quarterly")) == 1


async def test_search_excludes_archived(adapter: SQLiteAdapter) -> None:
    await adapter.create_item(_item(title="hidden", archived=True))
    assert await adapter.search("hidden") == []


async def test_search_reflects_updates(adapter: SQLiteAdapter) -> None:
    it = _item(title="alpha")
    await adapter.create_item(it)
    updated = replace(it, title="beta", updated_at=_now())
    await adapter.update_item(updated)
    assert await adapter.search("alpha") == []
    assert len(await adapter.search("beta")) == 1
