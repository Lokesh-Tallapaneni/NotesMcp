"""Project CRUD operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.paths import API_PREFIX
from notesmcp.services import people as people_service
from notesmcp.services import projects as projects_service
from notesmcp.services.item_updates import parse_expected
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import (
    answer_created,
    expected_version,
    request_idempotency_key,
    send_etag,
    sent_fields,
    version_checked,
)
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import (
    PersonResponse,
    ProjectPeopleResponse,
    ProjectResponse,
    ProjectRestoreResponse,
    ProjectsListResponse,
    ProjectStarResponse,
    ProjectViewResponse,
)
from notesmcp.web.serialization import serialize_project

router = APIRouter(prefix="/projects", tags=["projects"])
ui_router = APIRouter(prefix="/projects", tags=["projects"])
routers = (router,)
ui_routers = (ui_router,)


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List projects",
    mcp_description=(
        "List projects (include_archived=true adds archived ones). Page with limit; pass "
        "next_cursor back as cursor until it is null."
    ),
)
async def list_projects(
    svc: Agg,
    include_archived: bool = False,
    limit: int = 100,
    cursor: str | None = None,
) -> ProjectsListResponse:
    """List projects, optionally including archived ones."""
    projects = await projects_service.list_projects(svc, include_archived=include_archived)
    query = query_fingerprint("projects", include_archived)
    page = paged_window(projects, cursor, clip_limit(limit), query)
    return ProjectsListResponse(
        items=[serialize_project(p.project, p.target_at) for p in page.window],
        next_cursor=page.next_cursor,
        limit=page.limit,
        total=page.total,
    )


@router.get(
    "/{project_id}",
    expose_as_mcp_tool=True,
    summary="Get project",
    mcp_description="Read one project: name, parent, archived flag, target date, timestamps.",
)
async def get_project(
    svc: Agg,
    project_id: str,
) -> ProjectResponse:
    """A single project."""
    found = await projects_service.get_project(svc, project_id)
    return _tagged(serialize_project(found.project, found.target_at))


def _tagged(row: ProjectResponse) -> ProjectResponse:
    send_etag(row.model_dump(mode="json")["updated_at"])
    return row


@router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Create project",
    mcp_description=(
        "Create a project: name, optional parent_id. idempotency_key makes a retry return the "
        "same project (same key with another name or parent: 409)."
    ),
)
async def create_project(
    request: Request,
    svc: Agg,
    name: Annotated[str, Body(embed=True)],
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Create a local project; 201 with its Location."""
    key = request_idempotency_key(request, idempotency_key)
    project = await svc.create_project(name, as_project_id(parent_id), idempotency_key=key)
    created = serialize_project(project, None)
    answer_created(f"{API_PREFIX}/projects/{created.id}")
    return _tagged(created)


@router.patch(
    "/{project_id}",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Update project",
    mcp_description=(
        "Edit a project; send only the fields to change, null clears one.\n"
        "- name: rename\n"
        "- parent_id: move under another project; null moves it to the top level\n"
        "- target: a date or words ('end of next month'); null clears it\n"
        "- expected_updated_at: the updated_at you read; 409 if it changed since (over HTTP, "
        "If-Match with the ETag does the same and answers 412)"
    ),
)
async def update_project(
    request: Request,
    svc: Agg,
    project_id: str,
    name: Annotated[str | None, Body(None, embed=True)] = None,
    parent_id: Annotated[str | None, Body(None, embed=True)] = None,
    target: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Rename, move or set the target of a project, as a merge patch."""
    sent = await sent_fields(request)
    expected_text, from_header = expected_version(request, expected_updated_at)
    async with version_checked(from_header):
        edited = await projects_service.update_project(
            svc,
            project_id,
            sent,
            name=name,
            parent_id=parent_id,
            target=target,
            expected_updated_at=parse_expected(expected_text),
        )
    return _tagged(serialize_project(edited.project, edited.target_at))


@router.post(
    "/{project_id}/archive",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Archive project",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Archive a project: its items stay but are hidden from default reads. "
        "expected_updated_at: the updated_at you read; 409 if it changed since."
    ),
)
async def archive_project(
    request: Request,
    svc: Agg,
    project_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ProjectResponse:
    """Archive one project and answer it."""
    expected_text, from_header = expected_version(request, expected_updated_at)
    async with version_checked(from_header):
        archived = await svc.archive_project(
            ProjectId(project_id), expected_updated_at=parse_expected(expected_text)
        )
    found = await projects_service.get_project(svc, str(archived.id))
    return _tagged(serialize_project(found.project, found.target_at))


# HTTP-only: a star is the person's own mark for the sidebar and the phone Menu, not project data.
@router.put("/{project_id}/star", dependencies=[needs_scope("write")])
async def star_project(
    svc: Agg,
    project_id: str,
    starred: Annotated[Flag, Body(None, embed=True)] = None,
) -> ProjectStarResponse:
    """Star or unstar a project; starred projects are the sidebar list, in the order starred."""
    on = read_flag(starred, "starred")
    return ProjectStarResponse.model_validate(
        await projects_service.star_project(svc, project_id, on)
    )


# HTTP-only: restore an archived project (the MCP surface keeps archive final).
@router.post("/{project_id}/restore", dependencies=[needs_scope("write")])
async def restore_project(
    svc: Agg,
    project_id: str,
) -> ProjectRestoreResponse:
    """Restore ``project_id`` only; under an archived parent it comes back at the top level."""
    project, moved_to_root = await svc.unarchive_project(ProjectId(project_id))
    found = await projects_service.get_project(svc, str(project.id))
    return ProjectRestoreResponse(
        **serialize_project(found.project, found.target_at).model_dump(),
        moved_to_root=moved_to_root,
    )


@router.get(
    "/{project_id}/people",
    expose_as_mcp_tool=True,
    summary="List project people",
    mcp_description=(
        "People who can be assigned or @mentioned in this project. Pass a person's id as an "
        "item's assignee, or mention them in a body or comment as @[Name](person:id)."
    ),
)
async def list_project_people(svc: Agg, project_id: str) -> ProjectPeopleResponse:
    """The project's people; ``can_assign`` false with a ``note`` when its items cannot be."""
    return ProjectPeopleResponse.model_validate(
        await people_service.list_project_people(svc, project_id)
    )


# HTTP-only: a local project's People list is kept from its page.
@router.post("/{project_id}/people", dependencies=[needs_scope("write")], status_code=201)
async def add_project_person(
    svc: Agg,
    project_id: str,
    name: Annotated[str, Body(embed=True)],
) -> PersonResponse:
    """Add a name to a local project's people; 409 when it is there in any case."""
    return PersonResponse.model_validate(
        await people_service.add_local_person(svc, project_id, name)
    )


@router.delete(
    "/{project_id}/people/{person_id}", dependencies=[needs_scope("write")], status_code=204
)
async def remove_project_person(svc: Agg, project_id: str, person_id: str) -> None:
    """Remove a name from a local project's people; items assigned to it keep the name."""
    await people_service.remove_local_person(svc, project_id, person_id)


@ui_router.get("/{project_id}/view")
async def api_project_view(agg: Agg, project_id: str) -> ProjectViewResponse:
    """One project's counts, blockers, next due items, open tasks and notes."""
    return ProjectViewResponse.model_validate(await projects_service.project_view(agg, project_id))


__all__ = ["router", "routers", "ui_router", "ui_routers"]
