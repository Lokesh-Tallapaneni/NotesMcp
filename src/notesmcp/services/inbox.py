"""The review queue and the activity feed built from the change log."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import ensure_may_bulk_review
from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.sync_changes import SOURCE_ACTOR_PREFIX
from notesmcp.services.pagination import (
    PageFields,
    clip_limit,
    keyset_page,
    query_fingerprint,
    read_after_id,
)

MAX_REVIEW_ROWS = limits.MAX_REVIEW_ROWS
MAX_FEED_ROWS = limits.MAX_FEED_ROWS


# The server's own housekeeping; any other unkeyed in-process write is the owner's.
HOUSEKEEPING_OPS = frozenset({"purge_item", "import_remote"})


def actor_kind(r: dict[str, Any]) -> str:
    """Who made a logged change: "agent", "system" (housekeeping), "source" (a sync) or "person"."""
    if r.get("by_agent"):
        return "agent"
    if str(r.get("actor_prefix") or "").startswith(SOURCE_ACTOR_PREFIX):
        return "source"
    if r.get("actor_prefix") == "system" and r.get("op") in HOUSEKEEPING_OPS:
        return "system"
    return "person"


def _change_row(r: dict[str, Any]) -> dict[str, Any]:
    """The fields every change-log entry shows, whichever list it appears in."""
    return {
        "id": r["id"],
        "item_id": r["item_id"],
        "item_title": r["item_title"],
        "source": r["item_source"],
        "is_task": None if r["item_is_task"] is None else bool(r["item_is_task"]),
        "op": r["op"],
        "actor": r["actor_label"],
        "actor_kind": actor_kind(r),
        "is_agent": bool(r["by_agent"]),
        "at": r["at"],
    }


def review_status(row: dict[str, Any]) -> str | None:
    """Where an agent's change stands in the owner's review, or None when it is not reviewed."""
    if not row["by_agent"] or not row["diff"] or str(row["op"]).startswith("refused:"):
        return None
    return str(row["review_state"]) if row["reviewed_at"] is not None else "pending"


async def _names(agg: AggregatorService, diffs: list[dict[str, Any] | None]) -> dict[str, str]:
    """Names for the project and parent ids a diff mentions, so a change can say "Home"."""
    ids: set[tuple[str, str]] = set()
    for diff in diffs:
        for key in ("project_id", "parent_id"):
            for value in (diff or {}).get(key, []):
                if value:
                    ids.add((key, str(value)))
    projects = await agg.cache.get_project_rows_by_ids(
        sorted(v for k, v in ids if k == "project_id")
    )
    items = await agg.cache.get_item_rows_by_ids(sorted(v for k, v in ids if k == "parent_id"))
    names = {str(r["id"]): str(r["name"] or "") for r in projects}
    names.update({str(r["id"]): str(r["title"] or "") for r in items})
    return names


async def _previews(
    agg: AggregatorService, rows: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Each created item as it looks now: title, project, due date and the start of its notes."""
    created = sorted({str(r["item_id"]) for r in rows if r["op"] == "add_item"})
    items = await agg.cache.get_item_rows_by_ids(created)
    project_ids = sorted({str(i["project_id"]) for i in items if i.get("project_id")})
    projects = {str(p["id"]): p for p in await agg.cache.get_project_rows_by_ids(project_ids)}
    previews: dict[str, dict[str, Any]] = {}
    for item in items:
        project = projects.get(str(item.get("project_id")))
        body = str(item.get("body") or "").strip()
        previews[str(item["id"])] = {
            "title": item["title"],
            "project_name": project["name"] if project else None,
            "due_at": item.get("due_at"),
            "is_task": bool(item.get("is_task")),
            "excerpt": body[:160] + ("…" if len(body) > 160 else ""),
        }
    return previews


class ReviewedChange(TypedDict):
    id: int
    item_id: str
    review_state: str


async def _reviewed(agg: AggregatorService, change_id: int) -> ReviewedChange:
    row = await agg.cache.get_change(change_id)
    if row is None:
        raise NotFoundError(f"change not found: {change_id}")
    return {
        "id": int(row["id"]),
        "item_id": str(row["item_id"]),
        "review_state": str(row["review_state"]),
    }


async def accept_change(agg: AggregatorService, change_id: int) -> ReviewedChange:
    """Keep an agent's change; answers the change as it now stands."""
    await agg.accept_change(change_id)
    return await _reviewed(agg, change_id)


async def revert_change(agg: AggregatorService, change_id: int) -> ReviewedChange:
    """Restore the values the change replaced (refused if the item changed again since)."""
    await agg.revert_change(change_id)
    return await _reviewed(agg, change_id)


class UnreviewedChanges(PageFields):
    items: list[dict[str, Any]]
    names: dict[str, str]
    total: int


class ActivityFeed(PageFields):
    items: list[dict[str, Any]]
    names: dict[str, str]


async def unreviewed_changes(
    agg: AggregatorService, limit: int, cursor: str | None = None
) -> UnreviewedChanges:
    """Unreviewed changes by API keys, newest first: diff, a preview for creates, and names.

    ``total`` counts every change still waiting; the cursor continues below the last id shown,
    so accepting changes between pages cannot skip one."""
    size = clip_limit(limit, MAX_REVIEW_ROWS)
    query = query_fingerprint("inbox_changes")
    before = read_after_id(cursor, query)
    found = await agg.cache.list_unreviewed_changes(limit=size + 1, before_id=before)
    page = keyset_page(found, size, query, lambda r: int(r["id"]))
    rows = page.window
    diffs = [json.loads(r["diff"]) for r in rows]
    previews = await _previews(agg, rows)
    return {
        "total": await agg.cache.count_unreviewed_changes(),
        "next_cursor": page.next_cursor,
        "limit": page.limit,
        "items": [
            {
                **_change_row(r),
                "diff": diff,
                "preview": previews.get(str(r["item_id"])) if r["op"] == "add_item" else None,
            }
            for r, diff in zip(rows, diffs, strict=True)
        ],
        "names": await _names(agg, diffs),
    }


def _refused_scope(op: str) -> str | None:
    """The scope a refused write needed (ops look like ``refused:mark_done:write``)."""
    parts = op.split(":")
    return parts[2] if parts[0] == "refused" and len(parts) == 3 else None


async def activity_feed(
    agg: AggregatorService, *, limit: int, days: int, cursor: str | None = None
) -> ActivityFeed:
    """Every logged change (who, what, when, diff, review state), newest first."""
    limit = clip_limit(limit, MAX_FEED_ROWS)
    if not 1 <= days <= 365:
        raise ValidationError(field="days", reason="must be between 1 and 365")
    since = agg.local_day.now() - timedelta(days=days)
    query = query_fingerprint("activity_feed", days)
    before = read_after_id(cursor, query)
    found = await agg.cache.list_changes(limit=limit + 1, before_id=before, since=since)
    rows = keyset_page(found, limit, query, lambda r: int(r["id"]))
    names = await _names(agg, [json.loads(r["diff"]) if r["diff"] else None for r in rows.window])
    return {
        "next_cursor": rows.next_cursor,
        "limit": rows.limit,
        "names": names,
        "items": [
            {
                **_change_row(r),
                "item_exists": bool(r["item_exists"]),
                "diff": json.loads(r["diff"]) if r["diff"] else None,
                "review": r["review_state"],
                "refused": str(r["op"]).startswith("refused:"),
                "needed": _refused_scope(str(r["op"])),
                "revertable": bool(r["diff"])
                and r["reviewed_at"] is None
                and bool(r["by_agent"])
                and not str(r["item_id"]).startswith("tag:"),
            }
            for r in rows.window
        ],
    }


async def accept_all(agg: AggregatorService) -> int:
    """Accept every unreviewed change; returns how many. Agent keys are refused."""
    ensure_may_bulk_review()
    accepted = 0
    # In batches, so one call clears the whole queue the badge counts without one huge write.
    while (batch := await agg.cache.accept_unreviewed_changes(limit=MAX_REVIEW_ROWS)) > 0:
        accepted += batch
        if batch < MAX_REVIEW_ROWS:
            break
    return accepted
