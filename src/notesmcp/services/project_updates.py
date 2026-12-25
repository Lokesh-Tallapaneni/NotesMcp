"""Project status updates and target dates."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.services._shared import require_project
from notesmcp.services.pagination import (
    Page,
    clip_limit,
    pair_cursor,
    query_fingerprint,
    read_pair_cursor,
)

HEALTHS = ("on_track", "at_risk", "off_track")
MAX_UPDATE_CHARS = limits.MAX_PROJECT_UPDATE_CHARS
MAX_LIST = 200
# Off track from one open task in this many overdue, or one overdue for more than this many days.
_OFF_TRACK_SHARE = 4
_OFF_TRACK_DAYS = 7


def project_health(
    reported: str | None, *, overdue: int, waiting: int, open_tasks: int, oldest_overdue_days: int
) -> str:
    """A posted health wins; otherwise overdue work is graded by how much and how late.

    Off track: two or more overdue tasks that are a quarter of the open work, or one of them over
    a week late. Any other overdue or blocked work is at risk.
    """
    if reported is not None:
        return reported
    much = overdue * _OFF_TRACK_SHARE >= open_tasks
    if overdue >= 2 and (much or oldest_overdue_days > _OFF_TRACK_DAYS):
        return "off_track"
    return "at_risk" if overdue or waiting else "on_track"


async def list_updates(
    agg: AggregatorService, project_id: str, limit: int, cursor: str | None = None
) -> Page[dict[str, Any]]:
    """Status updates on a project, newest first; the cursor continues below the last one shown."""
    size = clip_limit(limit, MAX_LIST)
    await require_project(agg, project_id)
    query = query_fingerprint("project_updates", project_id)
    before = read_pair_cursor("u", cursor, query)
    rows = await agg.cache.list_project_updates(project_id, limit=size + 1, before=before)
    window, more = rows[:size], len(rows) > size
    last = window[-1] if more and window else None
    following = pair_cursor("u", str(last["created_at"]), str(last["id"]), query) if last else None
    return Page(window=window, next_cursor=following, limit=size)


async def post_update(
    agg: AggregatorService, project_id: str, *, body: str, health: str | None, author: str
) -> dict[str, Any]:
    """Validate and store a status update."""
    await require_project(agg, project_id, "write")
    text = body.strip()
    if not text:
        raise ValidationError(field="body", reason="an update needs some text")
    if len(text) > MAX_UPDATE_CHARS:
        raise ValidationError(
            field="body", reason=f"an update is at most {MAX_UPDATE_CHARS} characters"
        )
    if health is not None and health not in HEALTHS:
        raise ValidationError(field="health", reason=f"health must be one of {', '.join(HEALTHS)}")
    return await agg.cache.add_project_update(project_id, author=author, body=text, health=health)


def parse_target(agg: AggregatorService, target: str | None) -> datetime | None:
    """A target from a date or plain words; ``None`` clears it."""
    if target is None:
        return None
    if not target.strip():
        raise ValidationError(field="target", reason="send a date or words; null clears it")
    try:
        when = parse_when(target, day=agg.local_day)
    except ValueError as exc:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}") from exc
    if when is None:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}")
    return when


async def set_target(agg: AggregatorService, project_id: str, target: str | None) -> str | None:
    """Set the target from a date or words (``None`` clears it); returns the stored ISO date."""
    when = parse_target(agg, target)
    await require_project(agg, project_id, "write")
    await agg.cache.set_project_target(project_id, when)
    return when.isoformat() if when is not None else None


async def target_of(agg: AggregatorService, project_id: str) -> str | None:
    """One project's stored target date (ISO), or None."""
    return await agg.cache.get_project_target(project_id)


async def targets_by_project(agg: AggregatorService) -> dict[str, str]:
    """Every project's stored target date (ISO), by project id."""
    return {
        str(row["project_id"]): str(row["target_at"])
        for row in await agg.cache.list_project_targets()
    }
