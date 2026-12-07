"""Conformance contract every StorageAdapter implementation must satisfy."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, ItemQuery, Project


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(**kw: Any) -> Item:
    base: dict[str, Any] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
        source="local",
    )
    base.update(kw)
    return Item(**base)


def _project(**kw: Any) -> Project:
    base: dict[str, Any] = dict(
        id=new_project_id(),
        name="p",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(kw)
    return Project(**base)


class ConformanceTests:
    """Subclass and provide an async `adapter` fixture to run the suite."""

    async def test_create_get_item(self, adapter: Any) -> None:
        it = _item(title="x")
        await adapter.create_item(it)
        assert (await adapter.get_item(it.id)).title == "x"

    async def test_duplicate_item_conflict(self, adapter: Any) -> None:
        it = _item()
        await adapter.create_item(it)
        with pytest.raises(ConflictError):
            await adapter.create_item(it)

    async def test_get_missing_not_found(self, adapter: Any) -> None:
        with pytest.raises(NotFoundError):
            await adapter.get_item(new_item_id())

    async def test_find_filters_archived_by_default(self, adapter: Any) -> None:
        live = _item()
        dead = _item(archived=True)
        await adapter.create_item(live)
        await adapter.create_item(dead)
        ids = {i.id for i in await adapter.find_items(ItemQuery())}
        assert live.id in ids
        assert dead.id not in ids

    async def test_dependency_cycle_rejected(self, adapter: Any) -> None:
        a = _item()
        b = _item()
        await adapter.create_item(a)
        await adapter.create_item(b)
        await adapter.add_dependency(blocker=a.id, blocked=b.id)
        with pytest.raises(CycleError):
            await adapter.add_dependency(blocker=b.id, blocked=a.id)

    async def test_project_cycle_rejected(self, adapter: Any) -> None:
        parent = _project()
        child = _project(parent_id=parent.id)
        await adapter.create_project(parent)
        await adapter.create_project(child)
        cycled = Project(
            id=parent.id,
            name=parent.name,
            parent_id=child.id,
            archived=False,
            created_at=parent.created_at,
            updated_at=_now(),
        )
        with pytest.raises(CycleError):
            await adapter.update_project(cycled)

    async def test_tag_idempotent(self, adapter: Any) -> None:
        t1 = await adapter.get_or_create_tag("foo")
        t2 = await adapter.get_or_create_tag("foo")
        assert t1.id == t2.id

    async def test_search_finds_title_and_body(self, adapter: Any) -> None:
        await adapter.create_item(_item(title="apple"))
        await adapter.create_item(_item(title="t", body="orange juice"))
        await adapter.create_item(_item(title="banana", archived=True))
        assert len(await adapter.search("apple")) == 1
        assert len(await adapter.search("orange")) == 1
        assert await adapter.search("banana") == []

    async def test_ready_only_filter(self, adapter: Any) -> None:
        blocker = _item(is_task=True)
        blocked = _item(is_task=True)
        await adapter.create_item(blocker)
        await adapter.create_item(blocked)
        await adapter.add_dependency(blocker=blocker.id, blocked=blocked.id)
        ready = await adapter.find_items(ItemQuery(ready_only=True))
        ids = {i.id for i in ready}
        assert blocker.id in ids
        assert blocked.id not in ids
        await adapter.update_item(replace(blocker, done=True, done_at=_now()))
        ids2 = {i.id for i in await adapter.find_items(ItemQuery(ready_only=True))}
        assert blocked.id in ids2

    async def test_schema_versions(self, adapter: Any) -> None:
        versions = await adapter.list_schema_versions()
        assert isinstance(versions, list)
        assert all(isinstance(v, int) for v in versions)
        assert versions == sorted(versions)
        assert len(versions) >= 1

    async def test_sync_is_idempotent(self, adapter: Any) -> None:
        await adapter.sync()
        await adapter.sync()
