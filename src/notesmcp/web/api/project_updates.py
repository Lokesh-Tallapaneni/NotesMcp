"""Project status updates: the Project page shows them, and agents post them over MCP."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.services import project_updates as service
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    current_author,
    request_idempotency_key,
)
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import ProjectUpdateResponse, ProjectUpdatesResponse

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get(
    "/{project_id}/updates",
    expose_as_mcp_tool=True,
    summary="List project updates",
    mcp_description=(
        "A project's status updates, newest first, each with its health (on_track, at_risk, "
        "off_track or none); pass next_cursor as cursor for older ones."
    ),
)
async def list_project_updates(
    agg: Agg, project_id: str, limit: int = 50, cursor: str | None = None
) -> ProjectUpdatesResponse:
    """Status updates on a project, newest first."""
    page = await service.list_updates(agg, project_id, limit, cursor)
    return ProjectUpdatesResponse.model_validate(
        {"items": page.window, "next_cursor": page.next_cursor, "limit": page.limit}
    )


@router.post(
    "/{project_id}/updates",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Post project update",
    mcp_description=(
        "Post a status update on a project (markdown body), optionally with health: "
        "on_track, at_risk or off_track. idempotency_key: a retry posts once."
    ),
)
async def post_project_update(
    request: Request,
    agg: Agg,
    project_id: str,
    body: Annotated[str, Body(embed=True)],
    health: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectUpdateResponse:
    """Post a status update, optionally marking the project on track / at risk / off track."""
    author = current_author()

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
