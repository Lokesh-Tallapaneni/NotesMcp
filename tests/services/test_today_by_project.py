"""Today's open work by project names each project's id, so a row can open that project."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services import today
from tests.services.test_local_day import _aggregator, _Clock

NOON = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    built = await _aggregator("UTC", _Clock(NOON))
    yield built
    await built.cache.close()


async def test_each_project_row_carries_its_id_and_no_project_carries_none(
    agg: AggregatorService,
) -> None:
    home = await agg.create_project("Home")
    await agg.add_item(title="Fix the tap", is_task=True, project_id=home.id)
    await agg.add_item(title="Loose end", is_task=True)
    rows = {r["project"]: r for r in (await today.today_view(agg))["by_project"]}
    assert rows["Home"]["project_id"] == str(home.id)
    assert rows["No project"]["project_id"] is None
