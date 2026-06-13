"""Tests for API payload ↔ domain mapping."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.adapters.github._mapping import (
    UNSET,
    issue_cache_id,
    issue_label_ids,
    issue_label_names,
    issue_to_cache_row,
    item_to_issue_create_body,
    item_to_issue_update_body,
    label_cache_id,
    label_to_cache_row,
    milestone_cache_id,
    milestone_to_cache_row,
)
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


def test_issue_cache_id_format() -> None:
    assert issue_cache_id(42) == "gh-issue-42"
    assert milestone_cache_id(7) == "gh-milestone-7"
    assert label_cache_id(99) == "gh-label-99"


def test_issue_to_cache_row_open() -> None:
    issue = {
        "number": 12,
        "title": "Hello",
        "body": "World",
        "state": "open",
        "closed_at": None,
        "milestone": None,
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-17T11:00:00Z",
        "labels": [],
    }
    row = issue_to_cache_row(issue, etag='W/"abc"')
    assert row == {
        "id": "gh-issue-12",
        "gh_number": 12,
        "title": "Hello",
        "body": "World",
        "state": "open",
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-17T11:00:00Z",
        "archived": 0,
        "etag": 'W/"abc"',
    }


def test_issue_to_cache_row_closed_with_milestone() -> None:
    issue = {
        "number": 13,
        "title": "X",
        "body": None,
        "state": "closed",
        "closed_at": "2026-05-18T09:00:00Z",
        "milestone": {"id": 7, "number": 3, "title": "M1"},
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-18T09:00:00Z",
        "labels": [],
    }
    row = issue_to_cache_row(issue)
    assert row["state"] == "closed"
    assert row["closed_at"] == "2026-05-18T09:00:00Z"
    assert row["project_id"] == "gh-milestone-3"
    assert row["body"] == ""  # None coerced to empty
    assert row["etag"] is None


def test_issue_label_helpers() -> None:
    issue = {
        "labels": [
            {"id": 1, "name": "bug"},
            {"id": 2, "name": "enhancement"},
        ],
    }
    assert issue_label_ids(issue) == ["gh-label-1", "gh-label-2"]
    assert issue_label_names(issue) == ["bug", "enhancement"]


def test_item_to_issue_create_body_minimal() -> None:
    item = Item(
        id=ItemId("gh-issue-1"),
        title="T",
        body="B",
        is_task=True,
        done=False,
        done_at=None,
        due_at=_now(),
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    body = item_to_issue_create_body(item, label_names=[], milestone_gh_id=None)
    assert body == {"title": "T", "body": "B"}


def test_item_to_issue_create_body_with_labels_and_milestone() -> None:
    item = Item(
        id=ItemId("gh-issue-1"),
        title="T",
        body="B",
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
    body = item_to_issue_create_body(item, label_names=["bug"], milestone_gh_id=42)
    assert body == {"title": "T", "body": "B", "labels": ["bug"], "milestone": 42}


def test_item_to_issue_update_body_omits_unset_milestone() -> None:
    item = Item(
        id=ItemId("gh-issue-1"),
        title="T",
        body="B",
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
    body = item_to_issue_update_body(item, label_names=None, milestone_gh_id=UNSET, state=None)
    assert body == {"title": "T", "body": "B"}


def test_item_to_issue_update_body_clears_milestone_with_none() -> None:
    item = Item(
        id=ItemId("gh-issue-1"),
        title="T",
        body="B",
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
    body = item_to_issue_update_body(
        item, label_names=["bug"], milestone_gh_id=None, state="closed"
    )
    assert body == {
        "title": "T",
        "body": "B",
        "labels": ["bug"],
        "milestone": None,
        "state": "closed",
    }


def test_milestone_to_cache_row() -> None:
    milestone = {
        "id": 9999,
        "number": 7,
        "title": "M1",
        "state": "open",
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-17T11:00:00Z",
    }
    row = milestone_to_cache_row(milestone)
    assert row == {
        "id": "gh-milestone-7",
        "gh_milestone_id": 7,
        "name": "M1",
        "parent_id": None,
        "archived": 0,
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-17T11:00:00Z",
    }


def test_milestone_closed_maps_to_archived() -> None:
    milestone = {
        "id": 9999,
        "number": 8,
        "title": "M2",
        "state": "closed",
        "created_at": "2026-05-17T10:00:00Z",
        "updated_at": "2026-05-17T11:00:00Z",
    }
    row = milestone_to_cache_row(milestone)
    assert row["archived"] == 1
    assert row["gh_milestone_id"] == 8


def test_label_to_cache_row() -> None:
    label = {"id": 99, "name": "bug"}
    row = label_to_cache_row(label)
    assert row == {"id": "gh-label-99", "gh_label_id": 99, "name": "bug"}
