"""A tag write answers its own count without counting every tag (PERF-103)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services.insights import tag_counts
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_counting_one_tag_counts_only_that_tag(agg: AggregatorService) -> None:
    a, b = await agg.add_item(title="a"), await agg.add_item(title="b")
    await agg.add_tags(a.id, ["red", "blue"])
    await agg.add_tags(b.id, ["red"])
    red = next(t for t in await agg.list_tags() if t.name == "red")
    assert await tag_counts(agg, tag_ids=[str(red.id)]) == {str(red.id): 2}
    assert await tag_counts(agg, tag_ids=[]) == {}
    assert len(await tag_counts(agg)) == 2
