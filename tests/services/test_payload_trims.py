"""Read models that stay small at scale: Today's overdue cap, per-project task figures."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.relationships import open_blockers
from notesmcp.services import tasks as tasks_service
from notesmcp.services import today
from notesmcp.services._shared import days_overdue, task_status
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


async def test_the_next_due_task_says_how_many_days_late_it_is(agg: AggregatorService) -> None:
    ahead, behind = await agg.create_project("Ahead"), await agg.create_project("Behind")
    await agg.add_item(
        title="soon",
        is_task=True,
        project_id=ahead.id,
        due_at=datetime.now(UTC) + timedelta(days=2),
    )
    late = await agg.add_item(title="late", is_task=True, project_id=behind.id)
    await agg.cache._require_conn().execute(
        "UPDATE items SET due_at = ? WHERE id = ?",
        ((agg.local_day.now() - timedelta(days=3)).isoformat(), str(late.id)),
    )
    projects = (await tasks_service.tasks_by_project(agg))["projects"]
    assert projects[str(ahead.id)]["next_due"]["days_overdue"] == 0
    assert projects[str(behind.id)]["next_due"]["days_overdue"] == 3


async def _figures_one_row_at_a_time(agg: AggregatorService) -> dict[str, Any]:
    """The per-project figures computed over every open task in Python, as the page once did."""
    now = agg.local_day.now()
    rows = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        limit=NO_LIMIT,
        projection="summary",
        include_snoozed=True,
        order_by="due",
        order="asc",
    )
    graph = await agg.relationship_graph()
    figures: dict[str, dict[str, Any]] = {}
    sources: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if not row["project_id"]:
            continue
        pid = str(row["project_id"])
        entry = figures.setdefault(
            pid, {"open": 0, "overdue": 0, "waiting": 0, "dated": 0, "next_due": None}
        )
        status = task_status(row, len(open_blockers(graph, str(row["id"]))), now)
        entry["open"] += 1
        if status in ("overdue", "waiting"):
            entry[status] += 1
        if row["due_at"]:
            entry["dated"] += 1
            if entry["next_due"] is None:
                entry["next_due"] = {
                    "id": str(row["id"]),
                    "title": row["title"],
                    "due_at": row["due_at"],
                    "days_overdue": days_overdue(row, now),
                }
        sources[pid][str(row["source"])] += 1
    for pid, entry in figures.items():
        entry["source"] = sources[pid].most_common(1)[0][0]
    # No updates are posted here, so health follows the figures: overdue first, then waiting.
    health = {
        pid: "off_track" if f["overdue"] else "at_risk"
        for pid, f in figures.items()
        if f["overdue"] or f["waiting"]
    }
    return {"open_tasks": len(rows), "projects": figures, "health": health}


async def test_grouped_project_figures_match_counting_every_task(agg: AggregatorService) -> None:
    keep, gone = await agg.create_project("Keep"), await agg.create_project("Gone")
    now = datetime.now(UTC)
    west = timezone(timedelta(hours=-9))  # a due time kept with the offset the client sent
    rows = [
        # id, source, project, due_at, done, archived, snoozed_until
        ("a", "local", keep.id, (now - timedelta(days=2)).isoformat(), 0, 0, None),
        ("b", "gh", keep.id, (now + timedelta(days=1)).astimezone(west).isoformat(), 0, 0, None),
        ("c", "gh", keep.id, None, 0, 0, (now + timedelta(days=3)).isoformat()),
        ("d", "local", keep.id, (now + timedelta(days=5)).isoformat(), 0, 0, None),
        ("e", "local", keep.id, (now - timedelta(days=1)).isoformat(), 1, 0, None),
        ("f", "local", keep.id, None, 0, 1, None),
        ("g", "gh", gone.id, None, 0, 0, None),
        ("h", "local", None, None, 0, 0, None),
    ]
    conn = agg.cache._require_conn()
    stamp = now.isoformat()
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, is_task, project_id, due_at, done, "
        "archived, snoozed_until, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)",
        [
            (i, src, i, f"t {i}", p and str(p), due, done, arch, snooze, stamp, stamp)
            for i, src, p, due, done, arch, snooze in rows
        ],
    )
    await conn.execute("UPDATE projects SET archived = 1 WHERE id = ?", (str(gone.id),))
    await conn.executemany(
        "INSERT INTO dependencies (blocker_id, blocked_id) VALUES (?, ?)",
        [("d", "a"), ("d", "c"), ("e", "b")],
    )
    assert await tasks_service.tasks_by_project(agg) == await _figures_one_row_at_a_time(agg)
