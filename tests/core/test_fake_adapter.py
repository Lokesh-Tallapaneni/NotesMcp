from datetime import UTC, datetime

import pytest

from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, ItemQuery, Project
from tests.core.fake_adapter import FakeAdapter


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict[str, object] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(overrides)
    return Item(**base)  # type: ignore[arg-type]


async def test_create_then_get_item() -> None:
    adapter = FakeAdapter()
    item = _item()
    await adapter.create_item(item)
    assert await adapter.get_item(item.id) == item


async def test_get_item_missing_raises() -> None:
    adapter = FakeAdapter()
    with pytest.raises(NotFoundError):
        await adapter.get_item(new_item_id())


async def test_create_item_duplicate_id_raises_conflict() -> None:
    adapter = FakeAdapter()
    item = _item()
    await adapter.create_item(item)
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_find_items_filters_archived_by_default() -> None:
    adapter = FakeAdapter()
    live = _item()
    archived = _item(archived=True)
    await adapter.create_item(live)
    await adapter.create_item(archived)
    results = await adapter.find_items(ItemQuery())
    assert live in results
    assert archived not in results


async def test_find_items_include_archived() -> None:
    adapter = FakeAdapter()
    archived = _item(archived=True)
    await adapter.create_item(archived)
    results = await adapter.find_items(ItemQuery(include_archived=True))
    assert archived in results


async def test_dependency_cycle_rejected() -> None:
    adapter = FakeAdapter()
    a = _item()
    b = _item()
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.add_dependency(blocker=a.id, blocked=b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(blocker=b.id, blocked=a.id)


async def test_project_cycle_rejected_on_update() -> None:
    adapter = FakeAdapter()
    parent = Project(
        id=new_project_id(),
        name="p",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    child = Project(
        id=new_project_id(),
        name="c",
        parent_id=parent.id,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    await adapter.create_project(parent)
    await adapter.create_project(child)
    cycled = Project(
        id=parent.id,
        name=parent.name,
        parent_id=child.id,
        archived=False,
        created_at=parent.created_at,
        updated_at=_now(),
    )
    with pytest.raises(CycleError):
        await adapter.update_project(cycled)


async def test_schema_versions_returns_list_of_ints() -> None:
    adapter = FakeAdapter()
    versions = await adapter.schema_versions()
    assert versions == [1]


async def test_sync_is_no_op() -> None:
    adapter = FakeAdapter()
    await adapter.sync()
    await adapter.sync()
