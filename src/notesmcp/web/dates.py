"""Human-readable date rendering for templates."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = ["format_human_date", "format_relative_time"]


def _to_local(value: datetime, tz: ZoneInfo) -> datetime:
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(tz)


def format_human_date(
    value: datetime | str | None,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
    with_time: bool = False,
) -> str:
    """Render ``value`` as "Today", "Yesterday", "Wed 12 Nov", "in 7 days" or "2 days overdue"."""
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    local = _to_local(value, tz)
    today: date = _to_local(now or datetime.now(UTC), tz).date()
    days = (local.date() - today).days
    if days == 0:
        label = "Today"
    elif days == 1:
        label = "Tomorrow"
    elif days == -1:
        label = "Yesterday"
    elif days < -1:
        label = f"{-days} days overdue"
    elif days <= 7:
        label = f"in {days} days"
    else:
        label = f"{local:%a} {local.day} {local:%b}"
        if local.year != today.year:
            label += f" {local.year}"
    if with_time and days in (0, 1, -1):
        label += f" {local:%H:%M}"
    return label


def format_relative_time(then: datetime, *, now: datetime | None = None) -> str:
    """Render `then` as 'just now' / '4m ago' / '2h ago' / '3d ago'."""
    now = now or datetime.now(UTC)
    # Legacy DBs (and CSV imports) can hand us naive timestamps. Treat them
    # as UTC so the subtraction below never trips ``TypeError: can't subtract
    # offset-naive and offset-aware datetimes``.
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    delta = now - then
    if delta < timedelta(0):
        return "just now"  # future timestamps clamped — clock skew tolerance
    if delta < timedelta(seconds=45):
        return "just now"
    if delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)}m ago"
    if delta < timedelta(days=1):
        return f"{int(delta.total_seconds() // 3600)}h ago"
    return f"{delta.days}d ago"
