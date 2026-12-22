"""A change-log window starts at the same instant whatever offset its edge is written in."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

# Kolkata: the edge's text is hours ahead of the UTC rows it is compared with.
KOLKATA = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    await c.record_item_change(
        item_id="i1",
        op="update_item",
        actor_prefix="nmcp_agent",
        actor_label="Agent",
        request_id=None,
        by_agent=True,
    )
    yield c
    await c.close()


def _a_minute_ago_in_kolkata() -> datetime:
    return (datetime.now(UTC) - timedelta(minutes=1)).astimezone(KOLKATA)


async def test_a_change_after_the_edge_is_listed(cache: UnifiedCache) -> None:
    listed = await cache.list_changes(since=_a_minute_ago_in_kolkata())
    assert [c["item_id"] for c in listed] == ["i1"]


async def test_a_change_after_the_edge_is_counted(cache: UnifiedCache) -> None:
    since = _a_minute_ago_in_kolkata()
    assert await cache.list_changes_by_actor_since(since) == {"nmcp_agent": 1}
    assert sum((await cache.count_changes_by_who_since(since)).values()) == 1
