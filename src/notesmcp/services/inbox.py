"""The change log as one list (activity, review queue, an item's history) and its review."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import ensure_may_bulk_review
from notesmcp.core import limits
from notesmcp.core.change_log import CHANGE_KINDS, actor_kind
from notesmcp.core.errors import NotFoundError, ValidationError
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


class ChangeRow(TypedDict):
    """The fields every change-log entry shows, whichever list it appears in."""

    id: int
    item_id: str
    item_title: str | None
    source: str | None
    is_task: bool | None
    op: str
    actor: str | None
    actor_kind: str
    is_agent: bool
    at: str


class ChangePreview(TypedDict):
    """A created item as it looks now: title, project, due date and the start of its notes."""

    title: str
    project_name: str | None
    due_at: str | None
    is_task: bool
    excerpt: str


class ChangeEntry(ChangeRow):
    request_id: str | None
    item_exists: bool
    diff: dict[str, Any] | None
    review: str | None
    refused: bool
    needed: str | None
    revertable: bool
    preview: ChangePreview | None


def _change_row(r: dict[str, Any]) -> ChangeRow:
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


async def _previews(agg: AggregatorService, rows: list[dict[str, Any]]) -> dict[str, ChangePreview]:
    """Each created item as it looks now: title, project, due date and the start of its notes."""
    created = sorted({str(r["item_id"]) for r in rows if r["op"] == "add_item"})
    items = await agg.cache.get_item_rows_by_ids(created)
    project_ids = sorted({str(i["project_id"]) for i in items if i.get("project_id")})
    projects = {str(p["id"]): p for p in await agg.cache.get_project_rows_by_ids(project_ids)}
    previews: dict[str, ChangePreview] = {}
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
    review_state: str | None  # None once a change was put back and waits in Review again


async def _reviewed(agg: AggregatorService, change_id: int) -> ReviewedChange:
    row = await agg.cache.get_change(change_id)
    if row is None:
        raise NotFoundError(f"change not found: {change_id}")
    return {
        "id": int(row["id"]),
        "item_id": str(row["item_id"]),
        "review_state": None if row["review_state"] is None else str(row["review_state"]),
    }


async def accept_change(agg: AggregatorService, change_id: int) -> ReviewedChange:
    """Keep an agent's change; answers the change as it now stands."""
    await agg.accept_change(change_id)
    return await _reviewed(agg, change_id)


async def revert_change(agg: AggregatorService, change_id: int) -> ReviewedChange:
    """Restore the values the change replaced (refused if the item changed again since)."""
    await agg.revert_change(change_id)
    return await _reviewed(agg, change_id)


async def restore_change(
    agg: AggregatorService, change_id: int, *, was: str | None = None
) -> ReviewedChange:
    """Take back a review: an undone change is applied again, a kept one waits in Review again.
    ``was`` names the review to take back: refused when the change has the other one by now."""
    if was is not None and was not in REVIEW_STATES:
        raise ValidationError(field="was", reason=f"must be {' or '.join(REVIEW_STATES)}")
    await agg.restore_change(change_id, was)
    return await _reviewed(agg, change_id)


class ChangePage(PageFields):
    items: list[ChangeEntry]
    names: dict[str, str]
    total: int | None


REVIEW_FILTERS = ("pending",)
WHO_FILTERS = ("agents", "people")
REVIEW_STATES = ("accepted", "reverted")


def _refused_scope(op: str) -> str | None:
    """The scope a refused write needed (ops look like ``refused:mark_done:write``)."""
    parts = op.split(":")
    return parts[2] if parts[0] == "refused" and len(parts) == 3 else None


def _entry(r: dict[str, Any], diff: Any, preview: ChangePreview | None) -> ChangeEntry:
    return {
        **_change_row(r),
        "request_id": r.get("request_id"),
        "item_exists": bool(r["item_exists"]),
        "diff": diff,
        "review": review_status(r),
        "refused": str(r["op"]).startswith("refused:"),
        "needed": _refused_scope(str(r["op"])),
        "revertable": bool(r["diff"]) and r["reviewed_at"] is None and bool(r["by_agent"]),
        "preview": preview if r["op"] == "add_item" else None,
    }


async def list_changes(
    agg: AggregatorService,
    *,
    limit: int,
    cursor: str | None = None,
    item_id: str | None = None,
    review: str | None = None,
    days: int | None = None,
    who: str | None = None,
    op: str | None = None,
    kind: str | None = None,
) -> ChangePage:
    """The change log newest first (who, what, when, diff, review state), filtered to one item,
    to changes still waiting for review, to the last ``days``, to agents or people (``who``),
    to one ``op``, or to one ``kind`` of change (``CHANGE_KINDS``; "refused" is every refused
    write, whatever access it lacked).

    The cursor continues below the last change id shown, so changes made or reviewed between
    pages never repeat or skip a row; ``total`` counts every change still waiting for review."""
    if review is not None and review not in REVIEW_FILTERS:
        raise ValidationError(field="review", reason="must be pending")
    if days is not None and not 1 <= days <= 365:
        raise ValidationError(field="days", reason="must be between 1 and 365")
    if who is not None and who not in WHO_FILTERS:
        raise ValidationError(field="who", reason="must be agents or people")
    if op is not None and not op.strip():
        raise ValidationError(field="op", reason="must not be empty")
    if op == "refused":  # no write has this op; an empty page would read as "nothing was refused"
        raise ValidationError(field="op", reason="use kind=refused for every refused write")
    if kind is not None and kind not in CHANGE_KINDS:
        raise ValidationError(field="kind", reason=f"must be one of {', '.join(CHANGE_KINDS)}")
    pending = review == "pending"
    size = clip_limit(limit, MAX_REVIEW_ROWS if pending else MAX_FEED_ROWS)
    if item_id is not None and await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")
    since = agg.local_day.now() - timedelta(days=days) if days is not None else None
    query = query_fingerprint("list_changes", item_id, review, days, who, op, kind)
    before = read_after_id(cursor, query)
    found = await agg.cache.list_changes(
        limit=size + 1,
        before_id=before,
        since=since,
        item_id=item_id,
        pending_review=pending,
        by_agent=None if who is None else who == "agents",
        op=op,
        kind=kind,
    )
    page = keyset_page(found, size, query, lambda r: int(r["id"]))
    rows = page.window
    previews = await _previews(agg, rows)
    diffs = [json.loads(r["diff"]) if r["diff"] else None for r in rows]
    names = await _names(agg, diffs)
    return {
        "next_cursor": page.next_cursor,
        "limit": page.limit,
        "total": await agg.cache.count_unreviewed_changes() if pending else None,
        "names": names,
        "items": [
            _entry(r, diff, previews.get(str(r["item_id"])))
            for r, diff in zip(rows, diffs, strict=True)
        ],
    }


async def accept_all(agg: AggregatorService, *, up_to_id: int | None = None) -> list[int]:
    """Accept every unreviewed change, or with ``up_to_id`` every one up to the newest the person
    saw (so a change that arrived since is not kept unseen); returns their ids,
    newest first, so an Undo takes back these and no others. Agent keys are refused."""
    ensure_may_bulk_review()
    if up_to_id is not None and up_to_id < 1:
        raise ValidationError(field="up_to_id", reason="must be a change id (1 or more)")
    accepted: list[int] = []
    # In batches, so one call clears the whole queue the badge counts without one huge write.
    while batch := await agg.cache.accept_unreviewed_changes(
        limit=MAX_REVIEW_ROWS, up_to_id=up_to_id
    ):
        accepted += batch
        if len(batch) < MAX_REVIEW_ROWS:
            break
    return sorted(accepted, reverse=True)  # a change may arrive between two batches
