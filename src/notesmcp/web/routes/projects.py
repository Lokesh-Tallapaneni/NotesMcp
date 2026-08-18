"""Project CRUD operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_project
from notesmcp.web.schemas import OkResponse, ProjectResponse, ProjectsListResponse

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["projects"])


@router.post(
    "/api/list-projects",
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
    request: Request,
    include_archived: Annotated[bool, Body(False, embed=True)] = False,
    limit: Annotated[int, Body(100, embed=True)] = 100,
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> ProjectsListResponse:
    """List projects, optionally including archived ones."""
    svc: WriteService = request.app.state.service
    limit = max(1, min(limit, 500))
    projects = await svc.list_projects(include_archived=include_archived)
    window = projects[offset : offset + limit]
    truncated = len(projects) > offset + limit
    return ProjectsListResponse(
        projects=[serialize_project(p) for p in window],
        truncated=truncated,
        total=len(projects),
        next_offset=(offset + len(window)) if truncated else None,
    )


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/api/create-project")
async def create_project(
    request: Request,
    name: Annotated[str, Body(embed=True)],
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Create a project, optionally nested under ``parent_id``."""
    svc: WriteService = request.app.state.service
    return serialize_project(await svc.create_project(name, as_project_id(parent_id)))


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/api/rename-project")
async def rename_project(
    request: Request,
    project_id: Annotated[str, Body(embed=True)],
    name: Annotated[str, Body(embed=True)],
) -> ProjectResponse:
    """Rename ``project_id`` to ``name``."""
    svc: WriteService = request.app.state.service
    return serialize_project(await svc.rename_project(ProjectId(project_id), name))


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/api/move-project")
async def move_project(
    request: Request,
    project_id: Annotated[str, Body(embed=True)],
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Re-parent a project under ``parent_id`` (or to root if None)."""
    svc: WriteService = request.app.state.service
    return serialize_project(
        await svc.move_project(ProjectId(project_id), as_project_id(parent_id))
    )


# HTTP-only (folded into manage_project on the MCP surface).
@router.post("/api/archive-project")
async def archive_project(
    request: Request,
    project_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Archive ``project_id``."""
    svc: WriteService = request.app.state.service
    await svc.archive_project(ProjectId(project_id))
    return OkResponse()


@router.post(
    "/api/manage-project",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Create, rename, move, or archive a project via one tool.\n"
        "- action=create: requires name; optional parent_id to nest\n"
        "- action=rename: requires project_id and name\n"
        '- action=move: needs project_id; parent_id re-parents (omit/"" = root)\n'
        "- action=archive: requires project_id; items remain but hide from default reads\n"
        "Example: create → {action: 'create', name: 'Q3'}."
    ),
)
async def manage_project(
    request: Request,
    action: Annotated[str, Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    clear_parent: Annotated[bool, Body(False, embed=True)] = False,
) -> ProjectResponse | OkResponse:
    """Consolidated project verb (create/rename/move/archive stay HTTP-only)."""
    svc: WriteService = request.app.state.service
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
        return serialize_project(await svc.create_project(name, parent))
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
    if action == "archive":
        await svc.archive_project(pid)
        return OkResponse()
    raise ValidationError(field="action", reason="must be one of create|rename|move|archive")


__all__ = ["router"]
