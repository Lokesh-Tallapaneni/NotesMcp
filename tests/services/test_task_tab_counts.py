"""The Tasks tab counts are counted in SQL, agree with the rows, and hold past the row cap."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import tasks as tasks_service
from notesmcp.services._shared import TASK_ROW_CAP, parse_time
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _client_counts(view: dict[str, object], now: datetime) -> dict[str, int]:
    """What tasks.js counts from the loaded rows (the tab predicates)."""
    rows = view["items"]
    assert isinstance(rows, list)

    def today(t: dict[str, object]) -> bool:
        due = parse_time(t["due_at"])
        return due is not None and due.astimezone(now.tzinfo).date() == now.date()

    return {
        "all": len(rows),
        "overdue": sum(1 for t in rows if t["status"] == "overdue"),
        "today": sum(1 for t in rows if not t["done"] and today(t)),
        "waiting": sum(1 for t in rows if t["status"] == "waiting"),
        "nodue": sum(1 for t in rows if not t["done"] and not t["due_at"]),
    }


async def test_sql_counts_match_the_rows(agg: AggregatorService) -> None:
    now = datetime.now(UTC)
    blocker = await agg.add_item(title="blocker", is_task=True)
    waiting = await agg.add_item(title="waits", is_task=True)
    await agg.add_dependency(blocker.id, waiting.id)
    late_and_blocked = await agg.add_item(title="late, blocked", is_task=True)
    await agg.add_dependency(blocker.id, late_and_blocked.id)
    await agg.add_item(title="due now", is_task=True, due_at=now + timedelta(seconds=40))
    await agg.add_item(title="next week", is_task=True, due_at=now + timedelta(days=7))
    snoozed = await agg.add_item(title="snoozed", is_task=True)
    await agg.snooze(snoozed.id, now + timedelta(days=2))
    done = await agg.add_item(title="done", is_task=True)
    await agg.mark_done(done.id)
    conn = agg.cache._require_conn()
    await conn.execute(
        "UPDATE items SET due_at = ? WHERE id = ?",
        ((now - timedelta(days=2)).isoformat(), str(late_and_blocked.id)),
    )
    view = await tasks_service.tasks_view(agg)
    assert view["tab_counts"] == _client_counts(view, agg.local_day.now())
    assert view["tab_counts"]["overdue"] == 1 and view["tab_counts"]["waiting"] == 1


@pytest.mark.parametrize("assignee", ["Priya", "me"])
async def test_tab_counts_follow_the_assignee_filter(agg: AggregatorService, assignee: str) -> None:
    now = datetime.now(UTC)
    await agg.cache.set_my_name("Priya")
    mine_late = await agg.add_item(title="mine, late", is_task=True)
    await agg.add_item(title="nobody, no due", is_task=True)
    mine_today = await agg.add_item(
        title="mine, today", is_task=True, due_at=now + timedelta(seconds=40)
    )
    others_late = await agg.add_item(title="theirs, late", is_task=True)
    await agg.add_item(title="theirs, no due", is_task=True)
    conn = agg.cache._require_conn()
    await conn.execute(
        "UPDATE items SET due_at = ? WHERE id IN (?, ?)",
        ((now - timedelta(days=2)).isoformat(), str(mine_late.id), str(others_late.id)),
    )
    for item in (mine_late, mine_today):
        await agg.cache.set_assignee(str(item.id), "Priya")
    view = await tasks_service.tasks_view(agg, assignee=assignee)
    assert len(view["items"]) == 2
    assert view["tab_counts"] == _client_counts(view, agg.local_day.now())


async def test_counts_cover_every_open_task_past_the_row_cap(agg: AggregatorService) -> None:
    conn = agg.cache._require_conn()
    stamp = datetime.now(UTC).isoformat()
    late = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    total = TASK_ROW_CAP + 50
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, is_task, due_at, created_at, "
        "updated_at) VALUES (?, 'local', ?, ?, 1, ?, ?, ?)",
        [
            (f"T{n:05d}", f"T{n:05d}", f"task {n}", late if n % 10 == 0 else None, stamp, stamp)
            for n in range(total)
        ],
    )
    view = await tasks_service.tasks_view(agg)
    assert view["next_cursor"] and len(view["items"]) == TASK_ROW_CAP
    assert view["tab_counts"]["all"] == total
    assert view["tab_counts"]["overdue"] == total // 10
    assert view["tab_counts"]["nodue"] == total - total // 10


async def _seed_every_tab(agg: AggregatorService) -> None:
    now = datetime.now(UTC)
    blocker = await agg.add_item(title="blocker", is_task=True)
    waiting = await agg.add_item(title="waits", is_task=True)
    await agg.add_dependency(blocker.id, waiting.id)
    late_and_blocked = await agg.add_item(title="late, blocked", is_task=True)
    await agg.add_dependency(blocker.id, late_and_blocked.id)
    await agg.add_item(title="due now", is_task=True, due_at=now + timedelta(seconds=40))
    await agg.add_item(title="next week", is_task=True, due_at=now + timedelta(days=7))
    for n in range(4):
        await agg.add_item(title=f"undated {n}", is_task=True)
    await agg.cache._require_conn().execute(
        "UPDATE items SET due_at = ? WHERE id = ?",
        ((now - timedelta(days=2)).isoformat(), str(late_and_blocked.id)),
    )


@pytest.mark.parametrize(
    ("tab", "titles"),
    [
        ("overdue", ["late, blocked"]),
        ("today", ["due now"]),
        ("waiting", ["waits"]),
        ("upcoming", ["due now", "next week"]),
    ],
)
async def test_a_tab_lists_its_own_tasks_however_many_undated_tasks_come_first(
    agg: AggregatorService, tab: str, titles: list[str]
) -> None:
    await _seed_every_tab(agg)
    first_page = await tasks_service.tasks_view(agg, limit=3)
    assert all(t["due_at"] is None for t in first_page["items"])  # undated tasks sort first
    view = await tasks_service.tasks_view(agg, limit=3, tab=tab)  # type: ignore[arg-type]
    assert sorted(t["title"] for t in view["items"]) == titles
    assert view["total"] == len(titles)
    if tab != "upcoming":
        assert view["tab_counts"][tab] == view["total"]


async def test_the_no_due_tab_pages_through_every_undated_task(agg: AggregatorService) -> None:
    await _seed_every_tab(agg)
    first = await tasks_service.tasks_view(agg, limit=3, tab="nodue")
    rest = await tasks_service.tasks_view(agg, limit=3, tab="nodue", cursor=first["next_cursor"])
    rows = first["items"] + rest["items"]
    assert first["total"] == first["tab_counts"]["nodue"] == len(rows) == 6
    assert all(t["due_at"] is None for t in rows)


async def test_a_cursor_from_another_tab_is_refused(agg: AggregatorService) -> None:
    await _seed_every_tab(agg)
    page = await tasks_service.tasks_view(agg, limit=3)
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, limit=3, tab="nodue", cursor=page["next_cursor"])


async def test_an_unknown_tab_is_refused(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, tab="later")  # type: ignore[arg-type]


async def _done(agg: AggregatorService, title: str, **kw: object) -> None:
    item = await agg.add_item(title=title, is_task=True, **kw)  # type: ignore[arg-type]
    await agg.mark_done(item.id)


@pytest.mark.parametrize("q", [None, "invoice", "nothing matches this"])
async def test_the_done_figure_counts_what_show_done_lists(
    agg: AggregatorService, q: str | None
) -> None:
    # It once counted every done task: past the search, and inside archived projects.
    old = await agg.create_project("Old work")
    await _done(agg, "Send invoice")
    await _done(agg, "Pay invoice")
    await _done(agg, "Call the bank")
    await _done(agg, "Invoice in an old project", project_id=old.id)
    await agg.add_item(title="Open invoice", is_task=True)
    await agg.archive_project(old.id)
    shown = await tasks_service.tasks_view(agg, include_done=True, q=q)
    listed_done = sum(1 for t in shown["items"] if t["done"])
    assert (await tasks_service.tasks_view(agg, q=q))["done_total"] == listed_done
    assert listed_done == {None: 3, "invoice": 2, "nothing matches this": 0}[q]


async def test_a_source_filter_is_applied_in_sql_across_pages_and_counts(
    agg: AggregatorService,
) -> None:
    # On a paged list the web's source filter must not look only at the loaded rows.
    now = datetime.now(UTC)
    ids = [
        (await agg.add_item(title=f"t{n}", is_task=True, due_at=now - timedelta(days=3))).id
        for n in range(4)
    ]
    conn = agg.cache._require_conn()
    for item_id in ids[1::2]:
        await conn.execute("UPDATE items SET source = 'github' WHERE id = ?", (str(item_id),))
    first = await tasks_service.tasks_view(agg, source="github", limit=1, tab="overdue")
    assert first["total"] == 2
    assert first["tab_counts"]["all"] == 2
    assert first["tab_counts"]["overdue"] == 2
    assert first["next_cursor"] is not None
    second = await tasks_service.tasks_view(
        agg, source="github", limit=1, tab="overdue", cursor=first["next_cursor"]
    )
    listed = {t["id"] for t in [*first["items"], *second["items"]]}
    assert listed == {str(i) for i in ids[1::2]}
    # A cursor is bound to its filters: it cannot continue a list of another source.
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, source="local", limit=1, cursor=first["next_cursor"])


async def test_paging_through_each_tab_yields_exactly_its_count(agg: AggregatorService) -> None:
    now = datetime.now(UTC)
    blocker = await agg.add_item(title="blocker", is_task=True)
    waiting = await agg.add_item(title="waits", is_task=True)
    await agg.add_dependency(blocker.id, waiting.id)
    for days in (-3, -1, 0, 0, 2, 9):
        await agg.add_item(title=f"due {days}", is_task=True, due_at=now + timedelta(days=days))
    for index in range(3):
        await agg.add_item(title=f"undated {index}", is_task=True)
    snoozed = await agg.add_item(title="snoozed", is_task=True)
    await agg.snooze(snoozed.id, now + timedelta(days=2))
    done = await agg.add_item(title="done", is_task=True)
    await agg.mark_done(done.id)
    shelved = await agg.create_project("Shelved")
    await agg.add_item(title="shelved", is_task=True, project_id=shelved.id)
    await agg.archive_project(shelved.id)
    view = await tasks_service.tasks_view(agg)
    counts = view["tab_counts"]
    with_done = await tasks_service.tasks_view(agg, include_done=True)
    assert with_done["total"] == counts["all"] + view["done_total"] == counts["all"] + 1
    for tab in get_args(tasks_service.TasksTab):
        if tab not in counts:
            continue
        seen: list[str] = []
        cursor = None
        while True:
            page = await tasks_service.tasks_view(agg, tab=tab, limit=2, cursor=cursor)
            seen += [row["id"] for row in page["items"]]
            assert page["total"] == counts[tab], tab
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert len(seen) == len(set(seen)) == counts[tab], tab
