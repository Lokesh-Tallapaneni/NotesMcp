"""E10 (design E10): a source card counts the items in the cache, connected or not."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from tests.web.conftest import _build_aggregator


async def test_s01_local_card_counts_cached_items() -> None:
    agg: AggregatorService = await _build_aggregator()
    await agg.add_item(title="One", is_task=True)
    await agg.add_item(title="Two", is_task=False)
    cards = {c.name: c for c in await agg.list_sources()}
    assert cards["local"].items_total == 2


async def test_s02_archived_items_are_not_counted() -> None:
    agg = await _build_aggregator()
    item = await agg.add_item(title="Gone", is_task=True)
    await agg.archive_item(item.id)
    cards = {c.name: c for c in await agg.list_sources()}
    assert cards["local"].items_total == 0
