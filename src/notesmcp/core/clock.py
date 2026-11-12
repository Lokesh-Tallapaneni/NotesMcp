"""The injectable clock: a callable returning the current time, so tests can pin it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """The default clock: the current time in UTC."""
    return datetime.now(UTC)


def start_of_day(moment: datetime) -> datetime:
    """Midnight at the start of ``moment``'s day, in ``moment``'s own timezone."""
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


__all__ = ["Clock", "start_of_day", "utc_now"]
