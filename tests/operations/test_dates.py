"""Regression tests for require_when boundary validation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.mcp_server.dates import require_when


def test_require_when_iso_returns_aware() -> None:
    out = require_when("until", "2026-01-01T00:00:00+00:00")
    assert out == datetime(2026, 1, 1, tzinfo=UTC)
    assert out.tzinfo is not None


def test_require_when_natural_language_returns_aware() -> None:
    out = require_when(
        "until", "tomorrow 9am", relative_to=datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    )
    assert out.tzinfo is not None
    assert out.date() == datetime(2026, 5, 18).date()
    assert out.hour == 9


def test_require_when_empty_string_raises_validation_error() -> None:
    with pytest.raises(ValidationError) as ei:
        require_when("until", "")
    assert ei.value.field == "until"
    assert "ISO" in ei.value.reason or "natural language" in ei.value.reason


def test_require_when_unparseable_raises_validation_error() -> None:
    with pytest.raises(ValidationError) as ei:
        require_when("since", "clearly not a date string")
    assert ei.value.field == "since"
    assert "ISO" in ei.value.reason or "natural language" in ei.value.reason


def test_require_when_does_not_raise_assertion_error() -> None:
    # Smoke: confirm bad input never surfaces AssertionError to callers.
    for bad in ("", "garbage-not-a-date"):
        with pytest.raises(ValidationError):
            require_when("until", bad)
