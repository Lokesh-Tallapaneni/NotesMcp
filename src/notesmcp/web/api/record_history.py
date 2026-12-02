"""Record history for the web pages: type versions, broken records and the rejected-write log.

HTTP-only: agents learn what is wrong from the error of a write, people read it here.
"""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.services import record_history
from notesmcp.web.deps import get_aggregator, needs_scope

router = APIRouter(prefix="/record-history", tags=["records"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/versions")
async def record_versions(
    agg: _Agg, project_id: str, type_name: str
) -> dict[str, list[dict[str, Any]]]:
    """Every saved version of a record type, newest first, with its one-sentence summary."""
    return {"versions": await record_history.list_versions(agg, project_id, type_name)}


@router.get("/violations")
async def record_violations(
    agg: _Agg,
    project_id: str,
    type_name: str,
    rule: str | None = None,
    path: str | None = None,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Records that break the type's current rules, with what each one breaks."""
    return await record_history.list_violations(
        agg, project_id, type_name, rule=rule, path=path, limit=limit, offset=offset
    )


@router.get("/failures")
async def record_failures(
    agg: _Agg,
    project_id: str,
    type_name: str | None = None,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Recent rejected writes with their input, newest first; repeats are one entry."""
    return await record_history.list_failures(agg, project_id, type_name, limit=limit)


@router.post("/failures/{failure_id}/dismiss", dependencies=[needs_scope("write")])
async def dismiss_record_failure(agg: _Agg, failure_id: str) -> dict[str, bool]:
    """Remove one entry from the failure log."""
    await record_history.dismiss_failure(agg, failure_id)
    return {"ok": True}


__all__ = ["router"]
