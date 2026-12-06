"""ItemQuery.merge keeps every filter from both sides; only paging stays from ``self``."""

from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime

from notesmcp.core.models import _PAGING_FIELDS, ItemQuery

WHEN = datetime(2026, 1, 1, tzinfo=UTC)
SAMPLES = {datetime: WHEN, str: "x", bool: True}


def _set_value(name: str) -> object:
    value = {
        "tag_ids": frozenset({"t"}),
        "tags": ("a",),
        "snoozed_between": (WHEN, WHEN),
        "project_id": "p",
        "is_task": False,
        "done": False,
        "assigned_to_me": False,
        "has_due": False,
        "pinned": False,
    }.get(name)
    if value is not None:
        return value
    default = next(f.default for f in fields(ItemQuery) if f.name == name)
    if default is False:
        return True
    hint = {"mine_name": str, "project_name": str, "assignee": str, "item_type": str, "state": str}
    return SAMPLES[hint.get(name, datetime)]


def test_every_filter_set_on_the_other_side_survives_the_merge() -> None:
    for spec in fields(ItemQuery):
        if spec.name in _PAGING_FIELDS:
            continue
        value = _set_value(spec.name)
        merged = ItemQuery().merge(ItemQuery(**{spec.name: value}))
        assert getattr(merged, spec.name) == value, spec.name


def test_the_other_side_wins_for_optional_booleans_and_flags_are_or_ed() -> None:
    merged = ItemQuery(is_task=True, blocked=True).merge(ItemQuery(is_task=False, no_due=True))
    assert (merged.is_task, merged.blocked, merged.no_due) == (False, True, True)


def test_sets_are_combined_and_paging_stays() -> None:
    merged = ItemQuery(tags=("a",), tag_ids=frozenset({"1"}), limit=7).merge(
        ItemQuery(tags=("b", "a"), tag_ids=frozenset({"2"}), limit=99)
    )
    assert merged.tags == ("a", "b") and merged.tag_ids == {"1", "2"} and merged.limit == 7
