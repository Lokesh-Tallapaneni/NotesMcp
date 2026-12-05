"""Projects: the project shape, listings, updates and the project page."""

from __future__ import annotations

from pydantic import BaseModel

from notesmcp.web.schemas._base import IsoDatetime, WireModel
from notesmcp.web.schemas.tasks import TaskRowResponse


class ProjectResponse(BaseModel):
    """Wire shape for a single Project."""

    id: str
    name: str
    parent_id: str | None
    archived: bool
    created_at: IsoDatetime
    updated_at: IsoDatetime


class ProjectTargetResponse(BaseModel):
    """A project's stored target date (ISO), or null once cleared."""

    target_at: str | None


class ProjectRestoreResponse(ProjectResponse):
    """A restored project; ``moved_to_root`` is true when its parent was archived or gone."""

    moved_to_root: bool


class ProjectsListResponse(BaseModel):
    projects: list[ProjectResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None


class ProjectUpdateResponse(WireModel):
    id: str
    project_id: str
    author: str
    body: str
    health: str | None
    created_at: str


class ProjectUpdatesResponse(WireModel):
    updates: list[ProjectUpdateResponse]


class ProjectBriefResponse(WireModel):
    id: str
    name: str
    archived: bool


class ProjectCountsResponse(WireModel):
    done: int
    total: int
    overdue: int
    waiting: int


class BurnupPointResponse(WireModel):
    """Tasks created and tasks finished by the end of one week."""

    at: str
    scope: int
    done: int


class ProjectNoteResponse(WireModel):
    id: str
    title: str
    updated_at: str


class ProjectViewResponse(WireModel):
    """One project's counts, the tasks holding it up, what is due next and its notes."""

    project: ProjectBriefResponse
    counts: ProjectCountsResponse
    target_at: str | None
    days_to_target: int | None
    health: str
    health_reported: bool
    updates: list[ProjectUpdateResponse]
    burnup: list[BurnupPointResponse]
    blocking: list[TaskRowResponse]
    next_due: list[TaskRowResponse]
    tasks: list[TaskRowResponse]
    notes: list[ProjectNoteResponse]
