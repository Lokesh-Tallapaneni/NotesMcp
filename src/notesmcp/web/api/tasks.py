"""Tasks read model for the Tasks page."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import tasks as tasks_service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/tasks", tags=["tasks"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/statuses")
async def api_task_statuses(agg: _Agg, ids: str = "") -> dict[str, dict[str, Any]]:
    """Status per task id (``ids`` is a comma-separated list), for rows that show a status icon."""
    wanted = [i for i in (part.strip() for part in ids.split(",")) if i]
    return await tasks_service.task_statuses(agg, wanted)


@router.get("/by-project")
async def api_tasks_by_project(agg: _Agg) -> dict[str, Any]:
    """Open, overdue, waiting and dated task counts and the next due task, per project."""
    return await tasks_service.tasks_by_project(agg)


@router.get("/view")
async def api_tasks_view(
    agg: _Agg,
    include_done: bool = False,
    offset: int = 0,
    limit: int = tasks_service.TASKS_PAGE_MAX,
    assignee: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """A page of tasks with status, project, dependency counts and tags (total, next_offset).

    ``assignee=me`` keeps tasks assigned to me; any other text matches part of the assignee.
    ``q`` searches the title, tag names, project name and assignee.
    """
    return await tasks_service.tasks_view(
        agg, include_done=include_done, offset=offset, limit=limit, assignee=assignee, q=q
    )


__all__ = ["router"]
