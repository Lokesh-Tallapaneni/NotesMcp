"""The automation trigger catalog: which events a change is, and the fields each has."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.automation_events import (
    TRIGGER_NAMES,
    events_of_change,
    fields_for,
)


@pytest.mark.parametrize(
    ("op", "diff", "events"),
    [
        ("add_item", {"__created__": [None, "x"]}, {"item.created"}),
        ("mark_done", {"done": [False, True]}, {"item.completed"}),
        ("mark_undone", {"done": [True, False]}, {"item.reopened"}),
        ("update_item", {"title": ["a", "b"]}, {"item.updated"}),
        ("archive_item", None, {"item.archived"}),
        ("purge_item", None, {"item.deleted"}),
        ("set_assignee", None, {"item.assigned"}),
        ("add_comment", None, {"comment.created"}),
        ("sync_update", {"assigned_to_me": [False, True]}, {"item.updated", "item.assigned"}),
        ("sync_update", {"assigned_to_me": [True, False]}, {"item.updated"}),
        ("refused:update_item:write", None, set()),
    ],
)
def test_a_change_is_the_events_its_triggers_name(
    op: str, diff: dict[str, Any] | None, events: set[str]
) -> None:
    assert events_of_change("i1", op, diff) == events
    assert events <= TRIGGER_NAMES


def test_a_tag_change_is_no_event() -> None:
    assert events_of_change("tag:t1", "rename_tag", {"name": ["a", "b"]}) == frozenset()


def test_change_and_comment_fields_come_only_with_their_events() -> None:
    plain = {f.path for f in fields_for(["item.completed"])}
    assert "item.title" in plain and "who.name" in plain
    assert "change.fields" not in plain and "comment.body" not in plain
    both = {f.path for f in fields_for(["item.updated", "comment.created"])}
    assert {"change.fields", "comment.body"} <= both


def test_record_fields_come_with_record_events_and_item_fields_with_item_events() -> None:
    records = {f.path for f in fields_for(["record.updated"])}
    assert {"record.title", "record.fields", "change.before", "who.name"} <= records
    assert not any(path.startswith("item.") for path in records)
    both = {f.path for f in fields_for(["record.created", "item.created"])}
    assert {"item.title", "record.title"} <= both and "change.fields" not in both
