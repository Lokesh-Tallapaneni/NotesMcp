"""The shared clock type and its UTC default."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from notesmcp.core.clock import Clock, utc_now


def test_the_default_clock_is_timezone_aware_utc_and_current() -> None:
    now = utc_now()
    assert now.tzinfo is UTC
    assert abs(datetime.now(UTC) - now) < timedelta(seconds=5)


def test_a_fixed_function_satisfies_the_clock_type() -> None:
    pinned = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    clock: Clock = lambda: pinned  # noqa: E731
    assert clock() == pinned
