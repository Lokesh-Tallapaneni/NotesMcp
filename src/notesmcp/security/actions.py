"""Named actions a key may be limited to, grouped the way the key dialog shows them.

An action is a route's function name, which is also its MCP tool name. Some arguments make a call
another action: completing and archiving an item are fields of ``update_item`` and
``bulk_update_items``, archiving a project a field of ``update_project``, and linking a record is
``create_link`` or ``delete_link`` from a record. Those are actions of their own, so a key may be
trusted with them alone, and a key without them cannot make that call.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final

from notesmcp.core.paths import API_PREFIX

if TYPE_CHECKING:
    from veloce import Veloce

COMPLETE_ITEM: Final = "complete_item"
ARCHIVE_ITEM: Final = "archive_item"
ARCHIVE_PROJECT: Final = "archive_project"
LINK_RECORD: Final = "link_record"
UNLINK_RECORD: Final = "unlink_record"
ARCHIVE_RECORD: Final = "archive_record"
ARCHIVE_RECORD_TYPE: Final = "archive_record_type"
# Actions that are an argument of a route rather than a route of their own.
ARGUMENT_ACTIONS: Final[frozenset[str]] = frozenset(
    {
        COMPLETE_ITEM,
        ARCHIVE_ITEM,
        ARCHIVE_PROJECT,
        ARCHIVE_RECORD,
        ARCHIVE_RECORD_TYPE,
        LINK_RECORD,
        UNLINK_RECORD,
    }
)

# Server-wide things a key fenced to some projects can neither see nor use.
SERVER_WIDE: Final[frozenset[str]] = frozenset(
    {
        # Automations are this server's own rules and destinations: never a fenced key's.
        "automation_catalog",
        "find_automations",
        "write_automation",
        "try_automation",
        "automation_set_enabled",
        "automation_delete",
        "automation_runs",
        "agent_run_start",
        "agent_run_again",
        "agent_run_skip",
        "automation_describe",
        "automation_channels_list",
        "automation_channels_create",
        "automation_channels_update",
        "automation_channels_set_enabled",
        "automation_channels_delete",
        "automation_channels_test",
        "accept_all",
        "agent_chats_approve",
        "agent_conversation_limits_get",
        "agent_conversation_limits_update",
        "agent_groups_create",
        "agent_groups_list",
        "agent_groups_start_conversation",
        "agent_groups_update",
        "agent_sessions_start_conversation",
        "agent_usage_get",
        "agent_chats_decline",
        "agent_chats_edit_queued",
        "agent_chats_get",
        "agent_chats_list",
        "agent_chats_post",
        "agent_chats_read",
        "agent_chats_remove_queued",
        "agent_chats_send_edited",
        "agent_chats_send_now",
        "agent_chats_stop_answers",
        "agent_chats_answer_ask",
        "agent_chats_update",
        "agent_sessions_create",
        "agent_sessions_delete",
        "agent_sessions_get",
        "agent_sessions_list",
        "agent_sessions_restart",
        "agent_sessions_resume_pair",
        "agent_sessions_folders",
        "agent_sessions_runtimes",
        "agent_sessions_start",
        "agent_sessions_stop",
        "agent_sessions_stop_answer",
        "agent_sessions_update",
        "accept_change",
        "api_connected_keys",
        "api_sync_rules",
        "create_view",
        "delete_for_good",
        "delete_view",
        "export_everything",
        "get_health",
        "get_source",
        "import_item",
        "list_rules",
        "list_sources",
        "list_views",
        "rename_view",
        "restore_change",
        "revert_change",
        "set_rule",
        "connected_apps_approve",
        "connected_apps_disconnect",
        "connected_apps_list",
        "connected_apps_request",
        "settings_appearance_get",
        "settings_appearance_put",
        "settings_phone_tabs_get",
        "settings_phone_tabs_put",
        "settings_connect_ai",
        "settings_connect_ai_clients",
        "settings_connect_phone",
        "settings_phone_address",
        "settings_disconnect_source",
        "settings_keys_list",
        "settings_keys_mint",
        "settings_keys_revoke",
        "settings_keys_set_fence",
        "settings_database",
        "settings_master_key_get",
        "settings_master_key_rotate",
        "settings_mcp",
        "settings_me_get",
        "settings_me_put",
        "settings_password_set",
        "settings_password_state",
        "settings_two_step_confirm",
        "settings_two_step_off",
        "settings_two_step_setup",
        "settings_two_step_state",
        "settings_reach",
        "settings_reach_put",
        "settings_restart",
        "settings_save_source",
        "settings_security_get",
        "settings_security_put",
        "settings_sessions_revoke",
        "settings_sources",
        "settings_start_at_sign_in",
        "settings_uninstall",
        "settings_update",
        "settings_update_check",
        "settings_update_install",
        "settings_webhooks_attempts",
        "settings_webhooks_create",
        "settings_webhooks_delete",
        "settings_webhooks_list",
        "settings_webhooks_rotate_secret",
        "settings_webhooks_test",
        "settings_webhooks_update",
        "source_attachment",
        "sync_sources",
    }
)

ACTION_GROUPS: Final[dict[str, frozenset[str]]] = {
    "read": frozenset(
        {
            "api_events",
            "find_items",
            "find_records",
            "gather_context",
            "get_agent_context",
            "get_item",
            "get_project",
            "get_record",
            "get_record_history",
            "get_record_type",
            "get_review",
            "get_stats",
            "list_activity",
            "list_comments",
            "list_item_comments",
            "list_record_comments",
            "list_item_attachments",
            "read_attachment",
            "list_links",
            "list_project_people",
            "list_projects",
            "list_record_types",
            "list_tags",
            "list_project_updates",
            "record_failures",
            "record_versions",
            "record_violations",
            "remote_image",
            "read_item",
            "search_items",
            "serve_attachment",
            # Always on with read: every key, fenced or limited, may end itself.
            "settings_keys_revoke_own",
            "settings_keys_name_own",
            "summarize_items",
        }
    ),
    "edit_items": frozenset(
        {
            "add_project_person",
            "bulk_update_items",
            "create_item",
            "create_link",
            "create_project",
            "create_tag",
            "delete_link",
            "duplicate_item",
            "edit_body",
            "post_project_update",
            "remove_project_person",
            "star_project",
            "toggle_body_task",
            "update_item",
            "update_project",
            "update_tag",
            "upload_attachment",
        }
    ),
    "complete": frozenset({COMPLETE_ITEM}),
    "comments": frozenset(
        {
            "delete_comment",
            "delete_record_comment",
            "restore_comment",
            "restore_record_comment",
            "update_comment",
            "update_record_comment",
            "write_comment",
        }
    ),
    "records_data": frozenset(
        {
            "bulk_records",
            "dismiss_record_failure",
            LINK_RECORD,
            UNLINK_RECORD,
            "write_record",
        }
    ),
    "record_schemas": frozenset(
        {
            ARCHIVE_RECORD_TYPE,
            "create_record_type",
            "update_record_type",
        }
    ),
    "archive_delete": frozenset(
        {
            ARCHIVE_ITEM,
            ARCHIVE_PROJECT,
            ARCHIVE_RECORD,
            "delete_attachment",
            "delete_record",
            "delete_tag",
        }
    ),
    "messaging": frozenset(
        {
            "ack_messages",
            "agents_ws",
            "broadcast_message",
            "get_current_agent",
            "list_agents",
            "list_messages",
            "receive_messages",
            "register_agent",
            "send_message",
        }
    ),
}

GROUP_LABELS: Final[dict[str, str]] = {
    "read": "Read",
    "edit_items": "Create and edit tasks and notes",
    "complete": "Complete and reopen",
    "comments": "Comments",
    "records_data": "Records data",
    "record_schemas": "Record schemas",
    "archive_delete": "Archive and delete",
    "messaging": "Messaging",
}

# Fields of an update route that need their own action, and the fields any edit may carry.
_FIELD_ACTIONS: Final[dict[str, dict[str, str]]] = {
    "update_item": {"done": COMPLETE_ITEM, "force": COMPLETE_ITEM, "archived": ARCHIVE_ITEM},
    "update_project": {"archived": ARCHIVE_PROJECT},
    "write_record": {"archived": ARCHIVE_RECORD},
    "update_record_type": {"archived": ARCHIVE_RECORD_TYPE},
}
# Arguments that only name what is changed, or how; never a change of their own.
_ANY_EDIT: Final = frozenset(
    {
        "item_id",
        "project_id",
        "record_id",
        "type_id",
        "type_name",
        "expected_updated_at",
        "idempotency_key",
    }
)
# A route aimed at a record by this argument is the record's action instead of its own.
_TARGET_ACTIONS: Final[dict[str, tuple[str, str]]] = {
    "create_link": ("from_record_id", LINK_RECORD),
    "delete_link": ("from_record_id", UNLINK_RECORD),
}
_BULK_ACTIONS: Final = {
    "complete": COMPLETE_ITEM,
    "reopen": COMPLETE_ITEM,
    "archive": ARCHIVE_ITEM,
    "restore": ARCHIVE_ITEM,
}
# A bulk record action needs the action of the single change it repeats.
_BULK_RECORD_ACTIONS: Final = {
    "archive": ARCHIVE_RECORD,
    "restore": ARCHIVE_RECORD,
    "delete": "delete_record",
}


# write_comment on an existing comment needs the action of what it does to it.
_COMMENT_ACTIONS: Final = {
    ("item", "edit"): "write_comment",
    ("record", "edit"): "update_record_comment",
    ("item", "delete"): "delete_comment",
    ("record", "delete"): "delete_record_comment",
    ("item", "restore"): "restore_comment",
    ("record", "restore"): "restore_record_comment",
}


def _comment_action(arguments: Mapping[str, Any]) -> str:
    if arguments.get("comment_id") is None:
        return "write_comment"
    target = "record" if arguments.get("record_id") is not None else "item"
    deleted = arguments.get("deleted")
    if deleted is None:
        return _COMMENT_ACTIONS[(target, "edit")]
    gone = str(deleted).strip().lower() in {"true", "1", "yes", "on"}
    return _COMMENT_ACTIONS[(target, "delete" if gone else "restore")]


def expand_groups(groups: Iterable[str]) -> frozenset[str]:
    """Every action in ``groups``, which always include Read; an unknown group is refused."""
    wanted = {"read", *groups}
    unknown = sorted(wanted - ACTION_GROUPS.keys())
    if unknown:
        raise KeyError(unknown[0])
    return frozenset().union(*(ACTION_GROUPS[g] for g in wanted))


def actions_for(name: str, arguments: Mapping[str, Any]) -> frozenset[str]:
    """Every action a call to route ``name`` with ``arguments`` needs."""
    if name in _FIELD_ACTIONS:
        own = _FIELD_ACTIONS[name]
        fields = set(arguments) - _ANY_EDIT
        needed = {own[f] for f in fields if f in own}
        if fields - own.keys() or not fields:
            needed.add(name)
        if name == "update_record_type" and arguments.get("removed_values") == "delete":
            needed.add("write_record")
        return frozenset(needed)
    if name in _TARGET_ACTIONS:
        argument, action = _TARGET_ACTIONS[name]
        return frozenset({action if arguments.get(argument) is not None else name})
    if name == "bulk_update_items":
        return frozenset({_BULK_ACTIONS.get(str(arguments.get("action")), name)})
    if name == "bulk_records":
        return frozenset({_BULK_RECORD_ACTIONS.get(str(arguments.get("action")), name)})
    if name == "write_comment":
        return frozenset({_comment_action(arguments)})
    return frozenset({name})


def tool_actions(name: str) -> frozenset[str]:
    """Every action a call to route ``name`` can need: holding any of them shows the tool."""
    own = set(_FIELD_ACTIONS.get(name, {}).values())
    if name in _TARGET_ACTIONS:
        own.add(_TARGET_ACTIONS[name][1])
    if name == "bulk_update_items":
        own.update(_BULK_ACTIONS.values())
    if name == "bulk_records":
        own.update(_BULK_RECORD_ACTIONS.values())
    if name == "write_comment":
        own.update(_COMMENT_ACTIONS.values())
    return frozenset({name, *own})


def all_action_names(app: Veloce) -> frozenset[str]:
    """Every action a key's list may name: each API route's name and the two edit actions."""
    names = {
        info.handler.__name__
        for _method, path, info in app.iter_routes(include_hidden=True)
        if (info.path_template or path).startswith(f"{API_PREFIX}/")
    }
    return frozenset(names | ARGUMENT_ACTIONS)


__all__ = [
    "ACTION_GROUPS",
    "ARCHIVE_ITEM",
    "ARCHIVE_PROJECT",
    "ARCHIVE_RECORD",
    "ARCHIVE_RECORD_TYPE",
    "ARGUMENT_ACTIONS",
    "COMPLETE_ITEM",
    "GROUP_LABELS",
    "LINK_RECORD",
    "SERVER_WIDE",
    "UNLINK_RECORD",
    "actions_for",
    "all_action_names",
    "expand_groups",
    "tool_actions",
]
