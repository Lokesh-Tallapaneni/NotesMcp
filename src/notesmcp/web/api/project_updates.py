"""Project target dates and status updates (HTTP-only; the Project page uses them)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import current_actor
from notesmcp.services import project_updates as service
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/projects", tags=["projects"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/{project_id}/updates")
async def list_updates(
    agg: _Agg, project_id: str, limit: int = 50
) -> dict[str, list[dict[str, Any]]]:
    """Status updates on a project, newest first."""
    return {"updates": await service.list_updates(agg, project_id, limit)}


@router.post("/{project_id}/updates", dependencies=[needs_scope("write")])
async def post_update(
    agg: _Agg,
    project_id: str,
    body: Annotated[str, Body(embed=True)],
    health: Annotated[str | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Post a status update, optionally marking the project on track / at risk / off track."""
    actor = current_actor()
    author = actor.label if actor is not None else "web"
    return await service.post_update(agg, project_id, body=body, health=health, author=author)


@router.post("/{project_id}/target", dependencies=[needs_scope("write")])
async def set_target(
    agg: _Agg, project_id: str, target: Annotated[str | None, Body(None, embed=True)] = None
) -> dict[str, str | None]:
    """Set the project's target date (a date or plain words); null clears it."""
    return {"target_at": await service.set_target(agg, project_id, target)}


__all__ = ["router"]
