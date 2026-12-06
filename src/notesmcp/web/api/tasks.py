"""Tasks read model for the Tasks page."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import tasks as tasks_service
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    TasksByProjectResponse,
    TaskStatusesResponse,
    TaskStatusResponse,
    TasksViewResponse,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])
ui_router = APIRouter(prefix="/tasks", tags=["tasks"])
routers = (router,)
ui_routers = (ui_router,)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/statuses")
async def api_task_statuses(agg: _Agg, ids: str = "") -> TaskStatusesResponse:
    """Status per task id (``ids`` is a comma-separated list), for rows that show a status icon."""
    wanted = [i for i in (part.strip() for part in ids.split(",")) if i]
    found = await tasks_service.task_statuses(agg, wanted)
    return TaskStatusesResponse({i: TaskStatusResponse(**s) for i, s in found.items()})


@router.get("/by-project")
async def api_tasks_by_project(agg: _Agg) -> TasksByProjectResponse:
    """Open, overdue, waiting and dated task counts and the next due task, per project."""
    return TasksByProjectResponse(**await tasks_service.tasks_by_project(agg))


@ui_router.get("/view")
async def api_tasks_view(
    agg: _Agg,
    include_done: bool = False,
    limit: int = tasks_service.TASKS_PAGE_MAX,
    cursor: str | None = None,
    assignee: str | None = None,
    q: str | None = None,
) -> TasksViewResponse:
    """A page of tasks with status, project, dependency counts and tags (total, next_cursor).

    ``assignee=me`` keeps tasks assigned to me; any other text matches part of the assignee.
    ``q`` searches the title, tag names, project name and assignee.
    """
    page = await tasks_service.tasks_view(
        agg, include_done=include_done, limit=limit, cursor=cursor, assignee=assignee, q=q
    )
    return TasksViewResponse(**page)


__all__ = ["router", "routers", "ui_router", "ui_routers"]
