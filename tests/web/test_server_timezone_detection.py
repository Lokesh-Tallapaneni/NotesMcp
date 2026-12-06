"""Without NOTESMCP_TIMEZONE the day follows this computer's zone, else UTC with a warning."""

from __future__ import annotations

import logging

import pytest

import notesmcp.config as config
from notesmcp.config import Settings


def test_the_setting_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Europe/Berlin")
    monkeypatch.setattr(config, "detect_local_zone", lambda: "Asia/Tokyo")
    s = Settings()
    assert (s.timezone, s.timezone_source) == ("Europe/Berlin", "setting")


def test_unset_follows_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_TIMEZONE", raising=False)
    monkeypatch.setattr(config, "detect_local_zone", lambda: "Asia/Tokyo")
    s = Settings()
    assert (s.timezone, s.timezone_source) == ("Asia/Tokyo", "detected")


def test_unset_and_undetectable_is_utc_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("NOTESMCP_TIMEZONE", raising=False)
    monkeypatch.setattr(config, "detect_local_zone", lambda: None)
    s = Settings()
    assert (s.timezone, s.timezone_source) == ("UTC", "fallback")
    with caplog.at_level(logging.WARNING, logger="notesmcp.config"):
        s.log_timezone()
    assert any(
        "using UTC" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records
    )


def test_a_detected_name_that_cannot_load_counts_as_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()
    import tzlocal

    monkeypatch.setattr(tzlocal, "get_localzone_name", lambda: "Not/AZone")
    assert config.detect_local_zone() is None
    monkeypatch.setattr(tzlocal, "get_localzone_name", lambda: "Asia/Tokyo")
    assert config.detect_local_zone() == "Asia/Tokyo"


def test_the_sidebar_counts_say_where_the_zone_came_from(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from veloce import TestClient

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    monkeypatch.delenv("NOTESMCP_TIMEZONE", raising=False)
    monkeypatch.setattr(config, "detect_local_zone", lambda: "Asia/Tokyo")
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    counts = client.get("/api/ui/nav/counts").json()
    assert (counts["timezone"], counts["timezone_source"]) == ("Asia/Tokyo", "detected")


def test_settings_shows_the_zone_in_use_and_where_it_came_from() -> None:
    from pathlib import Path

    js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "settings.js"
    ).read_text(encoding="utf-8")
    assert 'id="zone-note"' in js and "nav.timezone_source" in js
    for source in ("setting:", "detected:", "fallback:"):
        assert source in js
