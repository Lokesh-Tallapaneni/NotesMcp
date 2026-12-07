"""Reading a typed date."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel


class DateParseResponse(WireModel):
    """A typed date read in the server's time zone (unreadable text is a 422 naming ``text``)."""

    date: str
    iso: str
    days_from_today: int
