"""CachedRemoteAdapterBase: the cache-side reads shared by every cached remote adapter."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.adapters._remote_base import CachedRemoteAdapterBase
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project


class _FakeCache:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {"a": {"id": "a"}, "b": {"id": "b"}}
        self.edges: set[tuple[str, str]] = set()
        self.find_calls: list[dict[str, Any]] = []

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        return self.items.get(str(item_id))

    async def get_item_tag_ids(self, item_id: str) -> list[str]:
        return ["t1"]

    async def get_project_row(self, project_id: str) -> dict[str, Any] | None:
        return {"id": project_id} if project_id == "p1" else None

    async def find_item_rows(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.find_calls.append(kwargs)
        return [{"id": "a", "tag_ids_csv": "t1,t2"}]

    async def has_dep_cycle(self, blocker: str, blocked: str) -> bool:
        return (blocked, blocker) in self.edges

    async def add_dependency(self, blocker: str, blocked: str) -> None:
        self.edges.add((blocker, blocked))

    async def remove_dependency(self, blocker: str, blocked: str) -> None:
        self.edges.discard((blocker, blocked))

    async def list_blockers(self, item_id: str) -> list[str]:
        return [b for b, d in self.edges if d == item_id]

    async def list_blocked_by(self, item_id: str) -> list[str]:
        return [d for b, d in self.edges if b == item_id]


class _Adapter(CachedRemoteAdapterBase):
    def __init__(self) -> None:
        self._cache = _FakeCache()

    def _row_to_item(self, row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
        return Item.__new__(Item)  # only identity matters here

    def _row_to_project(self, row: dict[str, Any]) -> Project:
        return Project.__new__(Project)


async def test_get_item_raises_not_found_for_an_unknown_id() -> None:
    with pytest.raises(NotFoundError):
        await _Adapter().get_item(ItemId("nope"))


async def test_get_project_raises_not_found_for_an_unknown_id() -> None:
    with pytest.raises(NotFoundError):
        await _Adapter().get_project(ProjectId("nope"))


async def test_note_only_queries_return_nothing_without_touching_the_cache() -> None:
    adapter = _Adapter()
    assert await adapter.find_items(ItemQuery(is_task=False)) == []
    assert adapter._cache.find_calls == []


async def test_other_queries_pass_the_filters_to_the_cache() -> None:
    adapter = _Adapter()
    await adapter.find_items(ItemQuery(is_task=True, done=False, limit=7))
    call = adapter._cache.find_calls[0]
    assert call["is_task"] is True and call["done"] is False and call["limit"] == 7


async def test_an_item_cannot_block_itself() -> None:
    with pytest.raises(CycleError):
        await _Adapter().add_dependency(ItemId("a"), ItemId("a"))


async def test_a_dependency_needs_both_items_to_exist() -> None:
    with pytest.raises(NotFoundError):
        await _Adapter().add_dependency(ItemId("a"), ItemId("missing"))


async def test_a_dependency_that_would_close_a_cycle_is_refused() -> None:
    adapter = _Adapter()
    await adapter.add_dependency(ItemId("a"), ItemId("b"))
    with pytest.raises(CycleError):
        await adapter.add_dependency(ItemId("b"), ItemId("a"))


async def test_blockers_and_blocked_lists_follow_the_edges() -> None:
    adapter = _Adapter()
    await adapter.add_dependency(ItemId("a"), ItemId("b"))
    assert await adapter.list_blockers(ItemId("b")) == ["a"]
    assert await adapter.list_blocked_by_item(ItemId("a")) == ["b"]
    await adapter.remove_dependency(ItemId("a"), ItemId("b"))
    assert await adapter.list_blockers(ItemId("b")) == []


async def test_a_backend_that_is_not_tasks_only_forwards_note_queries() -> None:
    class _Notes(_Adapter):
        _tasks_only = False

    adapter = _Notes()
    await adapter.find_items(ItemQuery(is_task=False))
    assert len(adapter._cache.find_calls) == 1
