from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import new_project_id
from notesmcp.core.models import Project


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _project(**kw: Any) -> Project:
    base: dict[str, Any] = dict(
        id=new_project_id(),
        name="p",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(kw)
    return Project(**base)


async def test_create_and_get_project(adapter: PostgresAdapter) -> None:
    p = _project(name="Work")
    await adapter.create_project(p)
    fetched = await adapter.get_project(p.id)
    assert fetched.name == "Work"
    assert fetched.archived is False  # real bool, not 0/1


async def test_get_missing_project(adapter: PostgresAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_project(new_project_id())


async def test_list_projects_excludes_archived_by_default(adapter: PostgresAdapter) -> None:
    a = _project(name="A")
    b = _project(name="B", archived=True)
    await adapter.create_project(a)
    await adapter.create_project(b)
    names = [p.name for p in await adapter.list_projects()]
    assert "A" in names
    assert "B" not in names
    assert "B" in [p.name for p in await adapter.list_projects(include_archived=True)]


async def test_create_project_with_missing_parent_raises(adapter: PostgresAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.create_project(_project(parent_id=new_project_id()))


async def test_update_project_cycle_rejected(adapter: PostgresAdapter) -> None:
    parent = _project(name="P")
    child = _project(name="C", parent_id=parent.id)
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


async def test_archive_project(adapter: PostgresAdapter) -> None:
    p = _project(name="P")
    await adapter.create_project(p)
    await adapter.archive_project(p.id)
    assert (await adapter.get_project(p.id)).archived is True
