"""The review queue and the activity feed built from the change log."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import ensure_may_bulk_review
from notesmcp.services.pagination import clip_limit, clip_offset

MAX_REVIEW_ROWS = 500
MAX_FEED_ROWS = 200


# The server's own housekeeping; any other unkeyed in-process write is the owner's.
HOUSEKEEPING_OPS = frozenset({"purge_item", "import_remote"})


def actor_kind(r: dict[str, Any]) -> str:
    """Who made a logged change: "agent" (an agent key), "system" (housekeeping), else "person"."""
    if r.get("by_agent"):
        return "agent"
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
    names: dict[str, str] = {}
    for key, value in ids:
        row = (
            await agg.cache.get_project_row(value)
            if key == "project_id"
            else await agg.cache.get_item_row(value)
        )
        if row is not None:
            names[value] = str(row.get("name") or row.get("title") or "")
    return names


async def _preview(agg: AggregatorService, row: dict[str, Any]) -> dict[str, Any] | None:
    """A new item as it looks now: title, project, due date and the start of its notes."""
    if row["op"] != "add_item":
        return None
    item = await agg.cache.get_item_row(str(row["item_id"]))
    if item is None:
        return None
    project = (
        await agg.cache.get_project_row(str(item["project_id"])) if item.get("project_id") else None
    )
    body = str(item.get("body") or "").strip()
    return {
        "title": item["title"],
        "project_name": project["name"] if project else None,
        "due_at": item.get("due_at"),
        "is_task": bool(item.get("is_task")),
        "excerpt": body[:160] + ("…" if len(body) > 160 else ""),
    }


async def unreviewed_changes(agg: AggregatorService, limit: int, offset: int = 0) -> dict[str, Any]:
    """Unreviewed changes by API keys, newest first: diff, a preview for creates, and names."""
    size, start = clip_limit(limit, MAX_REVIEW_ROWS), clip_offset(offset)
    rows = await agg.cache.list_unreviewed_changes(limit=size + 1, offset=start)
    more = len(rows) > size
    rows = rows[:size]
    diffs = [json.loads(r["diff"]) for r in rows]
    return {
        "count": await agg.cache.count_unreviewed_changes(),
        "next_offset": start + size if more else None,
        "changes": [
            {**_change_row(r), "diff": diff, "preview": await _preview(agg, r)}
            for r, diff in zip(rows, diffs, strict=True)
        ],
        "names": await _names(agg, diffs),
    }


def _refused_scope(op: str) -> str | None:
    """The scope a refused write needed (ops look like ``refused:mark_done:write``)."""
    parts = op.split(":")
    return parts[2] if parts[0] == "refused" and len(parts) == 3 else None


async def activity_feed(
    agg: AggregatorService, *, limit: int, offset: int, days: int
) -> dict[str, Any]:
    """Every logged change (who, what, when, diff, review state), newest first."""
    limit = clip_limit(limit, MAX_FEED_ROWS)
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    rows = await agg.cache.list_changes(limit=limit + 1, offset=max(0, offset), since=since)
    names = await _names(agg, [json.loads(r["diff"]) if r["diff"] else None for r in rows[:limit]])
    truncated = len(rows) > limit
    return {
        "truncated": truncated,
        "next_offset": max(0, offset) + limit if truncated else None,
        "names": names,
        "events": [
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
            for r in rows[:limit]
        ],
    }


async def accept_all(agg: AggregatorService) -> int:
    """Accept every unreviewed change; returns how many. Agent keys are refused."""
    ensure_may_bulk_review()
    return await agg.cache.accept_unreviewed_changes(limit=MAX_REVIEW_ROWS)
