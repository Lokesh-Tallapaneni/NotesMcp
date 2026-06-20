"""Project CRUD operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.registry import operation
from notesmcp.serialization import serialize_project

WriteService = AggregatorService | ItemService


@operation(
    name="list_projects",
    description=("List all projects. Pass include_archived=true to also list archived projects."),
)
async def list_projects(
    svc: WriteService,
    include_archived: bool = False,
) -> dict[str, Any]:
    """List projects, optionally including archived ones."""
    return {
        "projects": [
            serialize_project(p) for p in await svc.list_projects(include_archived=include_archived)
        ],
    }


@operation(
    name="create_project",
    description="Create a project. Pass parent_id to nest under an existing project.",
)
async def create_project(
    svc: WriteService,
    name: str,
    parent_id: str | None = None,
) -> dict[str, Any]:
    """Create a project, optionally nested under ``parent_id``."""
    return serialize_project(await svc.create_project(name, parent_id))  # type: ignore[arg-type]


@operation(
    name="rename_project",
    description="Rename a project. Does not move it.",
)
async def rename_project(
    svc: WriteService,
    project_id: str,
    name: str,
) -> dict[str, Any]:
    """Rename ``project_id`` to ``name``."""
    return serialize_project(await svc.rename_project(project_id, name))  # type: ignore[arg-type]


@operation(
    name="move_project",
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
    return serialize_project(await svc.move_project(project_id, parent_id))  # type: ignore[arg-type]


@operation(
    name="archive_project",
    description="Archive a project. Its items remain but are hidden from default reads.",
)
async def archive_project(
    svc: WriteService,
    project_id: str,
) -> dict[str, Any]:
    """Archive ``project_id``."""
    await svc.archive_project(project_id)  # type: ignore[arg-type]
    return {"ok": True}
