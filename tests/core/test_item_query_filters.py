"""ItemQuery maps to the cache in one place; a new field must be added there."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime

from notesmcp.cache._item_where import item_where
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.models import ItemQuery


def test_every_item_query_field_is_mapped_to_a_cache_argument() -> None:
    mapped = set(ItemQuery().row_filters())
    fields = {f.name for f in dataclasses.fields(ItemQuery)}
    assert fields == mapped, (
        f"unmapped fields: {fields - mapped}; stale mappings: {mapped - fields}"
    )


def test_every_mapped_argument_is_accepted_by_find_item_rows() -> None:
    # find_item_rows takes paging and order itself and passes every filter to item_where.
    accepted = set(inspect.signature(UnifiedCache.find_item_rows).parameters)
    accepted |= set(inspect.signature(item_where).parameters)
    assert set(ItemQuery().row_filters()) <= accepted


def test_values_pass_through_unchanged() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    q = ItemQuery(is_task=True, due_before=now, no_project=True, limit=5, offset=2, has_due=False)
    mapped = q.row_filters()
    assert mapped["is_task"] is True and mapped["due_before"] == now
    assert (mapped["no_project"], mapped["limit"], mapped["offset"], mapped["has_due"]) == (
        True,
        5,
        2,
        False,
    )
    assert mapped["tag_ids"] is None


async def test_find_items_uses_the_mapping_end_to_end() -> None:
    from tests.mcp_server._helpers import add_item_via_service, make_service

    svc = await make_service()
    await add_item_via_service(svc, title="task", is_task=True)
    await add_item_via_service(svc, title="note", is_task=False)
    tasks = await svc.find_items(ItemQuery(is_task=True))
    assert [i.title for i in tasks] == ["task"]
    assert [i.title for i in await svc.find_items(ItemQuery(has_due=True))] == []


async def test_find_items_applies_the_named_search_filters() -> None:
    from tests.mcp_server._helpers import add_item_via_service, make_service

    svc = await make_service()
    await add_item_via_service(svc, title="alpha", is_task=True)
    await add_item_via_service(svc, title="beta", is_task=True)
    assert len(await svc.find_items(ItemQuery(no_due=True))) == 2
    assert await svc.find_items(ItemQuery(project_name="Nope")) == []
    assert await svc.find_items(ItemQuery(blocked=True)) == []


def test_merge_combines_filters_and_keeps_paging_from_self() -> None:
    a = ItemQuery(is_task=True, tags=("x",), limit=7)
    b = ItemQuery(done=False, tags=("y", "x"), limit=99)
    merged = a.merge(b)
    assert merged.is_task is True and merged.done is False
    assert merged.tags == ("x", "y") and merged.limit == 7


def test_merge_with_nothing_returns_the_same_query() -> None:
    q = ItemQuery(is_task=True)
    assert q.merge(None) is q
