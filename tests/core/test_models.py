from datetime import UTC, datetime

import pytest

from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Dependency, Item, ItemQuery, Project, Tag


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def test_item_minimal_construction() -> None:
    item = Item(
        source="local",
        id=ItemId("01HXYZ" + "A" * 20),
        title="ship the thing",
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
    assert item.is_task is True
    assert item.done is False


def test_item_is_frozen() -> None:
    item = _minimal_item()
    with pytest.raises(AttributeError):
        item.title = "mutated"  # type: ignore[misc]


def test_item_tag_ids_must_be_frozenset() -> None:
    item = _minimal_item()
    assert isinstance(item.tag_ids, frozenset)


def test_project_construction() -> None:
    p = Project(
        id=ProjectId("01" + "P" * 24),
        name="work",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    assert p.name == "work"


def test_tag_construction() -> None:
    t = Tag(id=TagId("01" + "T" * 24), name="work")
    assert t.name == "work"


def test_dependency_construction() -> None:
    d = Dependency(blocker_id=ItemId("01" + "A" * 24), blocked_id=ItemId("01" + "B" * 24))
    assert d.blocker_id != d.blocked_id


def test_item_query_defaults() -> None:
    q = ItemQuery()
    assert q.project_id is None
    assert q.tag_ids == frozenset()
    assert q.is_task is None
    assert q.include_snoozed is False
    assert q.include_archived is False
    assert q.ready_only is False
    assert q.limit == 100
    assert q.offset == 0
    assert q.order_by == "updated"
    assert q.order == "desc"


def _minimal_item() -> Item:
    return Item(
        source="local",
        id=ItemId("01HXYZ" + "A" * 20),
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


def test_an_item_must_name_its_source() -> None:
    import dataclasses

    spec = next(f for f in dataclasses.fields(Item) if f.name == "source")
    assert spec.default is dataclasses.MISSING
