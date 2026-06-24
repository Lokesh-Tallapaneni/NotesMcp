"""Tests for cache row <-> domain mapping."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.adapters.azure._row import (
    item_to_cache_params,
    project_to_cache_params,
    row_to_item,
    row_to_project,
    row_to_tag,
    tag_to_cache_params,
)
from notesmcp.adapters.azure.cache import _Cache
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


async def _open(tmp_path: Path) -> _Cache:
    c = _Cache(path=tmp_path / "az.db")
    await c.open()
    await c.migrate()
    return c


async def test_row_to_item_open(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i1",
                "az_id": 1,
                "title": "t",
                "body": "b",
                "state": "open",
                "done": 0,
                "closed_at": None,
                "due_at": _now().isoformat(),
                "snoozed_until": None,
                "project_id": None,
                "created_at": _now().isoformat(),
                "updated_at": _now().isoformat(),
                "archived": 0,
            }
        )
        row = await c.get_item_row("i1")
        assert row is not None
        it = row_to_item(row, frozenset())
        assert it.id == ItemId("i1")
        assert it.is_task is True
        assert it.done is False
        assert it.done_at is None
        assert it.due_at == _now()
    finally:
        await c.close()


async def test_row_to_item_done(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_item(
            {
                "id": "i2",
                "az_id": 2,
                "title": "t",
                "body": "",
                "state": "closed",
                "done": 1,
                "closed_at": _now().isoformat(),
                "due_at": None,
                "snoozed_until": None,
                "project_id": None,
                "created_at": _now().isoformat(),
                "updated_at": _now().isoformat(),
                "archived": 0,
            }
        )
        row = await c.get_item_row("i2")
        assert row is not None
        it = row_to_item(row, frozenset({TagId("t1")}))
        assert it.done is True
        assert it.done_at == _now()
        assert it.tag_ids == frozenset({TagId("t1")})
    finally:
        await c.close()


async def test_row_to_project_with_parent(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        await c.upsert_project(
            {
                "id": "p1",
                "az_node_id": 10,
                "az_path": "\\Area\\P1",
                "name": "P1",
                "parent_id": None,
                "archived": 0,
                "created_at": _now().isoformat(),
                "updated_at": _now().isoformat(),
            }
        )
        await c.upsert_project(
            {
                "id": "p2",
                "az_node_id": 11,
                "az_path": "\\Area\\P1\\P2",
                "name": "P2",
                "parent_id": "p1",
                "archived": 0,
                "created_at": _now().isoformat(),
                "updated_at": _now().isoformat(),
            }
        )
        rows = await c.list_project_rows()
        rows_by_id = {r["id"]: r for r in rows}
        proj = row_to_project(rows_by_id["p2"])
        assert proj.parent_id == ProjectId("p1")
    finally:
        await c.close()


async def test_item_to_cache_params_round_trip(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        item = Item(
            id=ItemId("i3"),
            title="t",
            body="b",
            is_task=True,
            done=False,
            done_at=None,
            due_at=_now(),
            snoozed_until=None,
            project_id=None,
            tag_ids=frozenset(),
            created_at=_now(),
            updated_at=_now(),
            archived=False,
            source="azure",
        )
        params = item_to_cache_params(
            item,
            az_id=3,
            state="open",
            done=False,
            closed_at=None,
        )
        await c.upsert_item(params)
        row = await c.get_item_row("i3")
        assert row is not None
        assert row_to_item(row, frozenset()) == item
    finally:
        await c.close()


async def test_project_to_cache_params_round_trip(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        project = Project(
            id=ProjectId("p3"),
            name="Proj",
            parent_id=None,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
        params = project_to_cache_params(project, az_node_id=20, az_path="\\Area\\Proj")
        await c.upsert_project(params)
        rows = await c.list_project_rows()
        assert len(rows) == 1
        assert row_to_project(rows[0]) == project
    finally:
        await c.close()


async def test_tag_round_trip(tmp_path: Path) -> None:
    c = await _open(tmp_path)
    try:
        tag = Tag(id=TagId("tg1"), name="bug")
        await c.upsert_tag(tag_to_cache_params(tag))
        rows = await c.list_tag_rows()
        assert row_to_tag(rows[0]) == tag
    finally:
        await c.close()
