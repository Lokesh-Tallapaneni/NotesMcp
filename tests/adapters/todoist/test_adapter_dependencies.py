"""Tests for TodoistAdapter dependency methods."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import unquote_plus

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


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


def _make_sync_side_effect() -> object:
    counter: dict[str, int] = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        form: dict[str, str] = {}
        for chunk in request.content.decode().split("&"):
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        commands = json.loads(form.get("commands", "[]"))
        td_id = f"td-{counter['n']}"
        items = []
        temp_id_mapping: dict[str, str] = {}
        sync_status: dict[str, str] = {}
        for cmd in commands:
            if cmd["type"] == "item_add":
                temp_id_mapping[cmd["temp_id"]] = td_id
                items.append(
                    {
                        "id": td_id,
                        "content": cmd["args"]["content"],
                        "description": cmd["args"].get("description", ""),
                        "checked": False,
                        "completed_at": None,
                        "due": None,
                        "project_id": None,
                        "priority": 1,
                        "added_at": "2026-05-19T12:00:00.000000Z",
                        "updated_at": "2026-05-19T12:00:00.000000Z",
                        "section_id": None,
                        "parent_id": None,
                        "labels": [],
                    }
                )
                sync_status[cmd["uuid"]] = "ok"
        return httpx.Response(
            200,
            json={
                "sync_token": f"t{counter['n']}",
                "full_sync": False,
                "items": items,
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": temp_id_mapping,
                "sync_status": sync_status,
            },
        )

    return handler


async def _create(adapter: TodoistAdapter, n: int) -> Item:
    item = _item()
    await adapter.create_item(item)
    return item


async def test_add_dependency_and_list_blockers(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    a = await _create(adapter, 1)
    b = await _create(adapter, 2)
    await adapter.add_dependency(a.id, b.id)
    blockers = await adapter.list_blockers(b.id)
    assert a.id in blockers
    blocked = await adapter.list_blocked_by_item(a.id)
    assert b.id in blocked


async def test_remove_dependency(adapter: TodoistAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    a = await _create(adapter, 3)
    b = await _create(adapter, 4)
    await adapter.add_dependency(a.id, b.id)
    await adapter.remove_dependency(a.id, b.id)
    assert await adapter.list_blockers(b.id) == []


async def test_self_dependency_raises(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    a = await _create(adapter, 5)
    with pytest.raises(CycleError):
        await adapter.add_dependency(a.id, a.id)


async def test_cycle_raises(adapter: TodoistAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    a = await _create(adapter, 6)
    b = await _create(adapter, 7)
    await adapter.add_dependency(a.id, b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(b.id, a.id)


async def test_list_blockers_empty_for_unknown_item(adapter: TodoistAdapter) -> None:
    """list_blockers on an unknown id returns [] (not a NotFoundError)."""
    assert await adapter.list_blockers(ItemId(new_item_id())) == []


async def test_missing_blocker_raises_not_found(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    b = await _create(adapter, 8)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(ItemId(new_item_id()), b.id)


async def test_missing_blocked_raises_not_found(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=_make_sync_side_effect())
    a = await _create(adapter, 9)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(a.id, ItemId(new_item_id()))
