from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from notesmcp.core.errors import BlockedByDependenciesError, ValidationError
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def service() -> ItemService:
    return ItemService(
        adapter=FakeAdapter(),
        clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC),
    )


async def test_mark_done_requires_is_task(service: ItemService) -> None:
    note = await service.add_item(title="note", is_task=False)
    with pytest.raises(ValidationError) as ctx:
        await service.mark_done(note.id)
    assert ctx.value.field == "is_task"


async def test_mark_done_sets_done_and_done_at(service: ItemService) -> None:
    task = await service.add_item(title="task", is_task=True)
    updated = await service.mark_done(task.id)
    assert updated.done is True
    assert updated.done_at is not None


async def test_mark_done_blocked_by_unresolved(service: ItemService) -> None:
    blocker = await service.add_item(title="blocker", is_task=True)
    blocked = await service.add_item(title="blocked", is_task=True)
    await service.add_dependency(blocker.id, blocked.id)
    with pytest.raises(BlockedByDependenciesError) as ctx:
        await service.mark_done(blocked.id)
    assert blocker.id in ctx.value.blocker_ids


async def test_mark_done_force_overrides_blockers(service: ItemService) -> None:
    blocker = await service.add_item(title="blocker", is_task=True)
    blocked = await service.add_item(title="blocked", is_task=True)
    await service.add_dependency(blocker.id, blocked.id)
    updated = await service.mark_done(blocked.id, force=True)
    assert updated.done is True


async def test_mark_undone_clears_state(service: ItemService) -> None:
    task = await service.add_item(title="t", is_task=True)
    await service.mark_done(task.id)
    updated = await service.mark_undone(task.id)
    assert updated.done is False
    assert updated.done_at is None


async def test_snooze_rejects_past_time(service: ItemService) -> None:
    task = await service.add_item(title="t", is_task=True)
    past = datetime(2020, 1, 1, tzinfo=UTC)
    with pytest.raises(ValidationError) as ctx:
        await service.snooze(task.id, past)
    assert ctx.value.field == "snoozed_until"


async def test_snooze_sets_value(service: ItemService) -> None:
    task = await service.add_item(title="t", is_task=True)
    future = datetime(2026, 5, 17, 12, 0, tzinfo=UTC) + timedelta(days=1)
    updated = await service.snooze(task.id, future)
    assert updated.snoozed_until == future


async def test_set_due_sets_and_clears(service: ItemService) -> None:
    task = await service.add_item(title="t", is_task=True)
    due = datetime(2026, 5, 20, 9, 0, tzinfo=UTC)
    await service.set_due(task.id, due)
    assert (await service._adapter.get_item(task.id)).due_at == due
    await service.set_due(task.id, None)
    assert (await service._adapter.get_item(task.id)).due_at is None
