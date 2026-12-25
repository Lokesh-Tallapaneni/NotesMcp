"""The automation trigger catalog: which events a change is, and the simple conditions."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.automation_events import (
    TRIGGER_NAMES,
    checked_conditions,
    events_of_change,
    fields_for,
    passes_simple,
)
from notesmcp.core.errors import ValidationError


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


def test_conditions_keep_known_keys_and_drop_empty_ones() -> None:
    assert checked_conditions(
        {"projects": ["p1", "p1"], "tags_any": [], "assignee": "anyone", "expression": "  x  "}
    ) == {"projects": ["p1"], "expression": "x"}


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ({"colour": ["red"]}, "conditions"),
        ({"who": ["robot"]}, "conditions.who"),
        ({"tags_any": "money"}, "conditions.tags_any"),
        ({"assignee": "someone"}, "conditions.assignee"),
        ({"kind": "event"}, "conditions.kind"),
        ({"expression": "x" * 501}, "conditions.expression"),
    ],
)
def test_a_wrong_condition_names_its_field(raw: dict[str, Any], field: str) -> None:
    with pytest.raises(ValidationError) as err:
        checked_conditions(raw)
    assert err.value.field == field


def _context(**item: Any) -> dict[str, Any]:
    base = {"project_id": "p1", "tags": ["Money"], "source": "local", "kind": "task"}
    return {
        "event": {"name": item.pop("event", "item.completed")},
        "who": {"kind": item.pop("who", "agent")},
        "change": {"fields": item.pop("fields", [])},
        "item": {**base, **item},
    }


@pytest.mark.parametrize(
    ("conditions", "context", "allowed", "passes"),
    [
        ({}, _context(), None, True),
        ({}, _context(), frozenset({"p2"}), False),
        ({"tags_any": ["money", "rent"]}, _context(), None, True),
        ({"tags_all": ["money", "rent"]}, _context(), None, False),
        ({"who": ["person"]}, _context(), None, False),
        ({"sources": ["github"]}, _context(), None, False),
        ({"kind": "note"}, _context(), None, False),
        ({"assignee": "none"}, _context(assignee="Ann"), None, False),
        ({"assignee": "set"}, _context(assignee=""), None, False),
        ({"assignee": "me"}, _context(assignee="sam"), None, True),
        ({"assignee": "me"}, _context(assignee="Ann"), None, False),
        (
            {"changed_fields": ["due_at"]},
            _context(event="item.updated", fields=["title"]),
            None,
            False,
        ),
        (
            {"changed_fields": ["due_at"]},
            _context(event="item.updated", fields=["due_at"]),
            None,
            True,
        ),
    ],
)
def test_the_simple_conditions(
    conditions: dict[str, Any],
    context: dict[str, Any],
    allowed: frozenset[str] | None,
    passes: bool,
) -> None:
    assert passes_simple(conditions, context, allowed_projects=allowed, me="Sam") is passes
