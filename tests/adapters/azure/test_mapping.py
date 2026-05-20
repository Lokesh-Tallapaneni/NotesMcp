"""Tests for REST JSON <-> cache-row mapping."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.adapters.azure._mapping import (
    area_node_to_cache_row,
    item_cache_id,
    item_to_create_patch,
    item_to_update_patch,
    project_cache_id,
    tag_cache_id,
    workitem_tag_names,
    workitem_to_cache_row,
)
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item


def _make_item(title: str = "Fix login", body: str = "details") -> Item:
    now = datetime(2026, 5, 20, 10, 0, tzinfo=UTC)
    return Item(
        id=ItemId("az-item-1"),
        title=title,
        body=body,
        is_task=True,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=now,
        updated_at=now,
        archived=False,
    )


def test_cache_id_helpers() -> None:
    assert item_cache_id(42) == "az-item-42"
    assert project_cache_id(7) == "az-project-7"
    assert tag_cache_id("bug") == "az-tag-bug"


def test_workitem_tag_names_splits() -> None:
    wi = {"fields": {"System.Tags": "bug; urgent"}}
    assert workitem_tag_names(wi) == ["bug", "urgent"]


def test_workitem_tag_names_empty() -> None:
    assert workitem_tag_names({"fields": {}}) == []
    assert workitem_tag_names({"fields": {"System.Tags": ""}}) == []
    assert workitem_tag_names({}) == []


def test_workitem_to_cache_row_open() -> None:
    wi = {
        "id": 42,
        "fields": {
            "System.Title": "Fix login",
            "System.Description": "<div>details</div>",
            "System.State": "Active",
            "System.Tags": "bug; urgent",
            "System.CreatedDate": "2026-05-20T10:00:00Z",
            "System.ChangedDate": "2026-05-20T11:00:00Z",
        },
    }
    row = workitem_to_cache_row(wi, done_states={"Closed", "Done"})
    assert row["id"] == "az-item-42"
    assert row["az_id"] == 42
    assert row["done"] == 0
    assert row["closed_at"] is None
    assert row["state"] == "Active"
    assert row["title"] == "Fix login"


def test_workitem_to_cache_row_done() -> None:
    wi = {
        "id": 99,
        "fields": {
            "System.Title": "Deploy",
            "System.State": "Closed",
            "System.CreatedDate": "2026-05-20T10:00:00Z",
            "System.ChangedDate": "2026-05-20T12:00:00Z",
        },
    }
    row = workitem_to_cache_row(wi, done_states={"Closed", "Done"})
    assert row["done"] == 1
    assert row["closed_at"] == "2026-05-20T12:00:00Z"


def test_workitem_to_cache_row_missing_description() -> None:
    wi = {
        "id": 5,
        "fields": {
            "System.Title": "No body",
            "System.State": "New",
        },
    }
    row = workitem_to_cache_row(wi, done_states={"Closed"})
    assert row["body"] == ""


def test_item_to_create_patch_minimal() -> None:
    item = _make_item()
    ops = item_to_create_patch(item, tag_names=[], area_path=None)
    paths = [op["path"] for op in ops]
    assert "/fields/System.Title" in paths
    assert "/fields/System.Description" in paths
    assert "/fields/System.Tags" not in paths
    assert "/fields/System.AreaPath" not in paths
    assert len(ops) == 2


def test_item_to_create_patch_with_tags_and_area() -> None:
    item = _make_item()
    ops = item_to_create_patch(
        item, tag_names=["a", "b"], area_path="MyProject\\Backend"
    )
    by_path = {op["path"]: op["value"] for op in ops}
    assert by_path["/fields/System.Tags"] == "a; b"
    assert by_path["/fields/System.AreaPath"] == "MyProject\\Backend"


def test_item_to_update_patch_includes_state() -> None:
    item = _make_item()
    ops = item_to_update_patch(
        item, tag_names=["bug"], area_path=None, state="Closed"
    )
    by_path = {op["path"]: op["value"] for op in ops}
    assert by_path["/fields/System.State"] == "Closed"
    assert by_path["/fields/System.Tags"] == "bug"


def test_item_to_update_patch_omits_state_when_none() -> None:
    item = _make_item()
    ops = item_to_update_patch(item, tag_names=[], area_path=None, state=None)
    paths = [op["path"] for op in ops]
    assert "/fields/System.State" not in paths


def test_area_node_to_cache_row() -> None:
    node = {"id": 7, "name": "Backend", "path": "\\MyProject\\Area\\Backend"}
    row = area_node_to_cache_row(
        node,
        az_path="MyProject\\Backend",
        parent_id="az-project-3",
        created_at="2026-05-20T10:00:00Z",
        updated_at="2026-05-20T10:00:00Z",
    )
    assert row["id"] == "az-project-7"
    assert row["az_node_id"] == 7
    assert row["az_path"] == "MyProject\\Backend"
    assert row["name"] == "Backend"
    assert row["parent_id"] == "az-project-3"
    assert row["archived"] == 0
    assert row["created_at"] == "2026-05-20T10:00:00Z"
