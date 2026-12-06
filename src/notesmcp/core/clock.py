"""The injectable clock and the server's calendar days in its configured time zone."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from notesmcp.core.errors import ConfigError

Clock = Callable[[], datetime]

UTC_ZONE = ZoneInfo("UTC")


def utc_now() -> datetime:
    """The default clock: the current time in UTC."""
    return datetime.now(UTC)


def load_zone(name: str, setting: str = "NOTESMCP_TIMEZONE") -> ZoneInfo:
    """The IANA time zone ``name`` (``Asia/Kolkata``); ``ConfigError`` naming ``setting`` if not."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ConfigError(
            f"{setting}={name!r} is not a known IANA time zone "
            "(examples: UTC, Asia/Kolkata, America/New_York; Windows needs the tzdata package)"
        ) from e


@dataclass(frozen=True, slots=True)
class LocalDay:
    """Which calendar day it is, and where days start, in one time zone.

    ``now()`` carries the zone, so ``now.date()`` is the local date. Day starts are returned as
    UTC instants because stored timestamps and SQL comparisons are UTC. Midnights are built from
    the calendar date, never by adding 24 hours, so days of 23 or 25 hours (DST) come out right.
    """

    zone: ZoneInfo = UTC_ZONE
    clock: Clock = field(default=utc_now)

    @property
    def zone_name(self) -> str:
        return self.zone.key

    def now(self) -> datetime:
        """The clock's current time, in the zone."""
        return self.clock().astimezone(self.zone)

    def today(self) -> date:
        return self.now().date()

    def date_of(self, moment: datetime) -> date:
        """The local calendar date of an aware ``moment``."""
        if moment.tzinfo is None:
            raise ValueError(f"naive datetime has no time zone: {moment.isoformat()}")
        return moment.astimezone(self.zone).date()

    def start_of(self, day: date) -> datetime:
        """The first instant of local ``day``, as UTC."""
        return datetime.combine(day, time(), tzinfo=self.zone).astimezone(UTC)


__all__ = ["UTC_ZONE", "Clock", "LocalDay", "load_zone", "utc_now"]
