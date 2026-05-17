from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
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


@pytest.fixture
def adapter(tmp_path: Path):
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    a.open()
    a.migrate()
    yield a
    a.close()


def test_create_and_get_project(adapter: SQLiteAdapter) -> None:
    p = _project(name="Work")
    adapter.create_project(p)
    assert adapter.get_project(p.id) == p


def test_get_missing_project(adapter: SQLiteAdapter) -> None:
    with pytest.raises(NotFoundError):
        adapter.get_project(new_project_id())


def test_list_projects_excludes_archived_by_default(adapter: SQLiteAdapter) -> None:
    a = _project(name="A")
    b = _project(name="B", archived=True)
    adapter.create_project(a)
    adapter.create_project(b)
    names = [p.name for p in adapter.list_projects()]
    assert "A" in names
    assert "B" not in names
    assert "B" in [p.name for p in adapter.list_projects(include_archived=True)]


def test_update_project_cycle_rejected(adapter: SQLiteAdapter) -> None:
    parent = _project(name="P")
    child = _project(name="C", parent_id=parent.id)
    adapter.create_project(parent)
    adapter.create_project(child)
    cycled = Project(
        id=parent.id,
        name=parent.name,
        parent_id=child.id,
        archived=False,
        created_at=parent.created_at,
        updated_at=_now(),
    )
    with pytest.raises(CycleError):
        adapter.update_project(cycled)


def test_archive_project(adapter: SQLiteAdapter) -> None:
    p = _project(name="P")
    adapter.create_project(p)
    adapter.archive_project(p.id)
    assert adapter.get_project(p.id).archived is True
