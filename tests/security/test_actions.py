"""The action groups cover every route, and an edit needs each action its fields stand for."""

from __future__ import annotations

import pytest

from notesmcp.security.actions import (
    ACTION_GROUPS,
    ARCHIVE_ITEM,
    COMPLETE_ITEM,
    GROUP_LABELS,
    SERVER_WIDE,
    actions_for,
    all_action_names,
    expand_groups,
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
    assert {"export_everything", "sync_sources", "set_rule", "empty", "list_sources"} <= SERVER_WIDE
    assert not SERVER_WIDE & frozenset().union(*ACTION_GROUPS.values())


def test_groups_have_labels_and_read_is_always_on() -> None:
    assert GROUP_LABELS.keys() == ACTION_GROUPS.keys()
    assert expand_groups([]) == ACTION_GROUPS["read"]
    assert expand_groups(["comments"]) == ACTION_GROUPS["read"] | ACTION_GROUPS["comments"]
    assert {"create_comment", "edit_comment", "comment_record"} <= ACTION_GROUPS["comments"]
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
        ("restore", "restore_record"),
        ("delete", "delete_record"),
    ],
)
def test_a_bulk_record_action_needs_the_single_action_it_repeats(action: str, needed: str) -> None:
    assert actions_for("bulk_records", {"action": action, "ids": []}) == {needed}
