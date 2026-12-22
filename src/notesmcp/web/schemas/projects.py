"""Projects: the project shape, listings, updates and the project page."""

from __future__ import annotations

from notesmcp.web.schemas._base import IsoDatetime, WireModel
from notesmcp.web.schemas.common import PageFields
from notesmcp.web.schemas.tasks import TaskRowResponse


class ProjectResponse(WireModel):
    """Wire shape for a single Project."""

    id: str
    name: str
    parent_id: str | None
    archived: bool
    target_at: str | None
    created_at: IsoDatetime
    updated_at: IsoDatetime


class ProjectStarResponse(WireModel):
    """A project's star after you set it."""

    id: str
    starred: bool


class ProjectEditResponse(ProjectResponse):
    """An edited project; ``moved_to_root``: a restore found its parent archived or gone."""

    moved_to_root: bool


class ProjectsListResponse(PageFields):
    items: list[ProjectResponse]


class ProjectUpdateResponse(WireModel):
    id: str
    project_id: str
    author: str
    body: str
    health: str | None
    created_at: str


class ProjectUpdatesResponse(PageFields):
    items: list[ProjectUpdateResponse]


class ProjectLinkResponse(WireModel):
    id: str
    name: str


class ProjectBriefResponse(WireModel):
    id: str
    name: str
    archived: bool
    path: list[ProjectLinkResponse]
    children: list[ProjectLinkResponse]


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
