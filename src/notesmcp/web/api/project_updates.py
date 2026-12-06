"""Project target dates and status updates (HTTP-only; the Project page uses them)."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import current_actor
from notesmcp.services import project_updates as service
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    request_idempotency_key,
)
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import ProjectUpdateResponse, ProjectUpdatesResponse

router = APIRouter(prefix="/projects", tags=["projects"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/{project_id}/updates")
async def list_updates(
    agg: _Agg, project_id: str, limit: int = 50, cursor: str | None = None
) -> ProjectUpdatesResponse:
    """Status updates on a project, newest first."""
    page = await service.list_updates(agg, project_id, limit, cursor)
    return ProjectUpdatesResponse.model_validate(
        {"items": page.window, "next_cursor": page.next_cursor, "limit": page.limit}
    )


@router.post("/{project_id}/updates", dependencies=[needs_scope("write")])
async def post_update(
    request: Request,
    agg: _Agg,
    project_id: str,
    body: Annotated[str, Body(embed=True)],
    health: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectUpdateResponse:
    """Post a status update, optionally marking the project on track / at risk / off track."""
    actor = current_actor()
    author = actor.label if actor is not None else "web"

    async def post() -> ProjectUpdateResponse:
        posted = await service.post_update(agg, project_id, body=body, health=health, author=author)
        return ProjectUpdateResponse(**posted)

    made = await create_once(
        agg,
        ProjectUpdateResponse,
        kind="project_update",
        key=request_idempotency_key(request, idempotency_key),
        fields={"project_id": project_id, "body": body, "health": health},
        create=post,
        id_of=lambda u: u.id,
    )
    answer_created()
    return made


__all__ = ["router"]
