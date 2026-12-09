"""Every Insights figure counts the same items, so the tiles add up (E-B6)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_total_open_done_sources_and_projects_agree(agg: AggregatorService) -> None:
    kept = await agg.create_project("Kept")
    shelved = await agg.create_project("Shelved")
    await agg.add_item(title="open task", is_task=True, project_id=kept.id)
    done = await agg.add_item(title="done task", is_task=True)
    await agg.mark_done(done.id)
    await agg.add_item(title="a note", is_task=False, project_id=kept.id)
    asleep = await agg.add_item(title="asleep", is_task=True)
    await agg.snooze(asleep.id, agg.clock() + timedelta(days=2))
    put_away = await agg.add_item(title="put away", is_task=True)
    await agg.archive_item(put_away.id)
    await agg.add_item(title="in a shelved project", is_task=True, project_id=shelved.id)
    await agg.archive_project(shelved.id)

    stats = await agg.stats()
    tiles = stats["by_source"].values()
    # Counted like the lists: snoozed, archived and archived-project items are left out.
    assert stats["total"] == 3
    assert sum(t["total"] for t in tiles) == stats["total"]
    assert sum(t["open_all"] + t["done"] for t in tiles) == stats["total"]
    assert sum(t["done"] for t in tiles) == 1
    assert (
        sum(t["total"] for t in stats["by_project"].values()) == 2
    )  # the done task has no project
    assert str(shelved.id) not in stats["by_project"]
