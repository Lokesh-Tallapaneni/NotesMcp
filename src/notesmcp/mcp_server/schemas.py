"""Hand-authored MCP tool catalog. One Tool per public method on Tools.

The description Claude reads during tool selection lives here, so prefer
clear, intent-led one-liners over implementation details.
"""

from __future__ import annotations

from typing import Any

from mcp import types

_ULID: dict[str, Any] = {
    "type": "string",
    "minLength": 26,
    "maxLength": 26,
    "description": "26-character ULID. Copy verbatim from a prior tool response.",
}
_ULID_OR_NULL: dict[str, Any] = {"oneOf": [_ULID, {"type": "null"}]}


def _obj(
    props: dict[str, dict[str, Any]],
    required: list[str] | None = None,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": props,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def tool_catalog() -> list[types.Tool]:
    """Return every tool the MCP server exposes, in deterministic order."""
    return [
        # Capture & edit ----------------------------------------------------
        types.Tool(
            name="add_item",
            description=(
                "Capture a new item (note or task). If 'title' is omitted, it is "
                "derived from the first non-empty line of 'body'. Tags are "
                "auto-created by name (lowercased, dash-case). Returns the created item."
            ),
            inputSchema=_obj(
                {
                    "title": {
                        "type": "string",
                        "maxLength": 200,
                        "description": "Item title (≤200 chars). Optional if body is provided.",
                    },
                    "body": {
                        "type": "string",
                        "description": (
                            "Markdown body. May contain [[item:ULID]] / [[project:ULID]] links."
                        ),
                    },
                    "project_id": _ULID,
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Tag names. Normalized to lowercase dash-case; created on demand."
                        ),
                    },
                    "is_task": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "True = item has a checkbox (can be marked done). False = pure note."
                        ),
                    },
                },
            ),
        ),
        types.Tool(
            name="update_item",
            description=(
                "Edit an existing item's title/body/is_task. Pass only fields to "
                "change. Returns updated item."
            ),
            inputSchema=_obj(
                {
                    "item_id": _ULID,
                    "title": {"type": "string", "maxLength": 200},
                    "body": {"type": "string"},
                    "is_task": {"type": "boolean"},
                },
                required=["item_id"],
            ),
        ),
        types.Tool(
            name="set_body",
            description="Replace an item's markdown body in one call. Use for note-style edits.",
            inputSchema=_obj(
                {"item_id": _ULID, "body": {"type": "string"}},
                required=["item_id", "body"],
            ),
        ),
        types.Tool(
            name="archive_item",
            description=(
                "Soft-delete (archive) an item. Hidden from default reads; "
                "visible with include_archived=true."
            ),
            inputSchema=_obj({"item_id": _ULID}, required=["item_id"]),
        ),
        # Task state --------------------------------------------------------
        types.Tool(
            name="mark_done",
            description=(
                "Mark a task done. Refuses if the item is a note (not a task) or has "
                "unresolved blocker dependencies. Pass force=true to override blockers."
            ),
            inputSchema=_obj(
                {"item_id": _ULID, "force": {"type": "boolean", "default": False}},
                required=["item_id"],
            ),
        ),
        types.Tool(
            name="mark_undone",
            description="Re-open a previously completed task.",
            inputSchema=_obj({"item_id": _ULID}, required=["item_id"]),
        ),
        types.Tool(
            name="snooze",
            description=(
                "Hide item from default reads until a future time. 'until' accepts ISO 8601 "
                "(e.g. 2026-05-18T09:00:00+00:00) or natural language (e.g. 'tomorrow 9am')."
            ),
            inputSchema=_obj(
                {
                    "item_id": _ULID,
                    "until": {
                        "type": "string",
                        "description": "ISO 8601 or natural-language future time.",
                    },
                },
                required=["item_id", "until"],
            ),
        ),
        types.Tool(
            name="set_due",
            description=(
                "Set or clear a due date. Pass due=null to clear. "
                "Accepts ISO 8601 or natural language."
            ),
            inputSchema=_obj(
                {"item_id": _ULID, "due": {"oneOf": [{"type": "string"}, {"type": "null"}]}},
                required=["item_id", "due"],
            ),
        ),
        # Dependencies ------------------------------------------------------
        types.Tool(
            name="add_dependency",
            description=(
                "Record that 'blocker_id' must be done before 'blocked_id'. "
                "Rejects cycles and self-dependencies."
            ),
            inputSchema=_obj(
                {"blocker_id": _ULID, "blocked_id": _ULID},
                required=["blocker_id", "blocked_id"],
            ),
        ),
        types.Tool(
            name="remove_dependency",
            description="Remove a previously recorded blocker→blocked edge.",
            inputSchema=_obj(
                {"blocker_id": _ULID, "blocked_id": _ULID},
                required=["blocker_id", "blocked_id"],
            ),
        ),
        # Organize ----------------------------------------------------------
        types.Tool(
            name="set_project",
            description=(
                "Assign an item to a project, or pass project_id=null to remove "
                "it from its project."
            ),
            inputSchema=_obj(
                {"item_id": _ULID, "project_id": _ULID_OR_NULL},
                required=["item_id", "project_id"],
            ),
        ),
        types.Tool(
            name="add_tags",
            description=(
                "Add tags to an item. Names are normalized to lowercase "
                "dash-case. New tags are auto-created."
            ),
            inputSchema=_obj(
                {
                    "item_id": _ULID,
                    "tags": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                },
                required=["item_id", "tags"],
            ),
        ),
        types.Tool(
            name="remove_tags",
            description="Remove tags from an item (by name).",
            inputSchema=_obj(
                {
                    "item_id": _ULID,
                    "tags": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                },
                required=["item_id", "tags"],
            ),
        ),
        # Projects ----------------------------------------------------------
        types.Tool(
            name="create_project",
            description="Create a project. Pass parent_id to nest under an existing project.",
            inputSchema=_obj(
                {"name": {"type": "string", "minLength": 1}, "parent_id": _ULID},
                required=["name"],
            ),
        ),
        types.Tool(
            name="rename_project",
            description="Rename a project. Does not move it.",
            inputSchema=_obj(
                {"project_id": _ULID, "name": {"type": "string", "minLength": 1}},
                required=["project_id", "name"],
            ),
        ),
        types.Tool(
            name="move_project",
            description=(
                "Re-parent a project. Pass parent_id=null to make it a root project. "
                "Rejects cycles."
            ),
            inputSchema=_obj(
                {"project_id": _ULID, "parent_id": _ULID_OR_NULL},
                required=["project_id", "parent_id"],
            ),
        ),
        types.Tool(
            name="archive_project",
            description="Archive a project. Its items remain but are hidden from default reads.",
            inputSchema=_obj({"project_id": _ULID}, required=["project_id"]),
        ),
        types.Tool(
            name="list_projects",
            description=(
                "List all projects. Pass include_archived=true to also list archived projects."
            ),
            inputSchema=_obj(
                {"include_archived": {"type": "boolean", "default": False}},
            ),
        ),
        # Read & review -----------------------------------------------------
        types.Tool(
            name="find_items",
            description=(
                "Filter items by project, tags, task/done flags, due window, etc. "
                "Returns {items, truncated}. Use this for any list-style read. "
                "Defaults hide archived items and snoozed items."
            ),
            inputSchema=_obj(
                {
                    "project_id": _ULID,
                    "tag_ids": {
                        "type": "array",
                        "items": _ULID,
                        "description": "Match items having ALL listed tag IDs.",
                    },
                    "is_task": {"type": "boolean"},
                    "done": {"type": "boolean"},
                    "due_before": {"type": "string", "description": "ISO or natural language."},
                    "due_after": {"type": "string", "description": "ISO or natural language."},
                    "include_snoozed": {"type": "boolean", "default": False},
                    "include_archived": {"type": "boolean", "default": False},
                    "ready_only": {
                        "type": "boolean",
                        "default": False,
                        "description": "Only items whose blockers are all resolved.",
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
                    "offset": {"type": "integer", "minimum": 0, "default": 0},
                    "order_by": {
                        "type": "string",
                        "enum": ["created", "updated", "due", "title"],
                        "default": "updated",
                    },
                    "order": {
                        "type": "string",
                        "enum": ["asc", "desc"],
                        "default": "desc",
                    },
                },
            ),
        ),
        types.Tool(
            name="get_item",
            description=(
                "Read a single item with expanded relations: project name, tag names, "
                "blocker IDs, and IDs of items this one blocks."
            ),
            inputSchema=_obj({"item_id": _ULID}, required=["item_id"]),
        ),
        types.Tool(
            name="search",
            description=(
                "Full-text search across item title and body. Returns matching live items only."
            ),
            inputSchema=_obj(
                {
                    "text": {"type": "string", "minLength": 1},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                },
                required=["text"],
            ),
        ),
        types.Tool(
            name="today",
            description=(
                "Daily triage view. Returns four buckets: overdue, due_today, "
                "snoozed_waking_today, recently_done (last 24h)."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="inbox",
            description="Items with no project, not snoozed, not archived.",
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="review",
            description=(
                "Weekly review buckets since a date. Returns created, completed, "
                "still_open, and stale (open + not updated since 'since')."
            ),
            inputSchema=_obj(
                {
                    "since": {
                        "type": "string",
                        "description": "ISO or natural language. Start of the review window.",
                    }
                },
                required=["since"],
            ),
        ),
        # GitHub adapter ----------------------------------------------------
        types.Tool(
            name="github_sync",
            description=(
                "Pull updates from the configured GitHub repository into the local cache. "
                "Run this after editing issues outside Claude, or when cached data feels stale. "
                "Idempotent. Only valid when storage_backend=github."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="github_sync_status",
            description=(
                "Show cache counts (items, milestones, labels), last sync time, and GitHub "
                "rate-limit status. No API call — diagnostic only. Only valid when "
                "storage_backend=github."
            ),
            inputSchema=_obj({}),
        ),
        # Todoist adapter ---------------------------------------------------
        types.Tool(
            name="todoist_sync",
            description=(
                "Pull updates from the configured Todoist account into the local cache. "
                "Run this after editing tasks in Todoist directly, or when cached data feels "
                "stale. Idempotent. Only valid when storage_backend=todoist."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="todoist_sync_status",
            description=(
                "Show cache counts (items, projects, labels), last sync time, sync token, and "
                "Todoist rate-limit status. No API call — diagnostic only. Only valid when "
                "storage_backend=todoist."
            ),
            inputSchema=_obj({}),
        ),
        # Azure DevOps adapter -----------------------------------------------
        types.Tool(
            name="azure_sync",
            description=(
                "Pull updates from the configured Azure DevOps project into the local cache. "
                "Run after editing work items in Azure Boards directly, or when cached data "
                "feels stale. Idempotent. Only valid when storage_backend=azure."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="azure_sync_status",
            description=(
                "Show cache counts (items, projects, tags), last sync time, and Azure DevOps "
                "rate-limit status. No API call — diagnostic only. Only valid when "
                "storage_backend=azure."
            ),
            inputSchema=_obj({}),
        ),
        # Notion adapter ----------------------------------------------------
        types.Tool(
            name="notion_sync",
            description=(
                "Pull updates from the configured Notion database into the local cache. "
                "Run after editing pages in Notion directly, or when cached data feels "
                "stale. Idempotent. Only valid when storage_backend=notion."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="notion_sync_status",
            description=(
                "Show cache counts (items, projects, tags), last sync time, and Notion "
                "rate-limit status. No API call — diagnostic only. Only valid when "
                "storage_backend=notion."
            ),
            inputSchema=_obj({}),
        ),
        # Blob adapters (Dropbox / S3 / Google Drive) -----------------------
        types.Tool(
            name="blob_sync",
            description=(
                "Pull the latest dataset from the blob backend (Dropbox, S3, or Google "
                "Drive) into the local cache. Run when another device may have written. "
                "Only valid when storage_backend is dropbox, s3, or gdrive."
            ),
            inputSchema=_obj({}),
        ),
        types.Tool(
            name="blob_sync_status",
            description=(
                "Show cache counts (items, projects, tags), last sync time, and which "
                "blob store is configured. No API call. Only valid for a blob backend."
            ),
            inputSchema=_obj({}),
        ),
    ]


def tool_names() -> set[str]:
    """Public-tool names — used by tests to keep the catalog in sync with Tools."""
    return {t.name for t in tool_catalog()}
