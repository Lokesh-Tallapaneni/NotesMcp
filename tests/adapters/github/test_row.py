"""Tests for cache row ↔ domain mapping."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from notesmcp.adapters.github._constants import IssueState
from notesmcp.adapters.github._row import (
    item_to_cache_params,
    project_to_cache_params,
    row_to_item,
    row_to_project,
    row_to_tag,
    tag_to_cache_params,
)
from notesmcp.adapters.github.cache import _Cache
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[_Cache]:
    c = _Cache(path=tmp_path / "gh.db")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_row_to_item_open_state(cache: _Cache) -> None:
    await cache.upsert_item(
        {
            "id": "i-1",
            "gh_number": 7,
            "title": "hi",
            "body": "body",
            "state": "open",
            "closed_at": None,
            "due_at": _now().isoformat(),
            "snoozed_until": None,
            "project_id": None,
            "created_at": _now().isoformat(),
            "updated_at": _now().isoformat(),
            "archived": 0,
            "etag": 'W/"x"',
        }
    )
    row = await cache.get_item_row("i-1")
    assert row is not None
    item = row_to_item(row, frozenset())
    assert item.id == ItemId("i-1")
    assert item.is_task is True
    assert item.done is False
    assert item.done_at is None
    assert item.due_at == _now()
    assert item.archived is False


async def test_row_to_item_closed_state_sets_done_and_done_at(cache: _Cache) -> None:
    closed = _now().isoformat()
    await cache.upsert_item(
        {
            "id": "i-2",
            "gh_number": 8,
            "title": "x",
            "body": "",
            "state": "closed",
            "closed_at": closed,
            "due_at": None,
            "snoozed_until": None,
            "project_id": None,
            "created_at": closed,
            "updated_at": closed,
            "archived": 1,
            "etag": None,
        }
    )
    row = await cache.get_item_row("i-2")
    assert row is not None
    item = row_to_item(row, frozenset({TagId("t-1")}))
    assert item.done is True
    assert item.done_at == _now()
    assert item.archived is True
    assert item.tag_ids == frozenset({TagId("t-1")})


async def test_item_to_cache_params_round_trips(cache: _Cache) -> None:
    item = Item(
        id=ItemId("i-3"),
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
        source="github",
    )
    params = item_to_cache_params(
        item, gh_number=9, state=IssueState.OPEN, closed_at=None, etag=None
    )
    await cache.upsert_item(params)
    row = await cache.get_item_row("i-3")
    assert row is not None
    round_trip = row_to_item(row, frozenset())
    assert round_trip == item


async def test_row_to_project_always_flat(cache: _Cache) -> None:
    await cache.upsert_project(
        {
            "id": "p-1",
            "gh_milestone_id": 42,
            "name": "M",
            "parent_id": None,
            "archived": 0,
            "created_at": _now().isoformat(),
            "updated_at": _now().isoformat(),
        }
    )
    rows = await cache.list_project_rows()
    assert len(rows) == 1
    project = row_to_project(rows[0])
    assert project.parent_id is None
    assert project.id == ProjectId("p-1")
    assert project.name == "M"


async def test_project_to_cache_params_round_trips(cache: _Cache) -> None:
    project = Project(
        id=ProjectId("p-2"),
        name="N",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    params = project_to_cache_params(project, gh_milestone_id=99)
    await cache.upsert_project(params)
    rows = await cache.list_project_rows()
    assert len(rows) == 1
    assert row_to_project(rows[0]) == project


async def test_tag_round_trip(cache: _Cache) -> None:
    tag = Tag(id=TagId("t-1"), name="bug")
    await cache.upsert_tag(tag_to_cache_params(tag, gh_label_id=11))
    rows = await cache.list_tag_rows()
    assert len(rows) == 1
    assert row_to_tag(rows[0]) == tag


@pytest.mark.parametrize(
    ("state", "expected_done"),
    [(IssueState.OPEN, False), (IssueState.CLOSED, True)],
)
async def test_row_to_item_done_derives_from_issue_state(
    cache: _Cache, state: IssueState, expected_done: bool
) -> None:
    closed_iso = _now().isoformat() if expected_done else None
    await cache.upsert_item(
        {
            "id": f"i-{state.value}",
            "gh_number": 100,
            "title": "t",
            "body": "",
            "state": state.value,
            "closed_at": closed_iso,
            "due_at": None,
            "snoozed_until": None,
            "project_id": None,
            "created_at": _now().isoformat(),
            "updated_at": _now().isoformat(),
            "archived": 0,
            "etag": None,
        }
    )
    row = await cache.get_item_row(f"i-{state.value}")
    assert row is not None
    item = row_to_item(row, frozenset())
    assert item.done is expected_done
    assert (item.done_at is not None) is expected_done
