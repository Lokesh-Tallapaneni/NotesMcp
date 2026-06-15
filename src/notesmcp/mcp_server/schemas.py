"""Tool description registry for the Veloce-based MCP server.

Veloce auto-derives input JSON Schemas from each `Tools` method's type
hints; this module owns only the human-facing description string for
each tool, keyed by the method name on `notesmcp.mcp_server.tools.Tools`.
"""

from __future__ import annotations

TOOL_DESCRIPTIONS: dict[str, str] = {
    "update_item": (
        "Edit an existing item's title/body/is_task. Pass only fields to change. "
        "Returns updated item."
    ),
    "set_due": (
        "Set or clear a due date. Pass due=null to clear. Accepts ISO 8601 or natural language."
    ),
    "add_dependency": (
        "Record that 'blocker_id' must be done before 'blocked_id'. Rejects "
        "cycles and self-dependencies."
    ),
    "remove_dependency": "Remove a previously recorded blocker→blocked edge.",
    "set_project": (
        "Assign an item to a project, or pass project_id=null to remove it from its project."
    ),
    "add_tags": (
        "Add tags to an item. Names are normalized to lowercase dash-case. New "
        "tags are auto-created."
    ),
    "remove_tags": "Remove tags from an item (by name).",
    "create_project": ("Create a project. Pass parent_id to nest under an existing project."),
    "rename_project": "Rename a project. Does not move it.",
    "move_project": (
        "Re-parent a project. Pass parent_id=null to make it a root project. Rejects cycles."
    ),
    "archive_project": ("Archive a project. Its items remain but are hidden from default reads."),
    "list_projects": (
        "List all projects. Pass include_archived=true to also list archived projects."
    ),
    "find_items": (
        "Filter items by project, tags, task/done flags, due window, etc. "
        "Returns {items, truncated}. Use this for any list-style read. Defaults "
        "hide archived items and snoozed items."
    ),
    "search": ("Full-text search across item title and body. Returns matching live items only."),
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
    "list_tags": (
        "List tags with their item counts. Returns "
        "{tags: [{name, item_count}, ...], truncated: bool} sorted by count desc. "
        "Capped at 200 tags; truncated=true when more exist."
    ),
    "recent_activity": (
        "Last N item events across the workspace: created / completed / archived / "
        "edited. Returns {events: [{kind, item_id, title, occurred_at}, ...]} "
        "ordered newest first. Defaults to limit=10."
    ),
    "ready_to_work": (
        "Open tasks whose every blocker is already done. Useful for "
        "'what should I pick up next?'. Returns {items: [...]}."
    ),
    "stale_tasks": (
        "Open tasks not updated in min_age_days. Helps spot abandoned work. Returns {items: [...]}."
    ),
    "backend_info": (
        "Identity of the active storage backend: {backend, identity, is_remote}. "
        "identity is a secrets-free dict (e.g. {repo: owner/name} for github)."
    ),
    "list_sources": (
        "List configured sources with name / identity / is_remote / items_total / "
        "assigned_to_me / last_sync_age_secs / health / error. Use to see what's wired."
    ),
    "source_status": (
        "Per-source diagnostic snapshot: last_sync_at, items_cached, rate-limit, last error. "
        "No API call. Pass the source name (e.g. 'github')."
    ),
    "sync_source": (
        "Manually trigger a sync for one source. Returns the SyncResult once the sync "
        "completes. Pass the source name."
    ),
    "sync_all": (
        "Fan-out sync across every configured remote source. Returns "
        "{results: {name -> SyncResult}}."
    ),
    "source_health_check": (
        "Force a live API ping for one source. Returns {healthy, latency_ms, exc_class}. "
        "Pass the source name."
    ),
    "find_assigned_to_me": (
        "Items where assigned_to_me=True. Optional `source` filter narrows the query to one "
        "backend. Returns {items: [...]}."
    ),
    "bulk_snooze": (
        "Snooze every item matching the query until `until`. Skips remote (read-only) items "
        "per-item with reason='read_only'. Use this instead of calling snooze N times. "
        "`query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    "bulk_archive": (
        "Archive every item matching the query. Skips remote (read-only) items per-item "
        "with reason='read_only'. Use this instead of calling archive_item N times. "
        "`query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    "bulk_tag": (
        "Add and/or remove tags on every item matching the query. At least one of `add` or "
        "`remove` must be non-empty. Skips remote (read-only) items per-item with "
        "reason='read_only'. `query` accepts the same fields as find_items. Returns "
        "{matched, applied, skipped, skipped_items, duration_ms}."
    ),
    "agent_context": (
        "One-shot LLM briefing: overdue, due_today, assigned_to_me, inbox, stale, plus "
        "snoozed_waking_today, recently_done, source health and counts. Deduplicated by item id "
        "(an overdue assigned-to-me item appears only under overdue). Use as the FIRST call when "
        "answering 'what's on my plate' — saves chaining 5+ tools."
    ),
}

__all__ = ["TOOL_DESCRIPTIONS"]
