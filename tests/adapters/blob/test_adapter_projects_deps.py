"""Projects, tags, and dependency tests for BlobAdapter (write-through)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.adapters.blob._store import _FakeBlobStore
from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import Item, Project

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


def _project(**over: object) -> Project:
    base: dict[str, object] = dict(
        id=new_project_id(),
        name="proj",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(over)
    return Project(**base)  # type: ignore[arg-type]


def _item(**over: object) -> Item:
    base: dict[str, object] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=True,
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
    base.update(over)
    return Item(**base)  # type: ignore[arg-type]


# --- project CRUD ---

async def test_create_project_caches_and_uploads(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    p = _project(name="alpha")
    await adapter.create_project(p)
    fetched = await adapter.get_project(p.id)
    assert fetched.id == p.id
    assert fetched.name == "alpha"
    assert store.upload_count == 1


async def test_create_project_duplicate_raises_conflict(adapter: BlobAdapter) -> None:
    p = _project()
    await adapter.create_project(p)
    with pytest.raises(ConflictError):
        await adapter.create_project(p)


async def test_create_project_unknown_parent_raises(adapter: BlobAdapter) -> None:
    p = _project(parent_id=new_project_id())
    with pytest.raises(NotFoundError):
        await adapter.create_project(p)


async def test_update_project_renames(
    adapter: BlobAdapter, store: _FakeBlobStore
) -> None:
    p = _project(name="old")
    await adapter.create_project(p)
    renamed = Project(
        id=p.id,
        name="new",
        parent_id=p.parent_id,
        archived=p.archived,
        created_at=p.created_at,
        updated_at=_now(),
    )
    await adapter.update_project(renamed)
    fetched = await adapter.get_project(p.id)
    assert fetched.name == "new"
    assert store.upload_count == 2


async def test_update_project_missing_raises(adapter: BlobAdapter) -> None:
    p = _project()
    with pytest.raises(NotFoundError):
        await adapter.update_project(p)


async def test_update_project_cycle_raises(adapter: BlobAdapter) -> None:
    p1 = _project(name="p1")
    p2 = _project(name="p2", parent_id=p1.id)
    p3 = _project(name="p3", parent_id=p2.id)
    await adapter.create_project(p1)
    await adapter.create_project(p2)
    await adapter.create_project(p3)
    # setting p1's parent to p3 creates a cycle: p1 -> p3 -> p2 -> p1
    cyclic = Project(
        id=p1.id,
        name=p1.name,
        parent_id=p3.id,
        archived=p1.archived,
        created_at=p1.created_at,
        updated_at=_now(),
    )
    with pytest.raises(CycleError):
        await adapter.update_project(cyclic)


async def test_archive_project(adapter: BlobAdapter) -> None:
    p = _project()
    await adapter.create_project(p)
    await adapter.archive_project(p.id)
    projects = await adapter.list_projects(include_archived=False)
    assert all(pr.id != p.id for pr in projects)
    projects_inc = await adapter.list_projects(include_archived=True)
    assert any(pr.id == p.id for pr in projects_inc)


async def test_archive_project_missing_raises(adapter: BlobAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_project(ProjectId(new_project_id()))


async def test_get_project_missing_raises(adapter: BlobAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_project(ProjectId(new_project_id()))


async def test_list_projects_filters_archived(adapter: BlobAdapter) -> None:
    active = _project(name="active")
    archived = _project(name="archived")
    await adapter.create_project(active)
    await adapter.create_project(archived)
    await adapter.archive_project(archived.id)
    visible = await adapter.list_projects()
    ids = {p.id for p in visible}
    assert active.id in ids
    assert archived.id not in ids


# --- tags ---

async def test_get_or_create_tag_idempotent(adapter: BlobAdapter) -> None:
    t1 = await adapter.get_or_create_tag("urgent")
    t2 = await adapter.get_or_create_tag("urgent")
    assert t1.id == t2.id
    tags = await adapter.list_tags()
    names = [t.name for t in tags]
    assert names.count("urgent") == 1


# --- dependencies ---

async def test_add_dependency_and_list(adapter: BlobAdapter) -> None:
    blocker = _item(title="blocker")
    blocked = _item(title="blocked")
    await adapter.create_item(blocker)
    await adapter.create_item(blocked)
    await adapter.add_dependency(blocker.id, blocked.id)
    assert blocker.id in await adapter.list_blockers(blocked.id)
    assert blocked.id in await adapter.list_blocked_by_item(blocker.id)


async def test_self_dependency_raises(adapter: BlobAdapter) -> None:
    item = _item()
    await adapter.create_item(item)
    with pytest.raises(CycleError):
        await adapter.add_dependency(item.id, item.id)


async def test_dependency_cycle_raises(adapter: BlobAdapter) -> None:
    a = _item(title="a")
    b = _item(title="b")
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.add_dependency(a.id, b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(b.id, a.id)


async def test_remove_dependency(adapter: BlobAdapter) -> None:
    a = _item(title="a")
    b = _item(title="b")
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.add_dependency(a.id, b.id)
    await adapter.remove_dependency(a.id, b.id)
    assert await adapter.list_blockers(b.id) == []


async def test_missing_item_dependency_raises(adapter: BlobAdapter) -> None:
    real = _item()
    await adapter.create_item(real)
    ghost = ItemId(new_item_id())
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(ghost, real.id)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(real.id, ghost)
