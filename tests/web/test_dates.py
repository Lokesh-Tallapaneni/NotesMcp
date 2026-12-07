from datetime import UTC, datetime

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.services.dates import format_human_date

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2026, 11, 11, 9, 0, tzinfo=UTC), "Today"),
        (datetime(2026, 11, 10, 9, 0, tzinfo=UTC), "Yesterday"),
        (datetime(2026, 11, 12, 9, 0, tzinfo=UTC), "Tomorrow"),
        (datetime(2026, 11, 8, 9, 0, tzinfo=UTC), "3 days overdue"),
        (datetime(2026, 11, 17, 10, 57, 31, 419485, tzinfo=UTC), "in 6 days"),
        (datetime(2026, 12, 25, 9, 0, tzinfo=UTC), "Fri 25 Dec"),
        (datetime(2027, 1, 5, 9, 0, tzinfo=UTC), "Tue 5 Jan 2027"),
        (None, "—"),
    ],
)
def test_format_human_date(value: datetime | None, expected: str) -> None:
    assert format_human_date(value, tz_name="UTC", now=NOW) == expected


def test_format_human_date_uses_display_timezone() -> None:
    late_utc = datetime(2026, 11, 11, 20, 0, tzinfo=UTC)
    assert format_human_date(late_utc, tz_name="Asia/Kolkata", now=NOW) == "Tomorrow"


def test_format_human_date_accepts_iso_string() -> None:
    assert format_human_date("2026-11-11T09:00:00+00:00", tz_name="UTC", now=NOW) == "Today"


def test_an_unknown_display_zone_is_an_error_not_utc() -> None:
    with pytest.raises(ConfigError, match="NOTESMCP_DISPLAY_TIMEZONE"):
        format_human_date(NOW, tz_name="Mars/Base", now=NOW)
