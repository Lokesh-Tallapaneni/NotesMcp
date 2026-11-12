"""Tasks read model for the Tasks page."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.services import tasks as tasks_service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/tasks", tags=["tasks"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/view")
async def api_tasks_view(agg: _Agg, include_done: bool = False) -> dict[str, Any]:
    """Every open task with status, project, dependency counts and tags."""
    return await tasks_service.tasks_view(agg, include_done=include_done)


__all__ = ["router"]
