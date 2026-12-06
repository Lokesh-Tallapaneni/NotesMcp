"""Project status updates and target dates."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.services._shared import require_project
from notesmcp.services.pagination import clip_limit, clip_offset

HEALTHS = ("on_track", "at_risk", "off_track")
MAX_UPDATE_CHARS = limits.MAX_PROJECT_UPDATE_CHARS
MAX_LIST = 200


async def list_updates(
    agg: AggregatorService, project_id: str, limit: int, offset: int = 0
) -> tuple[list[dict[str, Any]], int | None]:
    """Status updates on a project, newest first, and where the next page starts (None if last)."""
    size, start = clip_limit(limit, MAX_LIST), clip_offset(offset)
    await require_project(agg, project_id)
    rows = await agg.cache.list_project_updates(project_id, limit=size + 1, offset=start)
    return rows[:size], (start + size if len(rows) > size else None)


async def post_update(
    agg: AggregatorService, project_id: str, *, body: str, health: str | None, author: str
) -> dict[str, Any]:
    """Validate and store a status update."""
    await require_project(agg, project_id)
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


async def set_target(agg: AggregatorService, project_id: str, target: str | None) -> str | None:
    """Set the target from a date or plain words (empty clears it); returns the stored ISO date."""
    await require_project(agg, project_id)
    if target is None or not target.strip():
        await agg.cache.set_project_target(project_id, None)
        return None
    try:
        when = parse_when(target, day=agg.local_day)
    except ValueError as exc:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}") from exc
    if when is None:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}")
    await agg.cache.set_project_target(project_id, when)
    return when.isoformat()
