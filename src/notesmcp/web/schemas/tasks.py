"""The Tasks page: task rows, tab counts, per-project figures and statuses."""

from __future__ import annotations

from pydantic import RootModel

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class TaskRowResponse(WireModel):
    """One task as the Tasks, Today and project pages list it."""

    id: str
    title: str
    status: str
    days_overdue: int
    due_at: str | None
    done: bool
    assigned_to_me: bool
    project_id: str | None
    project_name: str | None
    source: str
    ref: str | None
    # The task in its own app; None for local tasks.
    external_url: str | None
    waiting_on: int
    holds_up: int
    tag_names: list[str]
    priority: str | None
    assignee: str | None
    updated_at: str


class TabCountsResponse(WireModel):
    """Open tasks per Tasks tab, counted over every row (not only the page)."""

    all: int
    overdue: int
    today: int
    waiting: int
    nodue: int


class TasksViewResponse(PageFields):
    items: list[TaskRowResponse]
    # Rows on this page per status word, plus all, no_due and due_today.
    counts: dict[str, int]
    tab_counts: TabCountsResponse
    done_total: int
    now: str


class NextDueResponse(WireModel):
    id: str
    title: str
    due_at: str
    # Whole days past its due day in the server zone; 0 while it is not late.
    days_overdue: int


class ProjectTaskFiguresResponse(WireModel):
    """Open-task figures for one project."""

    open: int
    overdue: int
    waiting: int
    dated: int
    next_due: NextDueResponse | None
    source: str


class TasksByProjectResponse(WireModel):
    open_tasks: int
    projects: dict[str, ProjectTaskFiguresResponse]
    # Health by the project page's rule; a project left out is on track.
    health: dict[str, str]


class TaskStatusResponse(WireModel):
    """A task's status word, whole days overdue and open blockers."""

    status: str
    days_overdue: int
    waiting_on: int


class TaskStatusesResponse(RootModel[dict[str, TaskStatusResponse]]):
    """Task id to its status entry; notes and unknown ids are left out."""


class PlanResponse(WireModel):
    """The day a task is planned for, and whether it is an evening plan."""

    day: str
    evening: bool
