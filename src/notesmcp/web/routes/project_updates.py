"""Project target dates and status updates (HTTP-only; the Project page uses them)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security.scope import current_actor, require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(tags=["projects"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]
HEALTHS = ("on_track", "at_risk", "off_track")
MAX_UPDATE_CHARS = 2000


async def _require_project(agg: AggregatorService, project_id: str) -> None:
    if await agg.cache.get_project_row(project_id) is None:
        raise NotFoundError(f"project not found: {project_id}")


@router.get("/api/projects/{project_id}/updates")
async def list_updates(
    agg: _Agg, project_id: str, limit: int = 50
) -> dict[str, list[dict[str, Any]]]:
    """Status updates on a project, newest first."""
    await _require_project(agg, project_id)
    return {
        "updates": await agg.cache.list_project_updates(project_id, limit=min(max(limit, 1), 200))
    }


@router.post("/api/projects/{project_id}/updates")
async def post_update(
    agg: _Agg,
    project_id: str,
    body: Annotated[str, Body(embed=True)],
    health: Annotated[str | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Post a status update, optionally marking the project on track / at risk / off track."""
    require_scope("write")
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
    actor = current_actor()
    return await agg.cache.add_project_update(
        project_id, author=actor.label if actor is not None else "web", body=text, health=health
    )


@router.post("/api/projects/{project_id}/target")
async def set_target(
    agg: _Agg, project_id: str, target: Annotated[str | None, Body(None, embed=True)] = None
) -> dict[str, str | None]:
    """Set the project's target date (a date or plain words); null clears it."""
    require_scope("write")
    await _require_project(agg, project_id)
    if target is None or not target.strip():
        await agg.cache.set_project_target(project_id, None)
        return {"target_at": None}
    try:
        when = parse_when(target)
    except ValueError as exc:
        raise ValidationError(field="target", reason=f"not a date I can read: {target!r}") from exc
    assert when is not None
    await agg.cache.set_project_target(project_id, when)
    return {"target_at": when.isoformat()}


__all__ = ["HEALTHS", "router"]
