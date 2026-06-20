"""Unit tests for shared adapter row helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.adapters._row_utils import parse_dt, parse_tag_csv
from notesmcp.core.ids import TagId


def test_parse_dt_none_returns_none() -> None:
    assert parse_dt(None) is None


def test_parse_dt_iso_aware_roundtrip() -> None:
    raw = "2024-01-01T00:00:00+00:00"
    parsed = parse_dt(raw)
    assert parsed == datetime(2024, 1, 1, tzinfo=UTC)
    assert parsed is not None
    assert parsed.isoformat() == raw


def test_parse_tag_csv_empty_string_returns_empty() -> None:
    assert parse_tag_csv("") == frozenset()


def test_parse_tag_csv_dedupes_repeated_ids() -> None:
    result = parse_tag_csv("a,b,a")
    assert result == frozenset({TagId("a"), TagId("b")})


def test_parse_tag_csv_preserves_order_independence() -> None:
    assert parse_tag_csv("a,b,c") == parse_tag_csv("c,b,a")
