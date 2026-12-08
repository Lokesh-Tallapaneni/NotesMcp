"""D1 (design D01): the sidebar counts Review and the Inbox separately."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import nav
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_x", label="claude-laptop", scope="write")


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_s01_a_plain_captured_task_is_unsorted(agg: AggregatorService) -> None:
    await agg.add_item(title="call the plumber", is_task=True)
    counts = await nav.nav_counts(agg)
    assert counts["unsorted"] == 1 and counts["review"] == 0


async def test_s02_what_is_not_unsorted(agg: AggregatorService) -> None:
    project = await agg.create_project("P")
    await agg.add_item(title="has a project", is_task=True, project_id=project.id)
    await agg.add_item(
        title="has a date", is_task=True, due_at=datetime.now(UTC) + timedelta(days=2)
    )
    await agg.add_item(title="a note", is_task=False)
    done = await agg.add_item(title="finished", is_task=True)
    await agg.mark_done(done.id)
    archived = await agg.add_item(title="archived", is_task=True)
    await agg.archive_item(archived.id)
    sleepy = await agg.add_item(title="asleep", is_task=True)
    await agg.snooze(sleepy.id, datetime.now(UTC) + timedelta(days=3))
    assert (await nav.nav_counts(agg))["unsorted"] == 0


async def test_s01_sorting_a_task_empties_the_inbox(agg: AggregatorService) -> None:
    item = await agg.add_item(title="sort me", is_task=True)
    assert (await nav.nav_counts(agg))["unsorted"] == 1
    await agg.set_due(item.id, datetime.now(UTC) + timedelta(days=1))
    assert (await nav.nav_counts(agg))["unsorted"] == 0


async def test_s01_review_counts_agent_changes_and_not_a_persons(agg: AggregatorService) -> None:
    item = await agg.add_item(title="mine", is_task=True)
    await agg.update_item(item.id, title="mine, edited by me")
    assert (await nav.nav_counts(agg))["review"] == 0
    with acting_as(AGENT):
        await agg.update_item(item.id, title="edited by an agent")
    assert (await nav.nav_counts(agg))["review"] == 1


async def test_the_legacy_mixed_inbox_number_is_gone(agg: AggregatorService) -> None:
    # Every Inbox means the same thing now: the unsorted count, as the web shows it (E-B2).
    assert "inbox" not in await nav.nav_counts(agg)
