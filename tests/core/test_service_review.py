from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def service() -> ItemService:
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    return ItemService(adapter=FakeAdapter(), clock=lambda: now)


def test_get_item_expanded_includes_relations(service: ItemService) -> None:
    p = service.create_project(name="Work")
    a = service.add_item(title="a", is_task=True, project_id=p.id, tags=["x"])
    b = service.add_item(title="b", is_task=True)
    service.add_dependency(a.id, b.id)
    view = service.get_item(b.id)
    assert view.project_name is None
    assert view.blockers == (a.id,)
    a_view = service.get_item(a.id)
    assert a_view.project_name == "Work"
    assert a_view.tag_names == ("x",)
    assert a_view.blocked_by == (b.id,)


def test_today_partitions_by_due(service: ItemService) -> None:
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    overdue = service.add_item(title="overdue", is_task=True, due_at=now - timedelta(days=1))
    due_today = service.add_item(title="today", is_task=True, due_at=now.replace(hour=18))
    future = service.add_item(title="future", is_task=True, due_at=now + timedelta(days=3))
    result = service.today()
    ids_today = {i.id for i in result.due_today}
    ids_overdue = {i.id for i in result.overdue}
    assert overdue.id in ids_overdue
    assert due_today.id in ids_today
    assert future.id not in ids_today and future.id not in ids_overdue


def test_inbox_only_unprojected_active(service: ItemService) -> None:
    p = service.create_project(name="Work")
    a = service.add_item(title="orphan")
    b = service.add_item(title="in project", project_id=p.id)
    items = service.inbox()
    ids = {i.id for i in items}
    assert a.id in ids
    assert b.id not in ids


def test_review_partitions(service: ItemService) -> None:
    since = datetime(2026, 5, 10, tzinfo=UTC)
    created = service.add_item(title="new", is_task=True)
    service.mark_done(created.id)
    result = service.review(since=since)
    assert created.id in {i.id for i in result.created}
    assert created.id in {i.id for i in result.completed}
