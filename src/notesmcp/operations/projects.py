"""Project CRUD operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_project
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@operation(
    name="list_projects",
    description=(
        "List all projects. Pass include_archived=true to also list archived "
        "projects. Paginated with limit/offset (defaults: 100/0); the response "
        "includes a `truncated` flag so callers can loop until it flips false. "
        "Example: {include_archived: true, limit: 50, offset: 0}."
    ),
)
async def list_projects(
    svc: WriteService,
    include_archived: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List projects, optionally including archived ones."""
    limit = max(1, min(limit, 500))
    projects = await svc.list_projects(include_archived=include_archived)
    window = projects[offset : offset + limit]
    return {
        "projects": [serialize_project(p) for p in window],
        "truncated": len(projects) > offset + limit,
    }


@operation(
    name="create_project",
    expose_as_mcp_tool=False,  # folded into manage_project; HTTP route retained
    description="Create a project. Pass parent_id to nest under an existing project.",
)
async def create_project(
    svc: WriteService,
    name: str,
    parent_id: str | None = None,
) -> dict[str, Any]:
    """Create a project, optionally nested under ``parent_id``."""
    return serialize_project(await svc.create_project(name, as_project_id(parent_id)))


@operation(
    name="rename_project",
    expose_as_mcp_tool=False,  # folded into manage_project; HTTP route retained
    description="Rename a project. Does not move it.",
)
async def rename_project(
    svc: WriteService,
    project_id: str,
    name: str,
) -> dict[str, Any]:
    """Rename ``project_id`` to ``name``."""
    return serialize_project(await svc.rename_project(ProjectId(project_id), name))


@operation(
    name="move_project",
    expose_as_mcp_tool=False,  # folded into manage_project; HTTP route retained
    description=(
        "Re-parent a project. Pass parent_id=null to make it a root project. Rejects cycles."
    ),
)
async def move_project(
    svc: WriteService,
    project_id: str,
    parent_id: str | None = None,
) -> dict[str, Any]:
    """Re-parent a project under ``parent_id`` (or to root if None)."""
    return serialize_project(
        await svc.move_project(ProjectId(project_id), as_project_id(parent_id))
    )


@operation(
    name="archive_project",
    expose_as_mcp_tool=False,  # folded into manage_project; HTTP route retained
    description="Archive a project. Its items remain but are hidden from default reads.",
)
async def archive_project(
    svc: WriteService,
    project_id: str,
) -> dict[str, Any]:
    """Archive ``project_id``."""
    await svc.archive_project(ProjectId(project_id))
    return {"ok": True}


@operation(
    name="manage_project",
    description=(
        "Create, rename, move, or archive a project via one tool.\n"
        "- action=create: requires name; optional parent_id to nest\n"
        "- action=rename: requires project_id and name\n"
        '- action=move: needs project_id; parent_id re-parents (omit/"" = root)\n'
        "- action=archive: requires project_id; items remain but hide from default reads\n"
        "Example: create → {action: 'create', name: 'Q3'}."
    ),
    requires_aggregator=False,
)
async def manage_project(
    svc: WriteService,
    action: str,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    clear_parent: Annotated[bool, Body(False, embed=True)] = False,
) -> dict[str, Any]:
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
        return {"ok": True}
    raise ValidationError(field="action", reason="must be one of create|rename|move|archive")
