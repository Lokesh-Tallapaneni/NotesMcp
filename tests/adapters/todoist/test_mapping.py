"""Tests for Sync API payload ↔ cache row mapping."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.adapters.todoist._mapping import (
    SECTION_TAG_PREFIX,
    SYNTHETIC_PRIORITY_TAG_NAMES,
    ItemState,
    TodoistPriority,
    item_cache_id,
    item_to_add_command_args,
    item_to_cache_row,
    item_to_update_command_args,
    label_cache_id,
    label_to_cache_row,
    priority_tag_for,
    project_cache_id,
    project_to_cache_row,
    section_tag_for,
    synthetic_priority_tag_id,
    synthetic_section_tag_id,
)
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item


def _now() -> datetime:
    return datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


def test_cache_id_helpers() -> None:
    assert item_cache_id("abc") == "td-task-abc"
    assert project_cache_id("p1") == "td-project-p1"
    assert label_cache_id("l1") == "td-label-l1"
    assert synthetic_priority_tag_id(3) == "td-tag-p2"
    assert synthetic_section_tag_id("Work") == "td-tag-section:Work"


def test_priority_tag_for_skips_default() -> None:
    assert priority_tag_for(1) is None
    assert priority_tag_for(2) == "p3"  # Todoist priority 2 = our "p3"
    assert priority_tag_for(3) == "p2"
    assert priority_tag_for(4) == "p1"


def test_section_tag_for() -> None:
    assert section_tag_for("Backend") == "section:Backend"


def test_item_to_cache_row_open() -> None:
    api_item = {
        "id": "td-1",
        "content": "hello",
        "description": "body",
        "checked": False,
        "completed_at": None,
        "due": {"date": "2026-06-01"},
        "project_id": "tp-1",
        "priority": 3,
        "added_at": "2026-05-19T10:00:00.000000Z",
        "updated_at": "2026-05-19T11:00:00.000000Z",
        "section_id": None,
        "parent_id": None,
        "labels": ["bug"],
    }
    row = item_to_cache_row(api_item)
    assert row["id"] == "td-task-td-1"
    assert row["td_id"] == "td-1"
    assert row["title"] == "hello"
    assert row["body"] == "body"
    assert row["state"] == "open"
    assert row["closed_at"] is None
    assert row["due_at"] == "2026-06-01"
    assert row["project_id"] == "td-project-tp-1"
    assert row["priority"] == 3


def test_item_to_cache_row_closed_with_section() -> None:
    api_item = {
        "id": "td-2",
        "content": "done thing",
        "description": None,
        "checked": True,
        "completed_at": "2026-05-19T13:00:00.000000Z",
        "due": None,
        "project_id": "tp-1",
        "priority": 1,
        "added_at": "2026-05-19T10:00:00.000000Z",
        "updated_at": "2026-05-19T13:00:00.000000Z",
        "section_id": "sec-1",
        "parent_id": None,
        "labels": [],
    }
    row = item_to_cache_row(api_item)
    assert row["state"] == "closed"
    assert row["closed_at"] == "2026-05-19T13:00:00.000000Z"
    assert row["body"] == ""


def test_project_to_cache_row_with_parent() -> None:
    api = {
        "id": "tp-2",
        "name": "Child",
        "parent_id": "tp-1",
        "is_archived": False,
        "added_at": "2026-05-19T10:00:00.000000Z",
        "updated_at": "2026-05-19T10:00:00.000000Z",
    }
    row = project_to_cache_row(api)
    assert row["id"] == "td-project-tp-2"
    assert row["td_id"] == "tp-2"
    assert row["parent_id"] == "td-project-tp-1"
    assert row["archived"] == 0


def test_label_to_cache_row() -> None:
    api = {"id": "td-l1", "name": "bug"}
    row = label_to_cache_row(api)
    assert row == {"id": "td-label-td-l1", "td_id": "td-l1", "name": "bug"}


def test_item_to_add_command_args_minimal() -> None:
    item = Item(
        id=ItemId("x1"),
        title="hi",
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
    args = item_to_add_command_args(item, project_td_id=None, label_names=[])
    assert args == {"content": "hi", "description": ""}


def test_item_to_add_command_args_with_project_and_labels() -> None:
    item = Item(
        id=ItemId("x1"),
        title="hi",
        body="b",
        is_task=True,
        done=False,
        done_at=None,
        due_at=datetime(2026, 7, 1, tzinfo=UTC),
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    args = item_to_add_command_args(
        item,
        project_td_id="tp-1",
        label_names=["bug"],
    )
    assert args["content"] == "hi"
    assert args["project_id"] == "tp-1"
    assert args["labels"] == ["bug"]
    assert args["due"] == {"date": "2026-07-01"}


def test_item_to_update_command_args() -> None:
    item = Item(
        id=ItemId("x1"),
        title="renamed",
        body="b",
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
    args = item_to_update_command_args(
        item,
        td_id="td-1",
        project_td_id="tp-1",
        label_names=["bug"],
    )
    assert args["id"] == "td-1"
    assert args["content"] == "renamed"
    assert args["project_id"] == "tp-1"
    assert args["labels"] == ["bug"]


@pytest.mark.parametrize(
    ("priority", "expected_tag"),
    [
        (TodoistPriority.URGENT, "p1"),
        (TodoistPriority.HIGH, "p2"),
        (TodoistPriority.MEDIUM, "p3"),
        (TodoistPriority.NORMAL, None),
    ],
)
def test_priority_tag_for_enum_round_trip(
    priority: TodoistPriority, expected_tag: str | None
) -> None:
    assert priority_tag_for(priority) == expected_tag


@pytest.mark.parametrize(
    ("priority", "expected_id"),
    [
        (TodoistPriority.URGENT, "td-tag-p1"),
        (TodoistPriority.HIGH, "td-tag-p2"),
        (TodoistPriority.MEDIUM, "td-tag-p3"),
    ],
)
def test_synthetic_priority_tag_id_for_enum(priority: TodoistPriority, expected_id: str) -> None:
    assert synthetic_priority_tag_id(priority) == expected_id


@pytest.mark.parametrize("priority", [0, 5, -1, TodoistPriority.NORMAL])
def test_synthetic_priority_tag_id_invalid_raises(priority: int) -> None:
    with pytest.raises(ValidationError) as excinfo:
        synthetic_priority_tag_id(priority)
    assert excinfo.value.field == "priority"


def test_synthetic_priority_tag_names_match_enum() -> None:
    assert frozenset({"p1", "p2", "p3"}) == SYNTHETIC_PRIORITY_TAG_NAMES


def test_section_tag_prefix_is_consistent() -> None:
    assert section_tag_for("Backend").startswith(SECTION_TAG_PREFIX)
    assert synthetic_section_tag_id("Backend") == f"td-tag-{SECTION_TAG_PREFIX}Backend"


def test_item_state_enum_values() -> None:
    assert ItemState.OPEN.value == "open"
    assert ItemState.CLOSED.value == "closed"
