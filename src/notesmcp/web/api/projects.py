"""Project CRUD operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.models import Project
from notesmcp.core.paths import API_PREFIX
from notesmcp.security.scope import require_scope
from notesmcp.services import project_updates
from notesmcp.services import projects as projects_service
from notesmcp.services.item_updates import parse_expected
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import (
    answer_created,
    expected_version,
    request_idempotency_key,
    send_etag,
    version_checked,
)
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.schemas import (
    OkResponse,
    ProjectResponse,
    ProjectRestoreResponse,
    ProjectsListResponse,
    ProjectTargetResponse,
    ProjectViewResponse,
)
from notesmcp.web.serialization import serialize_project

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "List projects (include_archived=true adds archived ones). Page with limit; pass "
        "next_cursor back as cursor until it is null."
    ),
)
async def list_projects(
    svc: Annotated[WriteService, Depends(get_service)],
    include_archived: bool = False,
    limit: int = 100,
    cursor: str | None = None,
) -> ProjectsListResponse:
    """List projects, optionally including archived ones."""
    projects = await svc.list_projects(include_archived=include_archived)
    query = query_fingerprint("projects", include_archived)
    page = paged_window(projects, cursor, clip_limit(limit), query)
    return ProjectsListResponse(
        items=[serialize_project(p) for p in page.window],
        next_cursor=page.next_cursor,
        limit=page.limit,
        total=page.total,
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
    return _tagged(serialize_project(await svc.get_project(ProjectId(project_id))))


def _tagged(row: ProjectResponse) -> ProjectResponse:
    send_etag(row.model_dump(mode="json")["updated_at"])
    return row


async def _create_project(
    svc: WriteService, name: str, parent: ProjectId | None, idempotency_key: str | None
) -> Project:
    return await svc.create_project(name, parent, idempotency_key=idempotency_key)


# HTTP-only: restore an archived project (the MCP surface keeps archive final).
@router.post("/unarchive")
async def unarchive_project(
    svc: Annotated[WriteService, Depends(get_service)],
    project_id: Annotated[str, Body(embed=True)],
) -> ProjectRestoreResponse:
    """Restore ``project_id`` only; under an archived parent it comes back at the top level."""
    project, moved_to_root = await svc.unarchive_project(ProjectId(project_id))
    return ProjectRestoreResponse(
        **serialize_project(project).model_dump(), moved_to_root=moved_to_root
    )


@router.post(
    "/manage",
    expose_as_mcp_tool=True,
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Manage a project.\n"
        "- create: name, optional parent_id; idempotency_key makes a retry return the same "
        "project (same key, other name or parent: 409)\n"
        "- rename: project_id, name\n"
        '- move: project_id; parent_id re-parents (omitted or "" = root)\n'
        "- archive: project_id; its items stay but are hidden from default reads\n"
        "- target: project_id; target is a date or words ('end of next month'), \"\" clears\n"
        "rename, move and archive take expected_updated_at (the updated_at you read): a 409 "
        "instead of overwriting a change made since."
    ),
)
async def manage_project(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    action: Annotated[Literal["create", "rename", "move", "archive", "target"], Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    clear_parent: Annotated[bool, Body(False, embed=True)] = False,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    target: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse | OkResponse | ProjectTargetResponse:
    """Consolidated project verb (create/rename/move/archive/target)."""
    # Empty string on parent_id = root, as the tool description promises.
    # Sugar for the explicit clear_parent boolean; also normalises the create
    # path so `parent_id=""` doesn't fall through to a NotFoundError on
    # get_project("").
    if parent_id == "":
        parent_id = None
        clear_parent = True
    if action == "target":
        require_scope("write")  # the target is written to the cache directly, not by a guarded call
    if target is not None and action != "target":
        raise ValidationError(field="target", reason="only applies to action=target")
    if action == "create":
        if not name:
            raise ValidationError(field="name", reason="required for action=create")
        parent = None if (parent_id is None or clear_parent) else as_project_id(parent_id)
        key = request_idempotency_key(request, idempotency_key)
        created = serialize_project(await _create_project(svc, name, parent, key))
        answer_created(f"{API_PREFIX}/projects/{created.id}")
        return _tagged(created)
    if idempotency_key is not None:
        raise ValidationError(field="idempotency_key", reason="only applies to action=create")
    if not project_id:
        raise ValidationError(field="project_id", reason=f"required for action={action}")
    pid = ProjectId(project_id)
    if action == "target":
        if expected_updated_at is not None:
            raise ValidationError(
                field="expected_updated_at", reason="applies to rename, move and archive"
            )
        return ProjectTargetResponse(
            target_at=await project_updates.set_target(svc, project_id, target)
        )
    expected_text, from_header = expected_version(request, expected_updated_at)
    expected = parse_expected(expected_text)
    async with version_checked(from_header):
        if action == "rename":
            if not name:
                raise ValidationError(field="name", reason="required for action=rename")
            renamed = await svc.rename_project(pid, name, expected_updated_at=expected)
            return _tagged(serialize_project(renamed))
        if action == "move":
            target = None if clear_parent else as_project_id(parent_id)
            moved = await svc.move_project(pid, target, expected_updated_at=expected)
            return _tagged(serialize_project(moved))
        # action == "archive" — Literal narrows the exhaustive set.
        await svc.archive_project(pid, expected_updated_at=expected)
    return OkResponse()


@router.get("/{project_id}/view")
async def api_project_view(
    agg: Annotated[AggregatorService, Depends(get_aggregator)], project_id: str
) -> ProjectViewResponse:
    """One project's counts, blockers, next due items, open tasks and notes."""
    return ProjectViewResponse(**await projects_service.project_view(agg, project_id))


__all__ = ["router"]
