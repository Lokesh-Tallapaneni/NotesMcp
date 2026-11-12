"""Project status updates and target dates."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import NotFoundError, ValidationError

HEALTHS = ("on_track", "at_risk", "off_track")
MAX_UPDATE_CHARS = 2000
MAX_LIST = 200


async def _require_project(agg: AggregatorService, project_id: str) -> None:
    if await agg.cache.get_project_row(project_id) is None:
        raise NotFoundError(f"project not found: {project_id}")


async def list_updates(agg: AggregatorService, project_id: str, limit: int) -> list[dict[str, Any]]:
    """Status updates on a project, newest first."""
    await _require_project(agg, project_id)
    return await agg.cache.list_project_updates(project_id, limit=min(max(limit, 1), MAX_LIST))


async def post_update(
    agg: AggregatorService, project_id: str, *, body: str, health: str | None, author: str
) -> dict[str, Any]:
    """Validate and store a status update."""
    await _require_project(agg, project_id)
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
    await _require_project(agg, project_id)
    if target is None or not target.strip():
        await agg.cache.set_project_target(project_id, None)
        return None
    try:
        when = parse_when(target)
    except ValueError as exc:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}") from exc
    assert when is not None
    await agg.cache.set_project_target(project_id, when)
    return when.isoformat()
