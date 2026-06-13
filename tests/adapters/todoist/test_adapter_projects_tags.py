"""Tests for TodoistAdapter project write methods and get_or_create_tag."""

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
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ProjectId, new_project_id
from notesmcp.core.models import Project

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


def _project(**overrides: object) -> Project:
    base: dict[str, Any] = dict(
        id=new_project_id(),
        name="Test Project",
        parent_id=None,
        archived=False,
        created_at=_NOW,
        updated_at=_NOW,
    )
    base.update(overrides)
    return Project(**base)


def _make_sync_side_effect() -> Callable[[httpx.Request], httpx.Response]:
    counter: dict[str, int] = {"n": 0, "label_n": 0}
    state: dict[str, dict[str, Any]] = {"projects": {}, "labels": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        form: dict[str, str] = {}
        for chunk in request.content.decode().split("&"):
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        commands = json.loads(form.get("commands", "[]"))
        projects_out: list[dict[str, Any]] = []
        labels_out: list[dict[str, Any]] = []
        temp_id_mapping: dict[str, str] = {}
        sync_status: dict[str, Any] = {}
        for cmd in commands:
            t = cmd["type"]
            if t == "project_add":
                counter["n"] += 1
                td = f"tp-{counter['n']}"
                p: dict[str, Any] = {
                    "id": td,
                    "name": cmd["args"]["name"],
                    "parent_id": cmd["args"].get("parent_id"),
                    "is_archived": bool(cmd["args"].get("is_archived")),
                    "added_at": "2026-05-19T12:00:00.000000Z",
                    "updated_at": "2026-05-19T12:00:00.000000Z",
                }
                state["projects"][td] = p
                projects_out.append(p)
                temp_id_mapping[cmd["temp_id"]] = td
                sync_status[cmd["uuid"]] = "ok"
            elif t == "project_update":
                td = cmd["args"]["id"]
                p = state["projects"].setdefault(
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
                p["name"] = cmd["args"]["name"]
                projects_out.append(p)
                sync_status[cmd["uuid"]] = "ok"
            elif t == "project_archive":
                td = cmd["args"]["id"]
                p = state["projects"].get(td) or {
                    "id": td,
                    "name": "?",
                    "parent_id": None,
                    "added_at": "2026-05-19T12:00:00.000000Z",
                    "updated_at": "2026-05-19T12:00:00.000000Z",
                }
                p["is_archived"] = True
                projects_out.append(p)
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
                "items": [],
                "projects": projects_out,
                "labels": labels_out,
                "sections": [],
                "temp_id_mapping": temp_id_mapping,
                "sync_status": sync_status,
            },
        )

    return handler


async def test_create_project_posts_command_and_caches(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="My Project")
    await adapter.create_project(project)
    rows = await adapter._cache.list_project_rows(include_archived=True)
    assert any(r["id"] == project.id and r["name"] == "My Project" for r in rows)


async def test_create_project_with_parent_resolves_td_id(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    sent_parent_td_ids: list[str | None] = []
    handler = _make_sync_side_effect()

    def capturing_handler(request: httpx.Request) -> httpx.Response:
        form: dict[str, str] = {}
        for chunk in request.content.decode().split("&"):
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        commands = json.loads(form.get("commands", "[]"))
        for cmd in commands:
            if cmd["type"] == "project_add":
                sent_parent_td_ids.append(cmd["args"].get("parent_id"))
        return handler(request)

    respx_mock.post("/api/v1/sync").mock(side_effect=capturing_handler)

    parent = _project(name="Parent")
    await adapter.create_project(parent)
    parent_td_id = await adapter._cache.get_project_td_id(parent.id)
    assert parent_td_id is not None

    child = _project(name="Child", parent_id=parent.id)
    await adapter.create_project(child)

    # Second project_add should have sent the parent's td_id
    assert sent_parent_td_ids[1] == parent_td_id
    rows = await adapter._cache.list_project_rows(include_archived=True)
    child_row = next(r for r in rows if r["id"] == child.id)
    assert child_row["parent_id"] == parent.id  # service id wins


async def test_create_project_with_unknown_parent_raises_not_found(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="Orphan", parent_id=ProjectId(new_project_id()))
    with pytest.raises(NotFoundError):
        await adapter.create_project(project)


async def test_create_project_duplicate_id_raises_conflict(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="Dup")
    await adapter.create_project(project)
    with pytest.raises(ConflictError):
        await adapter.create_project(project)


async def test_update_project_patches_and_caches(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="Old Name")
    await adapter.create_project(project)

    from dataclasses import replace

    updated = replace(project, name="New Name")
    await adapter.update_project(updated)

    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == project.id)
    assert row["name"] == "New Name"


async def test_update_project_missing_raises_not_found(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="Ghost")
    with pytest.raises(NotFoundError):
        await adapter.update_project(project)


async def test_update_project_with_parent_cycle_raises_cycle_error(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())

    from dataclasses import replace

    p1 = _project(name="P1")
    await adapter.create_project(p1)

    p2 = _project(name="P2", parent_id=p1.id)
    await adapter.create_project(p2)

    p3 = _project(name="P3", parent_id=p2.id)
    await adapter.create_project(p3)

    # Updating p1 to have parent=p3 would create a cycle p1->p2->p3->p1
    p1_cycled = replace(p1, parent_id=p3.id)
    with pytest.raises(CycleError):
        await adapter.update_project(p1_cycled)


async def test_archive_project_sends_command_and_marks_archived(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    project = _project(name="To Archive")
    await adapter.create_project(project)

    await adapter.archive_project(project.id)

    rows = await adapter._cache.list_project_rows(include_archived=True)
    row = next(r for r in rows if r["id"] == project.id)
    assert row["archived"] == 1


async def test_archive_project_missing_raises_not_found(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    with pytest.raises(NotFoundError):
        await adapter.archive_project(ProjectId(new_project_id()))


async def test_get_or_create_tag_creates_label_via_sync(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync").mock(side_effect=_make_sync_side_effect())
    tag = await adapter.get_or_create_tag("work")
    assert tag.name == "work"
    assert tag.id.startswith("td-label-")


async def test_get_or_create_tag_idempotent(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    call_count = 0
    handler = _make_sync_side_effect()

    def counting_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return handler(request)

    respx_mock.post("/api/v1/sync").mock(side_effect=counting_handler)
    tag1 = await adapter.get_or_create_tag("focus")
    count_after_first = call_count
    tag2 = await adapter.get_or_create_tag("focus")
    assert tag1.id == tag2.id
    assert call_count == count_after_first  # no additional API call


async def test_get_or_create_tag_synthetic_priority_does_not_call_api(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    def _fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected /sync call: {request.content}")

    respx_mock.post("/api/v1/sync").mock(side_effect=_fail_if_called)
    tag = await adapter.get_or_create_tag("p1")
    assert tag.id == "td-tag-p1"
    assert tag.name == "p1"


async def test_get_or_create_tag_synthetic_section_does_not_call_api(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    def _fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected /sync call: {request.content}")

    respx_mock.post("/api/v1/sync").mock(side_effect=_fail_if_called)
    tag = await adapter.get_or_create_tag("section:Work")
    assert tag.id == "td-tag-section:Work"
    assert tag.name == "section:Work"


async def test_create_project_caches_without_entity_echo(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: the live Todoist v1 API returns only temp_id_mapping +
    sync_status on writes — never the created project. The cache row must be
    built from the domain object, not from an echoed `projects` array."""
    project = _project(name="No Echo Project")

    def handler(request: httpx.Request) -> httpx.Response:
        form: dict[str, str] = {}
        for chunk in request.content.decode().split("&"):
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        commands = json.loads(form.get("commands", "[]"))
        cmd = commands[0]
        # Bare v1 write response: empty resource arrays.
        return httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {cmd["temp_id"]: "td-proj-noecho"},
                "sync_status": {cmd["uuid"]: "ok"},
            },
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handler)
    await adapter.create_project(project)
    got = await adapter.get_project(project.id)
    assert got.id == project.id
    assert got.name == "No Echo Project"
    assert await adapter._cache.get_project_td_id(project.id) == "td-proj-noecho"
