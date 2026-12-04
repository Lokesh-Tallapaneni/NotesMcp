"""Date helpers for the web UI."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.core.dates import parse_when
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import DateParseResponse

router = APIRouter(prefix="/dates", tags=["dates"])


@router.get("/parse")
async def parse_date(
    svc: Annotated[WriteService, Depends(get_service)], text: str = ""
) -> DateParseResponse:
    """Read a date typed in plain words ("next thu", "2026-12-01") for the date picker preview.

    ``date`` and ``days_from_today`` are calendar days in the server's configured time zone.
    """
    text = text.strip()
    if not text:
        return DateParseResponse(ok=False, reason="type a date")
    day = svc.local_day
    try:
        when = parse_when(text, day=day)
    except ValueError:
        return DateParseResponse(ok=False, reason=f"“{text}” is not a date I can read")
    assert when is not None
    local_date = day.date_of(when)
    return DateParseResponse(
        ok=True,
        date=local_date.isoformat(),
        iso=when.isoformat(),
        days_from_today=(local_date - day.today()).days,
    )


__all__ = ["router"]
