import re

from notesmcp.core.ids import (
    ItemId,
    ProjectId,
    TagId,
    new_item_id,
    new_project_id,
    new_tag_id,
)

ULID_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def test_new_item_id_is_ulid() -> None:
    value = new_item_id()
    assert isinstance(value, str)
    assert ULID_PATTERN.match(value)


def test_ids_are_unique_and_sortable() -> None:
    ids = [new_item_id() for _ in range(100)]
    assert len(set(ids)) == 100
    assert ids == sorted(ids)  # ULIDs are lexically sortable by creation time


def test_id_types_are_distinct_aliases() -> None:
    # NewType-style: runtime identical to str, mypy treats them as distinct.
    assert isinstance(ItemId("01HXYZ" + "A" * 20), str)
    assert isinstance(ProjectId("01HXYZ" + "B" * 20), str)
    assert isinstance(TagId("01HXYZ" + "C" * 20), str)


def test_factories_return_typed_ids() -> None:
    assert isinstance(new_item_id(), str)
    assert isinstance(new_project_id(), str)
    assert isinstance(new_tag_id(), str)


def test_ids_stay_sortable_when_generated_within_one_millisecond(monkeypatch) -> None:
    import time

    monkeypatch.setattr(time, "time", lambda: 1_700_000_000.123)
    ids = [new_item_id() for _ in range(500)]
    assert ids == sorted(ids) and len(set(ids)) == 500
