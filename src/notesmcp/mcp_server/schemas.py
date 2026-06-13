"""Tool description registry for the Veloce-based MCP server.

Veloce auto-derives input JSON Schemas from each `Tools` method's type
hints; this module owns only the human-facing description string for
each tool, keyed by the method name on `notesmcp.mcp_server.tools.Tools`.
"""

from __future__ import annotations

TOOL_DESCRIPTIONS: dict[str, str] = {
    "add_item": (
        "Capture a new item (note or task). If 'title' is omitted, it is derived "
        "from the first non-empty line of 'body'. Tags are auto-created by name "
        "(lowercased, dash-case). Returns the created item."
    ),
    "update_item": (
        "Edit an existing item's title/body/is_task. Pass only fields to change. "
        "Returns updated item."
    ),
    "set_body": (
        "Replace an item's markdown body in one call. Use for note-style edits."
    ),
    "archive_item": (
        "Soft-delete (archive) an item. Hidden from default reads; visible with "
        "include_archived=true."
    ),
    "mark_done": (
        "Mark a task done. Refuses if the item is a note (not a task) or has "
        "unresolved blocker dependencies. Pass force=true to override blockers."
    ),
    "mark_undone": "Re-open a previously completed task.",
    "snooze": (
        "Hide item from default reads until a future time. 'until' accepts ISO "
        "8601 (e.g. 2026-05-18T09:00:00+00:00) or natural language "
        "(e.g. 'tomorrow 9am')."
    ),
    "set_due": (
        "Set or clear a due date. Pass due=null to clear. Accepts ISO 8601 or "
        "natural language."
    ),
    "add_dependency": (
        "Record that 'blocker_id' must be done before 'blocked_id'. Rejects "
        "cycles and self-dependencies."
    ),
    "remove_dependency": "Remove a previously recorded blocker→blocked edge.",
    "set_project": (
        "Assign an item to a project, or pass project_id=null to remove it from "
        "its project."
    ),
    "add_tags": (
        "Add tags to an item. Names are normalized to lowercase dash-case. New "
        "tags are auto-created."
    ),
    "remove_tags": "Remove tags from an item (by name).",
    "create_project": (
        "Create a project. Pass parent_id to nest under an existing project."
    ),
    "rename_project": "Rename a project. Does not move it.",
    "move_project": (
        "Re-parent a project. Pass parent_id=null to make it a root project. "
        "Rejects cycles."
    ),
    "archive_project": (
        "Archive a project. Its items remain but are hidden from default reads."
    ),
    "list_projects": (
        "List all projects. Pass include_archived=true to also list archived "
        "projects."
    ),
    "find_items": (
        "Filter items by project, tags, task/done flags, due window, etc. "
        "Returns {items, truncated}. Use this for any list-style read. Defaults "
        "hide archived items and snoozed items."
    ),
    "get_item": (
        "Read a single item with expanded relations: project name, tag names, "
        "blocker IDs, and IDs of items this one blocks."
    ),
    "search": (
        "Full-text search across item title and body. Returns matching live "
        "items only."
    ),
    "today": (
        "Daily triage view. Returns four buckets: overdue, due_today, "
        "snoozed_waking_today, recently_done (last 24h)."
    ),
    "inbox": "Items with no project, not snoozed, not archived.",
    "review": (
        "Weekly review buckets since a date. Returns created, completed, "
        "still_open, and stale (open + not updated since 'since')."
    ),
    "github_sync": (
        "Pull updates from the configured GitHub repository into the local "
        "cache. Run this after editing issues outside Claude, or when cached "
        "data feels stale. Idempotent. Only valid when storage_backend=github."
    ),
    "github_sync_status": (
        "Show cache counts (items, milestones, labels), last sync time, and "
        "GitHub rate-limit status. No API call — diagnostic only. Only valid "
        "when storage_backend=github."
    ),
    "todoist_sync": (
        "Pull updates from the configured Todoist account into the local cache. "
        "Run this after editing tasks in Todoist directly, or when cached data "
        "feels stale. Idempotent. Only valid when storage_backend=todoist."
    ),
    "todoist_sync_status": (
        "Show cache counts (items, projects, labels), last sync time, sync "
        "token, and Todoist rate-limit status. No API call — diagnostic only. "
        "Only valid when storage_backend=todoist."
    ),
    "azure_sync": (
        "Pull updates from the configured Azure DevOps project into the local "
        "cache. Run after editing work items in Azure Boards directly, or when "
        "cached data feels stale. Idempotent. Only valid when "
        "storage_backend=azure."
    ),
    "azure_sync_status": (
        "Show cache counts (items, projects, tags), last sync time, and Azure "
        "DevOps rate-limit status. No API call — diagnostic only. Only valid "
        "when storage_backend=azure."
    ),
    "notion_sync": (
        "Pull updates from the configured Notion database into the local cache. "
        "Run after editing pages in Notion directly, or when cached data feels "
        "stale. Idempotent. Only valid when storage_backend=notion."
    ),
    "notion_sync_status": (
        "Show cache counts (items, projects, tags), last sync time, and Notion "
        "rate-limit status. No API call — diagnostic only. Only valid when "
        "storage_backend=notion."
    ),
    "blob_sync": (
        "Pull the latest dataset from the blob backend (Dropbox, S3, or Google "
        "Drive) into the local cache. Run when another device may have written. "
        "Only valid when storage_backend is dropbox, s3, or gdrive."
    ),
    "blob_sync_status": (
        "Show cache counts (items, projects, tags), last sync time, and which "
        "blob store is configured. No API call. Only valid for a blob backend."
    ),
}

__all__ = ["TOOL_DESCRIPTIONS"]
