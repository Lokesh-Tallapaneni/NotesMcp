"""Read models that stay small at scale: Today's overdue cap, per-project task figures."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services import tasks as tasks_service
from notesmcp.services import today
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _overdue(agg: AggregatorService, count: int) -> None:
    conn = agg.cache._require_conn()
    base = datetime.now(UTC) - timedelta(days=30)
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, is_task, due_at, created_at, "
        "updated_at) VALUES (?, 'local', ?, ?, 1, ?, ?, ?)",
        [
            (
                f"OD{n:04d}",
                f"OD{n:04d}",
                f"late {n}",
                (base + timedelta(hours=n)).isoformat(),
                base.isoformat(),
                base.isoformat(),
            )
            for n in range(count)
        ],
    )


async def test_today_lists_the_oldest_100_overdue_and_counts_the_rest(
    agg: AggregatorService,
) -> None:
    await _overdue(agg, 130)
    due_today = await agg.add_item(
        title="due now", is_task=True, due_at=datetime.now(UTC) + timedelta(seconds=30)
    )
    view = await today.today_view(agg)
    ids = [r["id"] for r in view["act_now"]]
    overdue = [i for i in ids if i.startswith("OD")]
    assert overdue == [f"OD{n:04d}" for n in range(today.ACT_NOW_OVERDUE_SHOWN)]
    assert str(due_today.id) in ids
    assert view["overdue_total"] == 130 and view["overdue_hidden"] == 30
    assert view["week"]["overdue"] == 130 and view["week"]["open"] == 131


async def test_today_with_few_overdue_hides_nothing(agg: AggregatorService) -> None:
    await _overdue(agg, 3)
    view = await today.today_view(agg)
    assert view["overdue_total"] == 3 and view["overdue_hidden"] == 0 and len(view["act_now"]) == 3


async def test_per_project_figures_count_every_open_task(agg: AggregatorService) -> None:
    project = await agg.create_project("P")
    other = await agg.create_project("Q")
    soon = datetime.now(UTC) + timedelta(days=2)
    later = datetime.now(UTC) + timedelta(days=9)
    first = await agg.add_item(title="soon", is_task=True, project_id=project.id, due_at=soon)
    await agg.add_item(title="later", is_task=True, project_id=project.id, due_at=later)
    blocked = await agg.add_item(title="blocked", is_task=True, project_id=project.id)
    await agg.add_dependency(first.id, blocked.id)
    late = await agg.add_item(
        title="late",
        is_task=True,
        project_id=other.id,
        due_at=datetime.now(UTC) + timedelta(days=1),
    )
    conn = agg.cache._require_conn()
    await conn.execute(
        "UPDATE items SET due_at = ? WHERE id = ?",
        ((datetime.now(UTC) - timedelta(days=3)).isoformat(), str(late.id)),
    )
    done = await agg.add_item(title="done", is_task=True, project_id=project.id)
    await agg.mark_done(done.id)
    await agg.add_item(title="loose", is_task=True)
    figures = await tasks_service.tasks_by_project(agg)
    p, q = figures["projects"][str(project.id)], figures["projects"][str(other.id)]
    assert (p["open"], p["overdue"], p["waiting"], p["dated"]) == (3, 0, 1, 2)
    assert p["next_due"]["id"] == str(first.id) and p["source"] == "local"
    assert (q["open"], q["overdue"]) == (1, 1)
    assert figures["open_tasks"] == 5
