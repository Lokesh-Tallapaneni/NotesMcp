from datetime import UTC, datetime

import pytest

from notesmcp.mcp_server.dates import parse_when


def test_none_returns_none() -> None:
    assert parse_when(None) is None


def test_iso_pass_through() -> None:
    out = parse_when("2026-05-18T09:00:00+00:00")
    assert out == datetime(2026, 5, 18, 9, 0, tzinfo=UTC)


def test_natural_language() -> None:
    out = parse_when("tomorrow 9am", relative_to=datetime(2026, 5, 17, 12, 0, tzinfo=UTC))
    assert out is not None
    assert out.date() == datetime(2026, 5, 18).date()
    assert out.hour == 9


def test_invalid_raises() -> None:
    with pytest.raises(ValueError):
        parse_when("clearly not a date string")
