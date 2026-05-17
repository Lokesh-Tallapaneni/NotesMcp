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
    """Subclass and provide an `adapter` fixture to run the suite."""

    def test_create_get_item(self, adapter: Any) -> None:
        it = _item(title="x")
        adapter.create_item(it)
        assert adapter.get_item(it.id).title == "x"

    def test_duplicate_item_conflict(self, adapter: Any) -> None:
        it = _item()
        adapter.create_item(it)
        with pytest.raises(ConflictError):
            adapter.create_item(it)

    def test_get_missing_not_found(self, adapter: Any) -> None:
        with pytest.raises(NotFoundError):
            adapter.get_item(new_item_id())

    def test_find_filters_archived_by_default(self, adapter: Any) -> None:
        live = _item()
        dead = _item(archived=True)
        adapter.create_item(live)
        adapter.create_item(dead)
        ids = {i.id for i in adapter.find_items(ItemQuery())}
        assert live.id in ids
        assert dead.id not in ids

    def test_dependency_cycle_rejected(self, adapter: Any) -> None:
        a = _item()
        b = _item()
        adapter.create_item(a)
        adapter.create_item(b)
        adapter.add_dependency(blocker=a.id, blocked=b.id)
        with pytest.raises(CycleError):
            adapter.add_dependency(blocker=b.id, blocked=a.id)

    def test_project_cycle_rejected(self, adapter: Any) -> None:
        parent = _project()
        child = _project(parent_id=parent.id)
        adapter.create_project(parent)
        adapter.create_project(child)
        cycled = Project(
            id=parent.id,
            name=parent.name,
            parent_id=child.id,
            archived=False,
            created_at=parent.created_at,
            updated_at=_now(),
        )
        with pytest.raises(CycleError):
            adapter.update_project(cycled)

    def test_tag_idempotent(self, adapter: Any) -> None:
        t1 = adapter.get_or_create_tag("foo")
        t2 = adapter.get_or_create_tag("foo")
        assert t1.id == t2.id

    def test_search_finds_title_and_body(self, adapter: Any) -> None:
        adapter.create_item(_item(title="apple"))
        adapter.create_item(_item(title="t", body="orange juice"))
        adapter.create_item(_item(title="banana", archived=True))
        assert len(adapter.search("apple")) == 1
        assert len(adapter.search("orange")) == 1
        assert adapter.search("banana") == []  # archived excluded

    def test_ready_only_filter(self, adapter: Any) -> None:
        blocker = _item(is_task=True)
        blocked = _item(is_task=True)
        adapter.create_item(blocker)
        adapter.create_item(blocked)
        adapter.add_dependency(blocker=blocker.id, blocked=blocked.id)
        ready = adapter.find_items(ItemQuery(ready_only=True))
        ids = {i.id for i in ready}
        assert blocker.id in ids
        assert blocked.id not in ids
        # mark blocker done
        adapter.update_item(replace(blocker, done=True, done_at=_now()))
        ids2 = {i.id for i in adapter.find_items(ItemQuery(ready_only=True))}
        assert blocked.id in ids2
