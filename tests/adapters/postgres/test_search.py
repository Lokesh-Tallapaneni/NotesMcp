from datetime import UTC, datetime
from typing import Any

from notesmcp.adapters.postgres.adapter import PostgresAdapter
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
        source="local",
    )
    base.update(kw)
    return Item(**base)


async def test_search_title(adapter: PostgresAdapter) -> None:
    await adapter.create_item(_item(title="buy groceries"))
    assert len(await adapter.search("groceries")) == 1


async def test_search_body(adapter: PostgresAdapter) -> None:
    await adapter.create_item(_item(title="t", body="quarterly review notes"))
    assert len(await adapter.search("quarterly")) == 1


async def test_search_excludes_archived(adapter: PostgresAdapter) -> None:
    await adapter.create_item(_item(title="hidden", archived=True))
    assert await adapter.search("hidden") == []


async def test_search_title_ranks_above_body(adapter: PostgresAdapter) -> None:
    body_match = _item(title="x", body="apple")
    title_match = _item(title="apple")
    await adapter.create_item(body_match)
    await adapter.create_item(title_match)
    results = await adapter.search("apple")
    assert results[0].id == title_match.id


async def test_search_stems_words(adapter: PostgresAdapter) -> None:
    await adapter.create_item(_item(title="running shoes"))
    assert len(await adapter.search("run")) == 1
