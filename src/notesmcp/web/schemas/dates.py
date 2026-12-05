"""Reading a typed date."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel, omit_none


class DateParseResponse(WireModel):
    """A typed date read in the server's time zone; ``reason`` explains a failure."""

    ok: bool
    reason: str | None = omit_none()
    date: str | None = omit_none()
    iso: str | None = omit_none()
    days_from_today: int | None = omit_none()
