"""Record history for the web pages: type versions, broken records and the rejected-write log.

HTTP-only: agents learn what is wrong from the error of a write, people read it here.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.services import record_history
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import (
    OkResponse,
    RecordFailuresResponse,
    RecordVersionsResponse,
    RecordViolationsResponse,
)

router = APIRouter(prefix="/record-history", tags=["records"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/versions")
async def record_versions(agg: _Agg, project_id: str, type_name: str) -> RecordVersionsResponse:
    """Every saved version of a record type, newest first, with its one-sentence summary."""
    found = await record_history.list_versions(agg, project_id, type_name)
    return RecordVersionsResponse.model_validate({"versions": found})


@router.get("/violations")
async def record_violations(
    agg: _Agg,
    project_id: str,
    type_name: str,
    rule: str | None = None,
    path: str | None = None,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    offset: int = 0,
) -> RecordViolationsResponse:
    """Records that break the type's current rules, with what each one breaks."""
    found = await record_history.list_violations(
        agg, project_id, type_name, rule=rule, path=path, limit=limit, offset=offset
    )
    return RecordViolationsResponse(**found)


@router.get("/failures")
async def record_failures(
    agg: _Agg,
    project_id: str,
    type_name: str | None = None,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    offset: int = 0,
) -> RecordFailuresResponse:
    """Recent rejected writes with their input, newest first; repeats are one entry."""
    found = await record_history.list_failures(
        agg, project_id, type_name, limit=limit, offset=offset
    )
    return RecordFailuresResponse(**found)


@router.delete("/failures/{failure_id}", dependencies=[needs_scope("write")])
async def dismiss_record_failure(agg: _Agg, failure_id: str) -> OkResponse:
    """Remove one entry from the failure log."""
    await record_history.dismiss_failure(agg, failure_id)
    return OkResponse()


__all__ = ["router"]
