from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.core.errors import BlockedByDependenciesError, ValidationError
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def service() -> ItemService:
    return ItemService(
        adapter=FakeAdapter(),
        clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC),
    )


def test_mark_done_requires_is_task(service: ItemService) -> None:
    note = service.add_item(title="note", is_task=False)
    with pytest.raises(ValidationError) as ctx:
        service.mark_done(note.id)
    assert ctx.value.field == "is_task"


def test_mark_done_sets_done_and_done_at(service: ItemService) -> None:
    task = service.add_item(title="task", is_task=True)
    updated = service.mark_done(task.id)
    assert updated.done is True
    assert updated.done_at is not None


def test_mark_done_blocked_by_unresolved(service: ItemService) -> None:
    blocker = service.add_item(title="blocker", is_task=True)
    blocked = service.add_item(title="blocked", is_task=True)
    service.add_dependency(blocker.id, blocked.id)
    with pytest.raises(BlockedByDependenciesError) as ctx:
        service.mark_done(blocked.id)
    assert blocker.id in ctx.value.blocker_ids


def test_mark_done_force_overrides_blockers(service: ItemService) -> None:
    blocker = service.add_item(title="blocker", is_task=True)
    blocked = service.add_item(title="blocked", is_task=True)
    service.add_dependency(blocker.id, blocked.id)
    updated = service.mark_done(blocked.id, force=True)
    assert updated.done is True


def test_mark_undone_clears_state(service: ItemService) -> None:
    task = service.add_item(title="t", is_task=True)
    service.mark_done(task.id)
    updated = service.mark_undone(task.id)
    assert updated.done is False
    assert updated.done_at is None


def test_snooze_rejects_past_time(service: ItemService) -> None:
    task = service.add_item(title="t", is_task=True)
    past = datetime(2020, 1, 1, tzinfo=UTC)
    with pytest.raises(ValidationError) as ctx:
        service.snooze(task.id, past)
    assert ctx.value.field == "snoozed_until"


def test_snooze_sets_value(service: ItemService) -> None:
    task = service.add_item(title="t", is_task=True)
    future = datetime(2026, 5, 17, 12, 0, tzinfo=UTC) + timedelta(days=1)
    updated = service.snooze(task.id, future)
    assert updated.snoozed_until == future


def test_set_due_sets_and_clears(service: ItemService) -> None:
    task = service.add_item(title="t", is_task=True)
    due = datetime(2026, 5, 20, 9, 0, tzinfo=UTC)
    service.set_due(task.id, due)
    assert service._adapter.get_item(task.id).due_at == due
    service.set_due(task.id, None)
    assert service._adapter.get_item(task.id).due_at is None
