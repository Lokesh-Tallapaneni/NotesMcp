"""tasks/view counts every tab, the list's total and the done total in one pass over the rows."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services import tasks as tasks_service
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _counting_statements(agg: AggregatorService) -> list[str]:
    """Every SQL statement the cache runs that counts rows, from now on."""
    seen: list[str] = []
    real = agg.cache._db.query

    def query(sql: str, params: Any = ()) -> Any:
        if "COUNT(*) AS n" in sql or "SUM(CASE WHEN" in sql:
            seen.append(sql)
        return real(sql, params)

    agg.cache._db.query = query  # type: ignore[method-assign]
    return seen


async def test_the_counts_read_the_tasks_once(agg: AggregatorService) -> None:
    blocker = await agg.add_item(title="blocker", is_task=True)
    waiting = await agg.add_item(title="waits", is_task=True)
    await agg.add_dependency(blocker.id, waiting.id)
    done = await agg.add_item(title="done", is_task=True)
    await agg.mark_done(done.id)
    seen = _counting_statements(agg)
    view = await tasks_service.tasks_view(agg)
    assert len(seen) == 1, seen
    assert view["tab_counts"]["all"] == 2 and view["tab_counts"]["waiting"] == 1
    assert view["total"] == 2 and view["done_total"] == 1
