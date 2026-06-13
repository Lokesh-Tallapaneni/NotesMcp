"""Tests for GitHubAdapter cache-only read methods."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import Item, ItemQuery, Project

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict = dict(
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
    base.update(overrides)
    return Item(**base)


def _project(**overrides: object) -> Project:
    base: dict = dict(
        id=new_project_id(),
        name="P",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(overrides)
    return Project(**base)


def _issue_payload(**overrides: object) -> dict:
    base = {
        "number": 1,
        "title": "t",
        "body": "",
        "state": "open",
        "closed_at": None,
        "milestone": None,
        "labels": [],
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }
    base.update(overrides)
    return base


def _milestone_payload(**overrides: object) -> dict:
    base = {
        "id": 1000,
        "number": 1,
        "title": "P",
        "state": "open",
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }
    base.update(overrides)
    return base


async def _create_item(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter, num: int, **kw: object
) -> Item:
    item = _item(**kw)
    respx_mock.post("/repos/o/r/issues", name=f"create-i-{num}").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=num, title=item.title))
    )
    await adapter.create_item(item)
    return item


async def test_get_item_returns_item(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    item = await _create_item(adapter, respx_mock, 1, title="hello")
    got = await adapter.get_item(item.id)
    assert got.id == item.id
    assert got.title == "hello"
    assert got.is_task is True


async def test_get_item_missing_raises(adapter: GitHubAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(ItemId(new_item_id()))


async def test_find_items_excludes_archived_by_default(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    a = await _create_item(adapter, respx_mock, 1)
    b = await _create_item(adapter, respx_mock, 2)
    await adapter.archive_item(b.id)
    results = await adapter.find_items(ItemQuery())
    ids = {it.id for it in results}
    assert a.id in ids
    assert b.id not in ids


async def test_find_items_is_task_false_returns_empty(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    await _create_item(adapter, respx_mock, 1)
    results = await adapter.find_items(ItemQuery(is_task=False))
    assert results == []


async def test_find_items_done_filter(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    open_item = await _create_item(adapter, respx_mock, 1)
    closed_item = await _create_item(adapter, respx_mock, 2)
    respx_mock.patch("/repos/o/r/issues/2", name="close").mock(
        return_value=httpx.Response(
            200, json=_issue_payload(number=2, state="closed", closed_at="2026-05-18T13:00:00Z")
        )
    )
    await adapter.update_item(replace(closed_item, done=True, done_at=_now()))
    done = await adapter.find_items(ItemQuery(done=True))
    not_done = await adapter.find_items(ItemQuery(done=False))
    assert {it.id for it in done} == {closed_item.id}
    assert open_item.id in {it.id for it in not_done}


async def test_search_returns_matches(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    await _create_item(adapter, respx_mock, 1, title="redis fix")
    await _create_item(adapter, respx_mock, 2, title="postgres upgrade")
    results = await adapter.search("redis")
    titles = [it.title for it in results]
    assert "redis fix" in titles
    assert "postgres upgrade" not in titles


async def test_get_project_returns_project(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    project = _project()
    respx_mock.post("/repos/o/r/milestones", name="create").mock(
        return_value=httpx.Response(201, json=_milestone_payload(number=3, title=project.name))
    )
    await adapter.create_project(project)
    got = await adapter.get_project(project.id)
    assert got.id == project.id
    assert got.name == project.name


async def test_get_project_missing_raises(adapter: GitHubAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_project(ProjectId(new_project_id()))


async def test_list_projects_filters_archived(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    p1 = _project(name="A")
    p2 = _project(name="B")
    # Use side_effect to serve sequential responses from the same POST route.
    respx_mock.post("/repos/o/r/milestones").mock(
        side_effect=[
            httpx.Response(201, json=_milestone_payload(number=5, title="A")),
            httpx.Response(201, json=_milestone_payload(number=6, title="B")),
        ]
    )
    await adapter.create_project(p1)
    await adapter.create_project(p2)
    respx_mock.patch("/repos/o/r/milestones/6", name="close-p2").mock(
        return_value=httpx.Response(
            200, json=_milestone_payload(number=6, title="B", state="closed")
        )
    )
    await adapter.archive_project(p2.id)
    active = await adapter.list_projects()
    all_ = await adapter.list_projects(include_archived=True)
    assert {p.id for p in active} == {p1.id}
    assert {p.id for p in all_} == {p1.id, p2.id}


async def test_list_tags(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    # Use side_effect for sequential responses from the same POST route.
    respx_mock.post("/repos/o/r/labels").mock(
        side_effect=[
            httpx.Response(201, json={"id": 1, "name": "bug"}),
            httpx.Response(201, json={"id": 2, "name": "feat"}),
        ]
    )
    await adapter.get_or_create_tag("bug")
    await adapter.get_or_create_tag("feat")
    tags = await adapter.list_tags()
    names = {t.name for t in tags}
    assert names == {"bug", "feat"}
