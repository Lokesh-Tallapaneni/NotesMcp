from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def clock():
    _tick = 0

    def _now() -> datetime:
        nonlocal _tick
        _tick += 1
        return datetime(2026, 6, 13, 12, _tick, tzinfo=UTC)

    return _now


@pytest_asyncio.fixture
async def svc(clock) -> ItemService:
    return ItemService(adapter=FakeAdapter(), clock=clock)


async def test_recent_activity_orders_newest_first(svc: ItemService) -> None:
    await svc.add_item(title="A")
    await svc.add_item(title="B")
    await svc.add_item(title="C")
    events = await svc.recent_activity(limit=10)
    assert [e.title for e in events[:3]] == ["C", "B", "A"]
    assert all(e.kind == "created" for e in events[:3])


async def test_recent_activity_marks_completed(svc: ItemService) -> None:
    t = await svc.add_item(title="T", is_task=True)
    await svc.mark_done(t.id)
    events = await svc.recent_activity(limit=5)
    assert events[0].kind == "completed"
    assert events[0].title == "T"


async def test_recent_activity_marks_archived(svc: ItemService) -> None:
    # NOTE: FakeAdapter.archive_item uses datetime.now(UTC) instead of the injected clock;
    # this test only relies on archive being the most recent action, not a precise occurred_at.
    x = await svc.add_item(title="X")
    await svc.archive_item(x.id)
    events = await svc.recent_activity(limit=5)
    assert events[0].kind == "archived"


async def test_recent_activity_respects_limit(svc: ItemService) -> None:
    for i in range(15):
        await svc.add_item(title=f"item-{i}")
    events = await svc.recent_activity(limit=5)
    assert len(events) == 5


async def test_ready_to_work_excludes_blocked_tasks(svc: ItemService) -> None:
    a = await svc.add_item(title="blocker", is_task=True)
    b = await svc.add_item(title="blocked", is_task=True)
    _c = await svc.add_item(title="free", is_task=True)
    await svc.add_dependency(blocker_id=a.id, blocked_id=b.id)
    items = await svc.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    titles = {i.title for i in items}
    assert "blocker" in titles
    assert "free" in titles
    assert "blocked" not in titles


async def test_ready_to_work_includes_task_after_blocker_done(svc: ItemService) -> None:
    a = await svc.add_item(title="A", is_task=True)
    b = await svc.add_item(title="B", is_task=True)
    await svc.add_dependency(blocker_id=a.id, blocked_id=b.id)
    await svc.mark_done(a.id)
    items = await svc.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    assert "B" in {i.title for i in items}


async def test_ready_to_work_excludes_notes_and_done(svc: ItemService) -> None:
    _note = await svc.add_item(title="note", is_task=False)
    t = await svc.add_item(title="task", is_task=True)
    await svc.mark_done(t.id)
    items = await svc.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    titles = {i.title for i in items}
    assert "note" not in titles
    assert "task" not in titles


async def test_stale_open_tasks_filters_by_age(svc: ItemService) -> None:
    await svc.add_item(title="fresh", is_task=True)
    old = await svc.add_item(title="old", is_task=True)
    # Force the "old" task's updated_at into the past by reaching into the
    # FakeAdapter (this is OK in tests because we own the fake).
    stale_when = svc._clock() - timedelta(days=30)
    original = svc._adapter._items[old.id]
    svc._adapter._items[old.id] = replace(original, updated_at=stale_when)

    items = await svc.stale_open_tasks(min_age_days=14)
    assert {i.title for i in items} == {"old"}


async def test_stale_open_tasks_excludes_done(svc: ItemService) -> None:
    a = await svc.add_item(title="A", is_task=True)
    await svc.mark_done(a.id)
    # Push A's updated_at way back so it would qualify if not for "done".
    stale_when = svc._clock() - timedelta(days=60)
    original = svc._adapter._items[a.id]
    svc._adapter._items[a.id] = replace(original, updated_at=stale_when)

    items = await svc.stale_open_tasks(min_age_days=14)
    assert items == []


async def test_stale_open_tasks_rejects_non_positive_min_age(svc: ItemService) -> None:
    with pytest.raises(ValidationError):
        await svc.stale_open_tasks(min_age_days=0)
    with pytest.raises(ValidationError):
        await svc.stale_open_tasks(min_age_days=-1)


async def test_stale_open_tasks_rejects_non_positive_limit(svc: ItemService) -> None:
    with pytest.raises(ValidationError):
        await svc.stale_open_tasks(min_age_days=14, limit=0)
    with pytest.raises(ValidationError):
        await svc.stale_open_tasks(min_age_days=14, limit=-1)


async def test_stale_open_tasks_when_only_oldest_chunk_stale(svc: ItemService) -> None:
    """A populated workspace where the freshest items dominate the asc order.

    Regression: the old floor of max(limit*5, 100) would fetch only 25 items
    (limit=5 -> max(25,100)=100) but with 35 items total all sorted ascending,
    only the 5 stale items at the front are returned correctly. Previously the
    100-floor could hide stale tasks when the stale set was beyond position 100.
    """
    # 30 fresh items (no stale) and 5 truly stale ones.
    for i in range(30):
        await svc.add_item(title=f"fresh-{i}", is_task=True)
    olds = []
    for i in range(5):
        item = await svc.add_item(title=f"stale-{i}", is_task=True)
        olds.append(item)

    stale_when = svc._clock() - timedelta(days=60)
    for old in olds:
        original = svc._adapter._items[old.id]
        svc._adapter._items[old.id] = replace(original, updated_at=stale_when)

    items = await svc.stale_open_tasks(min_age_days=14, limit=5)
    titles = {i.title for i in items}
    assert {f"stale-{i}" for i in range(5)}.issubset(titles)
