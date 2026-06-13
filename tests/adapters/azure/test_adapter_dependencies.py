"""Tests for AzureDevOpsAdapter dependency methods."""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 20, 10, 0, tzinfo=UTC)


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


def _make_create_handler() -> object:
    counter = itertools.count(101)

    def handler(request: httpx.Request) -> httpx.Response:
        n = next(counter)
        ops = json.loads(request.content.decode())
        title = next((o["value"] for o in ops if o["path"] == "/fields/System.Title"), "t")
        return httpx.Response(
            200,
            json={
                "id": n,
                "fields": {
                    "System.Title": title,
                    "System.Description": "",
                    "System.State": "To Do",
                    "System.CreatedDate": "2026-05-20T10:00:00Z",
                    "System.ChangedDate": "2026-05-20T10:00:00Z",
                },
            },
        )

    return handler


async def _create(adapter: AzureDevOpsAdapter) -> Item:
    item = _item()
    await adapter.create_item(item)
    return item


async def test_add_dependency_and_list_blockers(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    a = await _create(adapter)
    b = await _create(adapter)
    await adapter.add_dependency(a.id, b.id)
    blockers = await adapter.list_blockers(b.id)
    assert a.id in blockers
    blocked = await adapter.list_blocked_by_item(a.id)
    assert b.id in blocked


async def test_remove_dependency(adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    a = await _create(adapter)
    b = await _create(adapter)
    await adapter.add_dependency(a.id, b.id)
    await adapter.remove_dependency(a.id, b.id)
    assert await adapter.list_blockers(b.id) == []


async def test_self_dependency_raises(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    a = await _create(adapter)
    with pytest.raises(CycleError):
        await adapter.add_dependency(a.id, a.id)


async def test_cycle_raises(adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    a = await _create(adapter)
    b = await _create(adapter)
    await adapter.add_dependency(a.id, b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(b.id, a.id)


async def test_list_blockers_empty_for_unknown_item(adapter: AzureDevOpsAdapter) -> None:
    """list_blockers on an unknown id returns [] (not a NotFoundError)."""
    assert await adapter.list_blockers(ItemId(new_item_id())) == []


async def test_missing_blocker_raises_not_found(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    b = await _create(adapter)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(ItemId(new_item_id()), b.id)


async def test_missing_blocked_raises_not_found(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/wit/workitems/$Task").mock(side_effect=_make_create_handler())
    a = await _create(adapter)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(a.id, ItemId(new_item_id()))
