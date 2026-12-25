"""The action groups cover every route, and an edit needs each action its fields stand for."""

from __future__ import annotations

import pytest

from notesmcp.security.actions import (
    ACTION_GROUPS,
    ARCHIVE_ITEM,
    ARCHIVE_PROJECT,
    COMPLETE_ITEM,
    GROUP_LABELS,
    LINK_RECORD,
    SERVER_WIDE,
    UNLINK_RECORD,
    actions_for,
    all_action_names,
    expand_groups,
    tool_actions,
)
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import make_service


async def test_every_registered_action_is_in_a_group_or_server_wide() -> None:
    names = all_action_names(create_app(service=await make_service()))
    grouped = frozenset().union(*ACTION_GROUPS.values())
    assert sorted(names - grouped - SERVER_WIDE) == [], ", ".join(
        sorted(names - grouped - SERVER_WIDE)
    )
    assert sorted((grouped | SERVER_WIDE) - names) == [], ", ".join(
        sorted((grouped | SERVER_WIDE) - names)
    )


def test_server_wide_tools_hidden_for_fenced_key() -> None:
    assert {
        "export_everything",
        "sync_sources",
        "set_rule",
        "delete_for_good",
        "list_sources",
    } <= SERVER_WIDE
    assert not SERVER_WIDE & frozenset().union(*ACTION_GROUPS.values())


def test_groups_have_labels_and_read_is_always_on() -> None:
    assert GROUP_LABELS.keys() == ACTION_GROUPS.keys()
    assert expand_groups([]) == ACTION_GROUPS["read"]
    assert expand_groups(["comments"]) == ACTION_GROUPS["read"] | ACTION_GROUPS["comments"]
    assert {"write_comment", "update_comment"} <= ACTION_GROUPS["comments"]
    with pytest.raises(KeyError):
        expand_groups(["everything"])


@pytest.mark.parametrize(
    ("arguments", "needed"),
    [
        ({"item_id": "x", "done": True}, {COMPLETE_ITEM}),
        ({"item_id": "x", "archived": True}, {ARCHIVE_ITEM}),
        ({"item_id": "x", "title": "t"}, {"update_item"}),
        ({"item_id": "x", "title": "t", "done": True}, {"update_item", COMPLETE_ITEM}),
        ({"item_id": "x"}, {"update_item"}),
    ],
)
def test_update_item_needs_an_action_per_kind_of_field(
    arguments: dict[str, object], needed: set[str]
) -> None:
    assert actions_for("update_item", arguments) == needed


@pytest.mark.parametrize(
    ("action", "needed"),
    [("complete", COMPLETE_ITEM), ("archive", ARCHIVE_ITEM), ("tag", "bulk_update_items")],
)
def test_bulk_action_names_its_own_action(action: str, needed: str) -> None:
    assert actions_for("bulk_update_items", {"action": action, "ids": []}) == {needed}


@pytest.mark.parametrize(
    ("action", "needed"),
    [
        ("set_field", "bulk_records"),
        ("archive", "archive_record"),
        ("restore", "archive_record"),
        ("delete", "delete_record"),
    ],
)
def test_a_bulk_record_action_needs_the_single_action_it_repeats(action: str, needed: str) -> None:
    assert actions_for("bulk_records", {"action": action, "ids": []}) == {needed}


@pytest.mark.parametrize(
    ("arguments", "needed"),
    [
        ({"item_id": "i", "body": "x"}, "write_comment"),
        ({"record_id": "r", "body": "x"}, "write_comment"),
        ({"item_id": "i", "comment_id": "c", "body": "x"}, "write_comment"),
        ({"record_id": "r", "comment_id": "c", "body": "x"}, "update_record_comment"),
        ({"item_id": "i", "comment_id": "c", "deleted": True}, "delete_comment"),
        ({"item_id": "i", "comment_id": "c", "deleted": False}, "restore_comment"),
        ({"record_id": "r", "comment_id": "c", "deleted": "true"}, "delete_record_comment"),
        ({"record_id": "r", "comment_id": "c", "deleted": False}, "restore_record_comment"),
    ],
    ids=lambda v: str(v),
)
def test_write_comment_needs_the_action_of_what_it_does(
    arguments: dict[str, object], needed: str
) -> None:
    """A key granted write_comment alone could delete, restore and edit record comments,
    which each needed their own action (CodeRabbit on #243)."""
    assert actions_for("write_comment", arguments) == {needed}


ONE_RECORD = {"project_id": "p", "type_name": "Job", "record_id": "r"}


@pytest.mark.parametrize(
    ("name", "arguments", "needed"),
    [
        ("write_record", {**ONE_RECORD, "archived": True}, {"archive_record"}),
        ("write_record", {**ONE_RECORD, "archived": False}, {"archive_record"}),
        ("write_record", {**ONE_RECORD, "values": {}}, {"write_record"}),
        (
            "write_record",
            {**ONE_RECORD, "values": {}, "archived": True},
            {"write_record", "archive_record"},
        ),
        ("update_record_type", {"type_id": "t", "archived": True}, {"archive_record_type"}),
        ("update_record_type", {"type_id": "t", "mode": "report"}, {"update_record_type"}),
    ],
    ids=["archive", "restore", "write", "write-and-archive", "archive-type", "mode"],
)
def test_archiving_a_record_or_a_type_is_its_own_action(
    name: str, arguments: dict[str, object], needed: set[str]
) -> None:
    assert actions_for(name, arguments) == needed


@pytest.mark.parametrize(
    ("arguments", "needed"),
    [
        ({"project_id": "p", "archived": True}, {ARCHIVE_PROJECT}),
        ({"project_id": "p", "archived": False}, {ARCHIVE_PROJECT}),
        ({"project_id": "p", "name": "Q"}, {"update_project"}),
        ({"project_id": "p"}, {"update_project"}),
    ],
    ids=["archive", "restore", "rename", "nothing"],
)
def test_archiving_a_project_is_its_own_action(
    arguments: dict[str, object], needed: set[str]
) -> None:
    assert actions_for("update_project", arguments) == needed


@pytest.mark.parametrize(
    ("name", "arguments", "needed"),
    [
        ("create_link", {"from_record_id": "r", "to_item_id": "i"}, LINK_RECORD),
        ("create_link", {"from_item_id": "a", "to_item_id": "i"}, "create_link"),
        ("delete_link", {"from_record_id": "r", "to_item_id": "i"}, UNLINK_RECORD),
        ("delete_link", {"from_item_id": "a", "to_item_id": "i"}, "delete_link"),
    ],
    ids=["link-record", "link-item", "unlink-record", "unlink-item"],
)
def test_linking_a_record_keeps_its_records_action(
    name: str, arguments: dict[str, object], needed: str
) -> None:
    assert actions_for(name, arguments) == {needed}


def test_a_tool_shows_to_a_key_holding_any_action_it_can_need() -> None:
    assert tool_actions("update_project") == {"update_project", ARCHIVE_PROJECT}
    assert tool_actions("create_link") == {"create_link", LINK_RECORD}
    assert tool_actions("update_item") == {"update_item", COMPLETE_ITEM, ARCHIVE_ITEM}
    assert tool_actions("list_tags") == {"list_tags"}


@pytest.mark.parametrize(
    ("choice", "needed"),
    [
        ({}, {"update_record_type"}),
        ({"removed_values": "keep"}, {"update_record_type"}),
        ({"removed_values": "delete"}, {"update_record_type", "write_record"}),
    ],
)
def test_deleting_a_removed_fields_values_needs_the_records_action_too(
    choice: dict[str, str], needed: set[str]
) -> None:
    arguments = {"type_id": "t1", "definition": {"name": "Deal"}, **choice}
    assert actions_for("update_record_type", arguments) == needed
