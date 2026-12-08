"""Item use cases on the aggregator, ported from the single-backend ``ItemService`` tests.

Ported from ``tests/core/test_service_{capture,state,organize,review}.py``,
``test_recent_and_ready.py``, ``test_item_service_source_filter.py`` and
``test_body_length_cap.py``, which ran the same calls against ``ItemService`` over a fake adapter.
Reads that went through the fake adapter go through ``get_item`` / ``list_tags`` here, and a
stale ``updated_at`` is written to the cache row instead of the fake's dict.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import (
    BlockedByDependenciesError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId
from notesmcp.core.models import MAX_BODY_LEN, ItemQuery
from notesmcp.credentials.store import CredentialStore

NOW = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


async def _aggregator(clock: Callable[[], datetime]) -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, clock=clock
    )


@pytest.fixture
async def service() -> AsyncIterator[AggregatorService]:
    svc = await _aggregator(lambda: NOW)
    yield svc
    await svc.cache.close()


@pytest.fixture
async def ticking() -> AsyncIterator[AggregatorService]:
    """A clock that moves one second per call, so every write has its own time."""
    tick = 0

    def now() -> datetime:
        nonlocal tick
        tick += 1
        return datetime(2026, 6, 13, 12, 0, tzinfo=UTC) + timedelta(seconds=tick)

    svc = await _aggregator(now)
    yield svc
    await svc.cache.close()


async def _set_updated_at(svc: AggregatorService, item_id: ItemId, when: datetime) -> None:
    conn = svc.cache._require_conn()
    await conn.execute(
        "UPDATE items SET updated_at = ? WHERE id = ?", (when.isoformat(), str(item_id))
    )
    await conn.commit()


# --- capture (test_service_capture.py) -----------------------------------------------------


async def test_add_item_derives_title_from_body_first_line(service: AggregatorService) -> None:
    item = await service.add_item(body="Buy milk\n\nAnd eggs.")
    assert item.title == "Buy milk"
    assert item.body == "Buy milk\n\nAnd eggs."
    assert item.is_task is False
    assert item.archived is False


async def test_add_item_requires_title_or_body(service: AggregatorService) -> None:
    with pytest.raises(ValidationError) as ctx:
        await service.add_item()
    assert ctx.value.field == "title"


async def test_add_item_rejects_oversized_title(service: AggregatorService) -> None:
    with pytest.raises(ValidationError) as ctx:
        await service.add_item(title="x" * 201)
    assert ctx.value.field == "title"


async def test_add_item_auto_creates_tags_by_name(service: AggregatorService) -> None:
    item = await service.add_item(title="t", tags=["work", "p1"])
    by_name = {t.name: t.id for t in await service.list_tags()}
    assert {by_name["work"], by_name["p1"]} == item.tag_ids


async def test_add_item_rejects_unknown_project(service: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await service.add_item(title="t", project_id="01" + "Z" * 24)  # type: ignore[arg-type]


async def test_update_item_replaces_specified_fields(service: AggregatorService) -> None:
    item = await service.add_item(title="orig")
    updated = await service.update_item(item.id, title="new", body="body")
    assert updated.title == "new"
    assert updated.body == "body"
    assert updated.updated_at >= item.updated_at


async def test_set_body_only_changes_body(service: AggregatorService) -> None:
    item = await service.add_item(title="orig", body="b1")
    updated = await service.set_body(item.id, "b2")
    assert updated.title == "orig"
    assert updated.body == "b2"


async def test_archive_item_sets_archived_flag(service: AggregatorService) -> None:
    item = await service.add_item(title="t")
    await service.archive_item(item.id)
    assert (await service.get_item(item.id)).item.archived is True


# --- body length (test_body_length_cap.py) --------------------------------------------------


async def test_add_item_rejects_oversize_body(service: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await service.add_item(title="t", body="x" * (MAX_BODY_LEN + 1))


# --- state (test_service_state.py) ----------------------------------------------------------


async def test_mark_done_requires_is_task(service: AggregatorService) -> None:
    note = await service.add_item(title="note", is_task=False)
    with pytest.raises(ValidationError) as ctx:
        await service.mark_done(note.id)
    assert ctx.value.field == "is_task"


async def test_mark_done_sets_done_and_done_at(service: AggregatorService) -> None:
    task = await service.add_item(title="task", is_task=True)
    updated = await service.mark_done(task.id)
    assert updated.done is True
    assert updated.done_at is not None


async def test_mark_done_blocked_by_unresolved(service: AggregatorService) -> None:
    blocker = await service.add_item(title="blocker", is_task=True)
    blocked = await service.add_item(title="blocked", is_task=True)
    await service.add_dependency(blocker.id, blocked.id)
    with pytest.raises(BlockedByDependenciesError) as ctx:
        await service.mark_done(blocked.id)
    assert blocker.id in ctx.value.blocker_ids


async def test_mark_done_force_overrides_blockers(service: AggregatorService) -> None:
    blocker = await service.add_item(title="blocker", is_task=True)
    blocked = await service.add_item(title="blocked", is_task=True)
    await service.add_dependency(blocker.id, blocked.id)
    updated = await service.mark_done(blocked.id, force=True)
    assert updated.done is True


async def test_mark_undone_clears_state(service: AggregatorService) -> None:
    task = await service.add_item(title="t", is_task=True)
    await service.mark_done(task.id)
    updated = await service.mark_undone(task.id)
    assert updated.done is False
    assert updated.done_at is None


async def test_snooze_rejects_past_time(service: AggregatorService) -> None:
    task = await service.add_item(title="t", is_task=True)
    with pytest.raises(ValidationError) as ctx:
        await service.snooze(task.id, datetime(2020, 1, 1, tzinfo=UTC))
    assert ctx.value.field == "snoozed_until"


async def test_snooze_sets_value(service: AggregatorService) -> None:
    task = await service.add_item(title="t", is_task=True)
    future = NOW + timedelta(days=1)
    updated = await service.snooze(task.id, future)
    assert updated.snoozed_until == future


async def test_set_due_sets_and_clears(service: AggregatorService) -> None:
    task = await service.add_item(title="t", is_task=True)
    due = datetime(2026, 5, 20, 9, 0, tzinfo=UTC)
    await service.set_due(task.id, due)
    assert (await service.get_item(task.id)).item.due_at == due
    await service.set_due(task.id, None)
    assert (await service.get_item(task.id)).item.due_at is None


# --- organize (test_service_organize.py) ----------------------------------------------------


async def test_create_project(service: AggregatorService) -> None:
    p = await service.create_project(name="Work")
    assert p.name == "Work"
    assert p.parent_id is None


async def test_a_project_name_longer_than_a_title_is_refused(service: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await service.create_project(name="p" * 201)
    work = await service.create_project(name="  Work  ")
    assert work.name == "Work"
    with pytest.raises(ValidationError):
        await service.update_project(work.id, name="q" * 201)


async def test_create_project_with_parent(service: AggregatorService) -> None:
    parent = await service.create_project(name="Work")
    child = await service.create_project(name="Backend", parent_id=parent.id)
    assert child.parent_id == parent.id


async def test_create_project_rejects_missing_parent(service: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await service.create_project(name="x", parent_id="01" + "Z" * 24)  # type: ignore[arg-type]


async def test_update_project_renames(service: AggregatorService) -> None:
    p = await service.create_project(name="orig")
    renamed = await service.update_project(p.id, name="new")
    assert renamed.name == "new"


async def test_set_project_on_item(service: AggregatorService) -> None:
    p = await service.create_project(name="Work")
    item = await service.add_item(title="t")
    await service.set_project(item.id, p.id)
    assert (await service.get_item(item.id)).item.project_id == p.id


async def test_add_tags_and_remove_tags(service: AggregatorService) -> None:
    item = await service.add_item(title="t")
    await service.add_tags(item.id, ["urgent", "p1"])
    assert len((await service.get_item(item.id)).item.tag_ids) == 2
    await service.remove_tags(item.id, ["urgent"])
    assert len((await service.get_item(item.id)).item.tag_ids) == 1


async def test_remove_dependency(service: AggregatorService) -> None:
    a = await service.add_item(title="a", is_task=True)
    b = await service.add_item(title="b", is_task=True)
    await service.add_dependency(a.id, b.id)
    await service.remove_dependency(a.id, b.id)
    assert (await service.get_item(b.id)).blockers == ()


async def test_tag_name_validation(service: AggregatorService) -> None:
    item = await service.add_item(title="t")
    with pytest.raises(ValidationError):
        await service.add_tags(item.id, ["   "])


async def test_get_project_returns_project(service: AggregatorService) -> None:
    p = await service.create_project(name="Alpha")
    fetched = await service.get_project(p.id)
    assert fetched.id == p.id
    assert fetched.name == "Alpha"


async def test_get_project_raises_not_found(service: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await service.get_project("01" + "Z" * 24)  # type: ignore[arg-type]


async def test_list_tags_returns_created_tags(service: AggregatorService) -> None:
    await service.add_item(title="t", tags=["beta", "alpha"])
    names = [t.name for t in await service.list_tags()]
    assert "alpha" in names
    assert "beta" in names


async def test_list_tags_empty_when_none(service: AggregatorService) -> None:
    assert await service.list_tags() == []


async def test_sibling_projects_never_share_a_name(service: AggregatorService) -> None:
    work = await service.create_project(name="Work")
    with pytest.raises(ConflictError, match="A project named Work already exists here"):
        await service.create_project(name=" work ")
    home = await service.create_project(name="Home")
    with pytest.raises(ConflictError):
        await service.update_project(home.id, name="WORK")
    nested = await service.create_project(name="Work", parent_id=home.id)
    with pytest.raises(ConflictError):
        await service.update_project(nested.id, parent_id=None)
    await service.archive_project(work.id)
    assert (await service.create_project(name="Work")).name == "Work"


# --- review (test_service_review.py) --------------------------------------------------------


async def test_get_item_expanded_includes_relations(service: AggregatorService) -> None:
    p = await service.create_project(name="Work")
    a = await service.add_item(title="a", is_task=True, project_id=p.id, tags=["x"])
    b = await service.add_item(title="b", is_task=True)
    await service.add_dependency(a.id, b.id)
    view = await service.get_item(b.id)
    assert view.project_name is None
    assert view.blockers == (a.id,)
    a_view = await service.get_item(a.id)
    assert a_view.project_name == "Work"
    assert a_view.tag_names == ("x",)
    assert a_view.blocked_by == (b.id,)


async def test_today_partitions_by_due(service: AggregatorService) -> None:
    overdue = await service.add_item(title="overdue", is_task=True, due_at=NOW - timedelta(days=1))
    due_today = await service.add_item(title="today", is_task=True, due_at=NOW.replace(hour=18))
    future = await service.add_item(title="future", is_task=True, due_at=NOW + timedelta(days=3))
    result = await service.today()
    ids_today = {i.id for i in result.due_today}
    ids_overdue = {i.id for i in result.overdue}
    assert overdue.id in ids_overdue
    assert due_today.id in ids_today
    assert future.id not in ids_today and future.id not in ids_overdue


async def test_inbox_only_unprojected_active(service: AggregatorService) -> None:
    p = await service.create_project(name="Work")
    # The Inbox holds open tasks with no project and no date (D-B8).
    a = await service.add_item(title="orphan", is_task=True)
    b = await service.add_item(title="in project", project_id=p.id)
    ids = {i.id for i in await service.inbox()}
    assert a.id in ids
    assert b.id not in ids


async def test_review_partitions(service: AggregatorService) -> None:
    since = datetime(2026, 5, 10, tzinfo=UTC)
    created = await service.add_item(title="new", is_task=True)
    await service.mark_done(created.id)
    result = await service.review(since=since)
    assert created.id in {i.id for i in result.created}
    assert created.id in {i.id for i in result.completed}


# --- recent activity and ready to work (test_recent_and_ready.py) ---------------------------


async def test_recent_activity_orders_newest_first(ticking: AggregatorService) -> None:
    for title in ("A", "B", "C"):
        await ticking.add_item(title=title)
    events = await ticking.recent_activity(limit=10)
    assert [e.title for e in events[:3]] == ["C", "B", "A"]
    assert all(e.kind == "created" for e in events[:3])


async def test_recent_activity_marks_completed(ticking: AggregatorService) -> None:
    t = await ticking.add_item(title="T", is_task=True)
    await ticking.mark_done(t.id)
    events = await ticking.recent_activity(limit=5)
    assert events[0].kind == "completed"
    assert events[0].title == "T"


async def test_recent_activity_marks_archived(ticking: AggregatorService) -> None:
    x = await ticking.add_item(title="X")
    await ticking.archive_item(x.id)
    events = await ticking.recent_activity(limit=5)
    assert events[0].kind == "archived"


async def test_recent_activity_respects_limit(ticking: AggregatorService) -> None:
    for i in range(15):
        await ticking.add_item(title=f"item-{i}")
    assert len(await ticking.recent_activity(limit=5)) == 5


async def test_ready_to_work_excludes_blocked_tasks(ticking: AggregatorService) -> None:
    a = await ticking.add_item(title="blocker", is_task=True)
    b = await ticking.add_item(title="blocked", is_task=True)
    await ticking.add_item(title="free", is_task=True)
    await ticking.add_dependency(blocker_id=a.id, blocked_id=b.id)
    items = await ticking.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    titles = {i.title for i in items}
    assert "blocker" in titles
    assert "free" in titles
    assert "blocked" not in titles


async def test_ready_to_work_includes_task_after_blocker_done(ticking: AggregatorService) -> None:
    a = await ticking.add_item(title="A", is_task=True)
    b = await ticking.add_item(title="B", is_task=True)
    await ticking.add_dependency(blocker_id=a.id, blocked_id=b.id)
    await ticking.mark_done(a.id)
    items = await ticking.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    assert "B" in {i.title for i in items}


async def test_ready_to_work_excludes_notes_and_done(ticking: AggregatorService) -> None:
    await ticking.add_item(title="note", is_task=False)
    t = await ticking.add_item(title="task", is_task=True)
    await ticking.mark_done(t.id)
    items = await ticking.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    titles = {i.title for i in items}
    assert "note" not in titles
    assert "task" not in titles


async def test_stale_open_tasks_filters_by_age(ticking: AggregatorService) -> None:
    await ticking.add_item(title="fresh", is_task=True)
    old = await ticking.add_item(title="old", is_task=True)
    await _set_updated_at(ticking, old.id, datetime(2026, 6, 13, 12, 0, tzinfo=UTC) - timedelta(30))
    items = await ticking.stale_open_tasks(min_age_days=14)
    assert {i.title for i in items} == {"old"}


async def test_stale_open_tasks_excludes_done(ticking: AggregatorService) -> None:
    a = await ticking.add_item(title="A", is_task=True)
    await ticking.mark_done(a.id)
    await _set_updated_at(ticking, a.id, datetime(2026, 6, 13, 12, 0, tzinfo=UTC) - timedelta(60))
    assert await ticking.stale_open_tasks(min_age_days=14) == []


async def test_stale_open_tasks_rejects_non_positive_min_age(ticking: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await ticking.stale_open_tasks(min_age_days=0)
    with pytest.raises(ValidationError):
        await ticking.stale_open_tasks(min_age_days=-1)


async def test_stale_open_tasks_rejects_non_positive_limit(ticking: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await ticking.stale_open_tasks(min_age_days=14, limit=0)
    with pytest.raises(ValidationError):
        await ticking.stale_open_tasks(min_age_days=14, limit=-1)


async def test_stale_open_tasks_when_only_oldest_chunk_stale(ticking: AggregatorService) -> None:
    """30 fresh tasks and 5 stale ones: the 5 stale ones are all returned."""
    for i in range(30):
        await ticking.add_item(title=f"fresh-{i}", is_task=True)
    olds = [await ticking.add_item(title=f"stale-{i}", is_task=True) for i in range(5)]
    stale_when = datetime(2026, 6, 13, 12, 0, tzinfo=UTC) - timedelta(days=60)
    for old in olds:
        await _set_updated_at(ticking, old.id, stale_when)
    items = await ticking.stale_open_tasks(min_age_days=14, limit=5)
    assert {f"stale-{i}" for i in range(5)}.issubset({i.title for i in items})


# --- source filter (test_item_service_source_filter.py) -------------------------------------


@pytest.fixture
async def two_items(ticking: AggregatorService) -> AggregatorService:
    await ticking.add_item(title="A")
    await ticking.add_item(title="B")
    return ticking


async def test_find_items_source_none_returns_all(two_items: AggregatorService) -> None:
    assert len(await two_items.find_items(ItemQuery())) == 2


async def test_find_items_source_local_returns_all(two_items: AggregatorService) -> None:
    assert len(await two_items.find_items(ItemQuery(), source="local")) == 2


async def test_search_source_local_works(two_items: AggregatorService) -> None:
    assert len(await two_items.search("A", source="local")) == 1
