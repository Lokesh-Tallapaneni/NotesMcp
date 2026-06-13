"""Tests for GitHubAdapter dependency methods."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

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


async def _create(adapter: GitHubAdapter, respx_mock: respx.MockRouter, num: int) -> Item:
    item = _item()
    respx_mock.post("/repos/o/r/issues", name=f"create-{num}").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=num))
    )
    await adapter.create_item(item)
    return item


async def test_add_dependency_and_list_blockers(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    a = await _create(adapter, respx_mock, 1)
    b = await _create(adapter, respx_mock, 2)
    await adapter.add_dependency(a.id, b.id)
    blockers = await adapter.list_blockers(b.id)
    assert a.id in blockers
    blocked = await adapter.list_blocked_by_item(a.id)
    assert b.id in blocked


async def test_remove_dependency(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    a = await _create(adapter, respx_mock, 3)
    b = await _create(adapter, respx_mock, 4)
    await adapter.add_dependency(a.id, b.id)
    await adapter.remove_dependency(a.id, b.id)
    assert await adapter.list_blockers(b.id) == []


async def test_self_dependency_raises(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    a = await _create(adapter, respx_mock, 5)
    with pytest.raises(CycleError):
        await adapter.add_dependency(a.id, a.id)


async def test_cycle_raises(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    a = await _create(adapter, respx_mock, 6)
    b = await _create(adapter, respx_mock, 7)
    await adapter.add_dependency(a.id, b.id)
    with pytest.raises(CycleError):
        await adapter.add_dependency(b.id, a.id)


async def test_missing_blocker_raises_not_found(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    b = await _create(adapter, respx_mock, 8)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(ItemId(new_item_id()), b.id)


async def test_missing_blocked_raises_not_found(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    a = await _create(adapter, respx_mock, 9)
    with pytest.raises(NotFoundError):
        await adapter.add_dependency(a.id, ItemId(new_item_id()))


async def test_list_blockers_empty_for_unknown_item(adapter: GitHubAdapter) -> None:
    """list_blockers on an unknown id returns [] (not a NotFoundError)."""
    assert await adapter.list_blockers(ItemId(new_item_id())) == []
