from datetime import UTC, datetime
from typing import Any

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item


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
        created_at=datetime(2026, 5, 17, 12, 0, 30, 123456, tzinfo=UTC),
        updated_at=datetime(2026, 5, 17, 12, 0, 30, 123456, tzinfo=UTC),
        archived=False,
        source="local",
    )
    base.update(kw)
    return Item(**base)


async def test_microsecond_precision_preserved(adapter: PostgresAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched.created_at == item.created_at
    assert fetched.created_at.microsecond == 123456


async def test_bool_round_trip(adapter: PostgresAdapter) -> None:
    item = _item(is_task=True, done=True, archived=False)
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched.is_task is True
    assert fetched.done is True
    assert fetched.archived is False


async def test_timezone_preserved_round_trip(adapter: PostgresAdapter) -> None:
    """TIMESTAMPTZ stores UTC; psycopg3 returns aware datetimes."""
    item = _item(due_at=datetime(2026, 5, 20, 9, 0, tzinfo=UTC))
    await adapter.create_item(item)
    fetched = await adapter.get_item(item.id)
    assert fetched.due_at is not None
    assert fetched.due_at.tzinfo is not None
    # Compare via tz-aware equality (psycopg3 may return as UTC even if input was non-UTC)
    assert fetched.due_at == item.due_at
