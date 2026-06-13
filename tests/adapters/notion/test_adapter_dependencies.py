"""Tests for NotionAdapter dependency methods."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio

# Module-level counter so nt_id stays unique across all tests in this module.
_page_counter = count(1)


def _now() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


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


def _page_response() -> httpx.Response:
    return httpx.Response(200, json={"id": f"page-{next(_page_counter)}"})


async def _create(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> Item:
    item = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(item)
    return item


async def test_add_dependency_and_list_blockers(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    a = _item()
    b = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(a)
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(b)
    await adapter.add_dependency(a.id, b.id)
    blockers = await adapter.list_blockers(b.id)
    assert a.id in blockers
    blocked = await adapter.list_blocked_by_item(a.id)
    assert b.id in blocked


async def test_remove_dependency(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    a = _item()
    b = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(a)
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(b)
    await adapter.add_dependency(a.id, b.id)
    await adapter.remove_dependency(a.id, b.id)
    assert await adapter.list_blockers(b.id) == []


async def test_self_dependency_raises(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    a = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(a)
    with pytest.raises(CycleError):
        await adapter.add_dependency(a.id, a.id)


async def test_cycle_raises(adapter: NotionAdapter, respx_mock: respx.MockRouter) -> None:
    a = _item()
    b = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(a)
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(b)
    await adapter.add_dependency(a.id, b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(b.id, a.id)


async def test_list_blockers_empty_for_unknown_item(adapter: NotionAdapter) -> None:
    """list_blockers on an unknown id returns [] (not a NotFoundError)."""
    assert await adapter.list_blockers(ItemId(new_item_id())) == []


async def test_missing_blocker_raises_not_found(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    b = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(b)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(ItemId(new_item_id()), b.id)


async def test_missing_blocked_raises_not_found(
    adapter: NotionAdapter, respx_mock: respx.MockRouter
) -> None:
    a = _item()
    respx_mock.post("/v1/pages").mock(return_value=_page_response())
    await adapter.create_item(a)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(a.id, ItemId(new_item_id()))
