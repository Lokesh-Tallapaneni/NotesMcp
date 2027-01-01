"""Tasks read model for the Tasks page."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import tasks as tasks_service
from notesmcp.services.item_queries import check_batch
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import (
    TasksByProjectResponse,
    TaskStatusesResponse,
    TasksViewResponse,
)

ui_router = APIRouter(prefix="/tasks", tags=["tasks"])
routers = ()
ui_routers = (ui_router,)


@ui_router.get("/by-project")
async def api_tasks_by_project(agg: Agg) -> TasksByProjectResponse:
    """Open, overdue, waiting and dated task counts and the next due task, per project."""
    return TasksByProjectResponse.model_validate(await tasks_service.tasks_by_project(agg))


@ui_router.get("/statuses")
async def get_task_statuses(agg: Agg, ids: list[str]) -> TaskStatusesResponse:
    """The status of each task among up to 100 ids; notes and unknown ids are left out."""
    found = await tasks_service.statuses_for(agg, check_batch(ids))
    return TaskStatusesResponse.model_validate({"statuses": found})


@ui_router.get("/view")
async def api_tasks_view(
    agg: Agg,
    include_done: bool = False,
    limit: int = tasks_service.TASKS_PAGE_MAX,
    cursor: str | None = None,
    assignee: str | None = None,
    q: str | None = None,
    tab: tasks_service.TasksTab = "all",
    source: str | None = None,
    project_id: str | None = None,
    tag: str | None = None,
    due_week: str | None = None,
    include_snoozed: bool = True,
) -> TasksViewResponse:
    """A page of tasks with status, project, dependency counts and tags (total, next_cursor).

    ``assignee=me`` keeps tasks assigned to me; any other text matches part of the assignee.
    ``q`` searches the title, tag names, project name and assignee. ``tab`` keeps one Tasks tab
    (``overdue``, ``today``, ``waiting``, ``nodue``) or ``upcoming`` (due today or later).
    ``source`` keeps one source's tasks. ``project_id``, ``tag`` and ``due_week`` (``2026-W51``
    or ``none``) narrow it to one Insights cell, ``tab=open`` to tasks neither overdue nor waiting,
    and ``include_snoozed=false`` leaves snoozed tasks out, as Insights counts them.
    """
    page = await tasks_service.tasks_view(
        agg,
        include_done=include_done,
        limit=limit,
        cursor=cursor,
        assignee=assignee,
        q=q,
        tab=tab,
        source=source,
        project_id=project_id,
        tag=tag,
        due_week=due_week,
        include_snoozed=include_snoozed,
    )
    return TasksViewResponse.model_validate(page)


__all__ = ["routers", "ui_router", "ui_routers"]
