"""Tests for NotionAdapter cache-only read methods."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import Item, ItemQuery, Project

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict[str, Any] = dict(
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
        created_at=_NOW,
        updated_at=_NOW,
        archived=False,
    )
    base.update(overrides)
    return Item(**base)


def _project(**overrides: object) -> Project:
    base: dict[str, Any] = dict(
        id=new_project_id(),
        name="P",
        parent_id=None,
        archived=False,
        created_at=_NOW,
        updated_at=_NOW,
    )
    base.update(overrides)
    return Project(**base)


def _make_create_handler() -> Callable[[httpx.Request], httpx.Response]:
    """Stateful fake for Notion REST endpoints.

    Handles POST /v1/pages and PATCH /v1/pages/{id}.
    """
    counters: dict[str, int] = {"page": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method

        if method == "POST" and path == "/v1/pages":
            counters["page"] += 1
            page_id = f"page-{counters['page']}"
            body = {
                "id": page_id,
                "archived": False,
                "created_time": "2026-05-20T12:00:00.000Z",
                "last_edited_time": "2026-05-20T12:00:00.000Z",
                "properties": {},
            }
            return httpx.Response(200, json=body)

        if method == "PATCH" and path.startswith("/v1/pages/"):
            page_id = path.split("/v1/pages/", 1)[1].rstrip("/")
            body = {
                "id": page_id,
                "archived": False,
                "created_time": "2026-05-20T12:00:00.000Z",
                "last_edited_time": "2026-05-20T12:00:00.000Z",
                "properties": {},
            }
            return httpx.Response(200, json=body)

        return httpx.Response(404, json={"message": "not found"})

    return handler


# ---------------------------------------------------------------------------
# Item reads
# ---------------------------------------------------------------------------


async def test_get_item_returns_item(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.route(method="POST").mock(side_effect=_make_create_handler())
    item = _item(title="hello")
    await adapter.create_item(item)
    got = await adapter.get_item(item.id)
    assert got.id == item.id
    assert got.title == "hello"
    assert got.is_task is True


async def test_get_item_missing_raises(adapter: NotionAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(ItemId(new_item_id()))


async def test_find_items_excludes_archived_by_default(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    handler = _make_create_handler()
    respx_mock.route(method="POST").mock(side_effect=handler)
    respx_mock.route(method="PATCH").mock(side_effect=handler)
    a = _item()
    b = _item()
    await adapter.create_item(a)
    await adapter.create_item(b)
    await adapter.archive_item(b.id)
    results = await adapter.find_items(ItemQuery())
    ids = {it.id for it in results}
    assert a.id in ids
    assert b.id not in ids


async def test_find_items_is_task_false_returns_empty(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.route(method="POST").mock(side_effect=_make_create_handler())
    await adapter.create_item(_item())
    results = await adapter.find_items(ItemQuery(is_task=False))
    assert results == []


async def test_find_items_done_filter(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    handler = _make_create_handler()
    respx_mock.route(method="POST").mock(side_effect=handler)
    respx_mock.route(method="PATCH").mock(side_effect=handler)
    open_item = _item()
    closed_item = _item()
    await adapter.create_item(open_item)
    await adapter.create_item(closed_item)
    await adapter.update_item(replace(closed_item, done=True, done_at=_NOW))
    done = await adapter.find_items(ItemQuery(done=True))
    not_done = await adapter.find_items(ItemQuery(done=False))
    assert {it.id for it in done} == {closed_item.id}
    assert open_item.id in {it.id for it in not_done}


async def test_search_returns_matches(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    handler = _make_create_handler()
    respx_mock.route(method="POST").mock(side_effect=handler)
    item_a = _item(title="redis fix")
    item_b = _item(title="postgres upgrade")
    await adapter.create_item(item_a)
    await adapter.create_item(item_b)
    results = await adapter.search("redis")
    titles = [it.title for it in results]
    assert "redis fix" in titles
    assert "postgres upgrade" not in titles


# ---------------------------------------------------------------------------
# Project reads
# ---------------------------------------------------------------------------


async def test_get_project_returns_project(adapter: NotionAdapter) -> None:
    project = _project(name="My Project")
    await adapter.create_project(project)
    got = await adapter.get_project(project.id)
    assert got.id == project.id
    assert got.name == "My Project"


async def test_get_project_missing_raises(adapter: NotionAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_project(ProjectId(new_project_id()))


async def test_list_projects_filters_archived(adapter: NotionAdapter) -> None:
    p1 = _project(name="Alpha")
    p2 = _project(name="Beta")
    await adapter.create_project(p1)
    await adapter.create_project(p2)
    await adapter.archive_project(p2.id)
    active = await adapter.list_projects()
    all_ = await adapter.list_projects(include_archived=True)
    assert {p.id for p in active} == {p1.id}
    assert {p.id for p in all_} == {p1.id, p2.id}


# ---------------------------------------------------------------------------
# Tag reads
# ---------------------------------------------------------------------------


async def test_list_tags(adapter: NotionAdapter) -> None:
    await adapter.get_or_create_tag("bug")
    await adapter.get_or_create_tag("feat")
    tags = await adapter.list_tags()
    names = {t.name for t in tags}
    assert names == {"bug", "feat"}
