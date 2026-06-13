"""Tests for TodoistAdapter cache-only read methods."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote_plus

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import Item, ItemQuery, Project

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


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


def _make_sync_side_effect() -> Callable[[httpx.Request], httpx.Response]:
    """Stateful fake for the Todoist /api/v1/sync endpoint.

    Handles item_add, item_complete, item_uncomplete, item_update,
    project_add, project_update, project_archive, label_add.
    """
    counter: dict[str, int] = {"item_n": 0, "project_n": 0, "label_n": 0}
    state: dict[str, dict[str, dict[str, Any]]] = {"items": {}, "projects": {}, "labels": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        form: dict[str, str] = {}
        for chunk in request.content.decode().split("&"):
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        commands = json.loads(form.get("commands", "[]"))
        items_out: list[dict[str, Any]] = []
        projects_out: list[dict[str, Any]] = []
        labels_out: list[dict[str, Any]] = []
        temp_id_mapping: dict[str, str] = {}
        sync_status: dict[str, Any] = {}

        for cmd in commands:
            t = cmd["type"]
            if t == "item_add":
                counter["item_n"] += 1
                td = f"ti-{counter['item_n']}"
                item: dict[str, Any] = {
                    "id": td,
                    "content": cmd["args"].get("content", ""),
                    "description": cmd["args"].get("description", ""),
                    "checked": False,
                    "completed_at": None,
                    "due": None,
                    "project_id": cmd["args"].get("project_id"),
                    "priority": cmd["args"].get("priority", 1),
                    "added_at": "2026-05-19T12:00:00.000000Z",
                    "updated_at": "2026-05-19T12:00:00.000000Z",
                    "section_id": None,
                    "parent_id": None,
                    "labels": cmd["args"].get("labels", []),
                }
                state["items"][td] = item
                items_out.append(item)
                temp_id_mapping[cmd["temp_id"]] = td
                sync_status[cmd["uuid"]] = "ok"
            elif t == "item_complete":
                td = cmd["args"]["id"]
                item = state["items"].setdefault(td, {"id": td})
                item["checked"] = True
                item["completed_at"] = "2026-05-19T13:00:00.000000Z"
                items_out.append(item)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "item_uncomplete":
                td = cmd["args"]["id"]
                item = state["items"].setdefault(td, {"id": td})
                item["checked"] = False
                item["completed_at"] = None
                items_out.append(item)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "item_update":
                td = cmd["args"]["id"]
                item = state["items"].setdefault(td, {"id": td})
                if "content" in cmd["args"]:
                    item["content"] = cmd["args"]["content"]
                items_out.append(item)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "project_add":
                counter["project_n"] += 1
                td = f"tp-{counter['project_n']}"
                proj: dict[str, Any] = {
                    "id": td,
                    "name": cmd["args"]["name"],
                    "parent_id": cmd["args"].get("parent_id"),
                    "is_archived": bool(cmd["args"].get("is_archived")),
                    "added_at": "2026-05-19T12:00:00.000000Z",
                    "updated_at": "2026-05-19T12:00:00.000000Z",
                }
                state["projects"][td] = proj
                projects_out.append(proj)
                temp_id_mapping[cmd["temp_id"]] = td
                sync_status[cmd["uuid"]] = "ok"
            elif t == "project_update":
                td = cmd["args"]["id"]
                proj = state["projects"].setdefault(
                    td,
                    {
                        "id": td,
                        "name": cmd["args"]["name"],
                        "parent_id": None,
                        "is_archived": False,
                        "added_at": "2026-05-19T12:00:00.000000Z",
                        "updated_at": "2026-05-19T12:00:00.000000Z",
                    },
                )
                proj["name"] = cmd["args"]["name"]
                projects_out.append(proj)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "project_archive":
                td = cmd["args"]["id"]
                proj = state["projects"].get(td) or {
                    "id": td,
                    "name": "?",
                    "parent_id": None,
                    "added_at": "2026-05-19T12:00:00.000000Z",
                    "updated_at": "2026-05-19T12:00:00.000000Z",
                }
                proj["is_archived"] = True
                projects_out.append(proj)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "label_add":
                counter["label_n"] += 1
                td = f"tl-{counter['label_n']}"
                lbl: dict[str, Any] = {"id": td, "name": cmd["args"]["name"]}
                state["labels"][td] = lbl
                labels_out.append(lbl)
                temp_id_mapping[cmd["temp_id"]] = td
                sync_status[cmd["uuid"]] = "ok"

        return httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": items_out,
                "projects": projects_out,
                "labels": labels_out,
                "sections": [],
                "temp_id_mapping": temp_id_mapping,
                "sync_status": sync_status,
            },
        )

    return handler


async def _create_item(adapter: TodoistAdapter, mock: respx.MockRouter, **kw: object) -> Item:
    item = _item(**kw)
    mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    await adapter.create_item(item)
    return item


# ---------------------------------------------------------------------------
# Item reads
# ---------------------------------------------------------------------------


async def test_get_item_returns_item(adapter: TodoistAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    item = _item(title="hello")
    await adapter.create_item(item)
    got = await adapter.get_item(item.id)
    assert got.id == item.id
    assert got.title == "hello"
    assert got.is_task is True


async def test_get_item_missing_raises(adapter: TodoistAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_item(ItemId(new_item_id()))


async def test_find_items_excludes_archived_by_default(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    handler = _make_sync_side_effect()
    respx_mock.post("/api/v1/sync").mock(side_effect=handler)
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
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    await adapter.create_item(_item())
    results = await adapter.find_items(ItemQuery(is_task=False))
    assert results == []


async def test_find_items_done_filter(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    handler = _make_sync_side_effect()
    respx_mock.post("/api/v1/sync").mock(side_effect=handler)
    open_item = _item()
    closed_item = _item()
    await adapter.create_item(open_item)
    await adapter.create_item(closed_item)
    from dataclasses import replace

    await adapter.update_item(replace(closed_item, done=True, done_at=_NOW))
    done = await adapter.find_items(ItemQuery(done=True))
    not_done = await adapter.find_items(ItemQuery(done=False))
    assert {it.id for it in done} == {closed_item.id}
    assert open_item.id in {it.id for it in not_done}


async def test_search_returns_matches(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    handler = _make_sync_side_effect()
    respx_mock.post("/api/v1/sync").mock(side_effect=handler)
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


async def test_get_project_returns_project(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="My Project")
    await adapter.create_project(project)
    got = await adapter.get_project(project.id)
    assert got.id == project.id
    assert got.name == "My Project"


async def test_get_project_missing_raises(adapter: TodoistAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.get_project(ProjectId(new_project_id()))


async def test_list_projects_filters_archived(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    p1 = _project(name="A")
    p2 = _project(name="B")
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


async def test_list_tags(adapter: TodoistAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    await adapter.get_or_create_tag("bug")
    await adapter.get_or_create_tag("feat")
    tags = await adapter.list_tags()
    names = {t.name for t in tags}
    assert names == {"bug", "feat"}
