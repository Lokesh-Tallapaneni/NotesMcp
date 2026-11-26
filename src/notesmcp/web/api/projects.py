"""Project CRUD operations."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.models import Project
from notesmcp.operations.serialization import serialize_project
from notesmcp.services import projects as projects_service
from notesmcp.services.guards import require_aggregator
from notesmcp.services.pagination import clip_limit, clip_offset, paged_window
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.schemas import (
    OkResponse,
    ProjectResponse,
    ProjectRestoreResponse,
    ProjectsListResponse,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "/list",
    expose_as_mcp_tool=True,
    mcp_description=(
        "List all projects. Pass include_archived=true to also list archived "
        "projects. Paginated with limit/offset (defaults: 100/0). Response "
        "carries {truncated, total, next_offset}: `total` is the full project "
        "count, `next_offset` is the offset for the next page (null when "
        "truncated is false). Example: {include_archived: true, limit: 50, "
        "offset: 0}."
    ),
)
async def list_projects(
    svc: Annotated[WriteService, Depends(get_service)],
    include_archived: Annotated[bool, Body(False, embed=True)] = False,
    limit: Annotated[int, Body(100, embed=True)] = 100,
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> ProjectsListResponse:
    """List projects, optionally including archived ones."""
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    projects = await svc.list_projects(include_archived=include_archived)
    page = paged_window(projects, offset, limit)
    return ProjectsListResponse(
        projects=[serialize_project(p) for p in page.window],
        truncated=page.truncated,
        total=page.total,
        next_offset=page.next_offset,
    )


@router.get(
    "/{project_id}",
    expose_as_mcp_tool=True,
    mcp_description="Read one project's metadata (name, parent, archived flag, timestamps).",
)
async def get_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: str,
) -> ProjectResponse:
    """A single project."""
    return serialize_project(await svc.get_project(ProjectId(project_id)))


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/create")
async def create_project(
    svc: Annotated[WriteService, Depends(get_service)],
    name: Annotated[str, Body(embed=True)],
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Create a project; a repeated ``idempotency_key`` returns the project the first call made."""
    return serialize_project(
        await _create_project(svc, name, as_project_id(parent_id), idempotency_key)
    )


async def _create_project(
    svc: WriteService, name: str, parent: ProjectId | None, idempotency_key: str | None
) -> Project:
    if idempotency_key is None:
        return await svc.create_project(name, parent)
    return await require_aggregator(svc, what="idempotency_key").create_project(
        name, parent, idempotency_key=idempotency_key
    )


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/rename")
async def rename_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: Annotated[str, Body(embed=True)],
    name: Annotated[str, Body(embed=True)],
) -> ProjectResponse:
    """Rename ``project_id`` to ``name``."""
    return serialize_project(await svc.rename_project(ProjectId(project_id), name))


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/move")
async def move_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: Annotated[str, Body(embed=True)],
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Re-parent a project under ``parent_id`` (or to root if None)."""
    return serialize_project(
        await svc.move_project(ProjectId(project_id), as_project_id(parent_id))
    )


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/archive")
async def archive_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Archive ``project_id``."""
    await svc.archive_project(ProjectId(project_id))
    return OkResponse()


# HTTP-only: restore an archived project (the MCP surface keeps archive final).
@router.post("/unarchive")
async def unarchive_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: Annotated[str, Body(embed=True)],
) -> ProjectRestoreResponse:
    """Restore ``project_id`` only; under an archived parent it comes back at the top level."""
    agg = require_aggregator(svc, what="restoring a project")
    project, moved_to_root = await agg.unarchive_project(ProjectId(project_id))
    return ProjectRestoreResponse(
        **serialize_project(project).model_dump(), moved_to_root=moved_to_root
    )


@router.post(
    "/manage",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Create, rename, move, or archive a project via one tool.\n"
        "- action=create: requires name; optional parent_id to nest; optional idempotency_key "
        "(any unique string) makes a retried create return the same project, and reusing it "
        "with a different name or parent is refused with 409\n"
        "- action=rename: requires project_id and name\n"
        '- action=move: needs project_id; parent_id re-parents (omit/"" = root)\n'
        "- action=archive: requires project_id; items remain but hide from default reads\n"
        "Example: create → {action: 'create', name: 'Q3'}."
    ),
)
async def manage_project(
    svc: Annotated[WriteService, Depends(get_service)],
    action: Annotated[Literal["create", "rename", "move", "archive"], Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    clear_parent: Annotated[bool, Body(False, embed=True)] = False,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse | OkResponse:
    """Consolidated project verb (create/rename/move/archive stay HTTP-only)."""
    # Empty string on parent_id = root, as the tool description promises.
    # Sugar for the explicit clear_parent boolean; also normalises the create
    # path so `parent_id=""` doesn't fall through to a NotFoundError on
    # get_project("").
    if parent_id == "":
        parent_id = None
        clear_parent = True
    if action == "create":
        if not name:
            raise ValidationError(field="name", reason="required for action=create")
        parent = None if (parent_id is None or clear_parent) else as_project_id(parent_id)
        return serialize_project(await _create_project(svc, name, parent, idempotency_key))
    if idempotency_key is not None:
        raise ValidationError(field="idempotency_key", reason="only applies to action=create")
    if not project_id:
        raise ValidationError(field="project_id", reason=f"required for action={action}")
    pid = ProjectId(project_id)
    if action == "rename":
        if not name:
            raise ValidationError(field="name", reason="required for action=rename")
        return serialize_project(await svc.rename_project(pid, name))
    if action == "move":
        target = None if clear_parent else as_project_id(parent_id)
        return serialize_project(await svc.move_project(pid, target))
    # action == "archive" — Literal narrows the exhaustive set.
    await svc.archive_project(pid)
    return OkResponse()


@router.get("/{project_id}/view")
async def api_project_view(
    agg: Annotated[AggregatorService, Depends(get_aggregator)], project_id: str
) -> dict[str, Any]:
    """One project's counts, blockers, next due items, open tasks and notes."""
    return await projects_service.project_view(agg, project_id)


__all__ = ["router"]
