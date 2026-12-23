"""Search hits carry the same row as every other item read, the assignee included (S5-01)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from tests.aggregator.test_new_tag_race import _service


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    service = await _service()
    item = await service.add_item(title="Pay the electricity bill", is_task=True)
    await service.add_tags(item.id, ["bills"])
    await service.set_assignee(item.id, "Asha")
    yield service
    await service.close()


@pytest.mark.parametrize("query", ["electricity", "tag:bills"])  # ranked words, filters only
async def test_a_search_hit_has_its_assignee(svc: AggregatorService, query: str) -> None:
    (hit,) = await svc.search(query)
    assert hit.assignee == "Asha"
    (ranked,) = await svc.search_with_snippets(query)
    assert ranked.item.assignee == "Asha"
