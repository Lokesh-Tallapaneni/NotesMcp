"""Date helpers for the web UI."""

from __future__ import annotations

from datetime import UTC, datetime

from veloce import APIRouter

from notesmcp.core.dates import parse_when

router = APIRouter(prefix="/dates", tags=["dates"])


@router.get("/parse")
async def parse_date(text: str = "") -> dict[str, object]:
    """Read a date typed in plain words ("next thu", "2026-12-01") for the date picker preview."""
    text = text.strip()
    if not text:
        return {"ok": False, "reason": "type a date"}
    try:
        when = parse_when(text)
    except ValueError:
        return {"ok": False, "reason": f"“{text}” is not a date I can read"}
    assert when is not None
    day = when.astimezone(UTC).date()
    return {
        "ok": True,
        "date": day.isoformat(),
        "iso": when.isoformat(),
        "days_from_today": (day - datetime.now(UTC).date()).days,
    }


__all__ = ["router"]
