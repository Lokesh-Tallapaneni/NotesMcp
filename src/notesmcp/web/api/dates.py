"""Date helpers for the web UI and the phone: a page read model under the UI prefix."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.web.deps import Agg
from notesmcp.web.schemas import DateParseResponse

router = APIRouter(prefix="/dates", tags=["dates"])
routers = ()
ui_routers = (router,)


@router.get("/parse")
async def parse_date(svc: Agg, text: str = "") -> DateParseResponse:
    """Read a date typed in plain words ("next thu", "2026-12-01") for the date picker preview.

    ``date`` and ``days_from_today`` are calendar days in the server's configured time zone.
    """
    text = text.strip()
    if not text:
        raise ValidationError(field="text", reason="type a date")
    day = svc.local_day
    try:
        when = parse_when(text, day=day)
    except ValueError as unreadable:
        reason = f"“{text}” is not a date I can read"
        raise ValidationError(field="text", reason=reason) from unreadable
    if when is None:
        raise ValidationError(field="text", reason="type a date")
    local_date = day.date_of(when)
    return DateParseResponse(
        date=local_date.isoformat(),
        iso=when.isoformat(),
        days_from_today=(local_date - day.today()).days,
    )


__all__ = ["router", "routers", "ui_routers"]
