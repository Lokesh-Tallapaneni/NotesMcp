"""Tests for NotionAdapter project and tag methods (cache-only)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ProjectId, new_project_id
from notesmcp.core.models import Project

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


def _project(**overrides: object) -> Project:
    base: dict = dict(
        id=new_project_id(),
        name="proj",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(overrides)
    return Project(**base)


async def test_create_project_caches(adapter: NotionAdapter) -> None:
    p = _project(name="Work")
    await adapter.create_project(p)
    rows = await adapter._cache.list_project_rows(include_archived=True)
    assert any(r["id"] == p.id and r["name"] == "Work" for r in rows)


async def test_create_project_duplicate_raises_conflict(adapter: NotionAdapter) -> None:
    p = _project()
    await adapter.create_project(p)
    with pytest.raises(ConflictError):
        await adapter.create_project(p)


async def test_create_project_unknown_parent_raises(adapter: NotionAdapter) -> None:
    p = _project(parent_id=ProjectId(new_project_id()))
    with pytest.raises(NotFoundError):
        await adapter.create_project(p)


async def test_update_project_renames(adapter: NotionAdapter) -> None:
    p = _project(name="Before")
    await adapter.create_project(p)
    renamed = Project(
        id=p.id,
        name="After",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    await adapter.update_project(renamed)
    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == p.id)
    assert row["name"] == "After"


async def test_update_project_missing_raises(adapter: NotionAdapter) -> None:
    p = _project()
    with pytest.raises(NotFoundError):
        await adapter.update_project(p)


async def test_update_project_cycle_raises(adapter: NotionAdapter) -> None:
    p1 = _project(name="p1")
    p2 = _project(name="p2")
    p3 = _project(name="p3")
    await adapter.create_project(p1)
    await adapter.create_project(
        Project(
            id=p2.id,
            name="p2",
            parent_id=p1.id,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
    )
    await adapter.create_project(
        Project(
            id=p3.id,
            name="p3",
            parent_id=p2.id,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
    )
    # p1's parent = p3 would create p1->p2->p3->p1
    with pytest.raises(CycleError):
        await adapter.update_project(
            Project(
                id=p1.id,
                name="p1",
                parent_id=p3.id,
                archived=False,
                created_at=_now(),
                updated_at=_now(),
            )
        )


async def test_archive_project_marks_archived(adapter: NotionAdapter) -> None:
    p = _project()
    await adapter.create_project(p)
    await adapter.archive_project(p.id)
    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == p.id)
    assert row["archived"] == 1


async def test_archive_project_missing_raises(adapter: NotionAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_project(ProjectId(new_project_id()))


async def test_get_or_create_tag_creates_and_idempotent(adapter: NotionAdapter) -> None:
    tag1 = await adapter.get_or_create_tag("bug")
    assert tag1.name == "bug"
    assert tag1.id == "nt-tag-bug"
    tag2 = await adapter.get_or_create_tag("bug")
    assert tag2.id == tag1.id
