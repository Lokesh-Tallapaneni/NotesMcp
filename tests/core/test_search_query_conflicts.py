"""Search refuses filters no item can satisfy and sources that are not enabled."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.search_query import parse_search_query
from tests.web.conftest import _build_aggregator


@pytest.mark.parametrize(
    "query",
    [
        "is:open is:done",
        "is:task is:note",
        "is:done is:stale",
        "done:yes is:open",
        "is:note is:stale",
    ],
)
def test_contradictory_flags_are_refused(query: str) -> None:
    with pytest.raises(ValidationError, match="cannot both hold"):
        parse_search_query(query)


@pytest.mark.parametrize("query", ["is:open is:stale", "is:task is:overdue", "is:done"])
def test_compatible_flags_still_parse(query: str) -> None:
    parse_search_query(query)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_an_unknown_source_is_refused_with_a_suggestion(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError, match="did you mean 'local'"):
        await agg.search("source:locl")


async def test_an_enabled_source_is_accepted(agg: AggregatorService) -> None:
    await agg.add_item(title="Hello")
    found = await agg.search("hello source:local")
    assert [i.title for i in found] == ["Hello"]
