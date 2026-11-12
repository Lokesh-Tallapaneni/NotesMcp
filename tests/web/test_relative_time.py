"""format_relative_time."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from notesmcp.services.dates import format_relative_time


def test_format_relative_time_seconds() -> None:
    now = datetime(2026, 6, 13, 12, 0, tzinfo=UTC)
    assert format_relative_time(now - timedelta(seconds=20), now=now) == "just now"
    assert format_relative_time(now - timedelta(minutes=4), now=now) == "4m ago"
    assert format_relative_time(now - timedelta(hours=2), now=now) == "2h ago"
    assert format_relative_time(now - timedelta(days=3), now=now) == "3d ago"


def test_format_relative_time_treats_naive_timestamps_as_utc_and_clamps_the_future() -> None:
    now = datetime(2026, 6, 13, 12, 0, tzinfo=UTC)
    assert format_relative_time(datetime(2026, 6, 13, 10, 0), now=now) == "2h ago"
    assert format_relative_time(now + timedelta(minutes=5), now=now) == "just now"
