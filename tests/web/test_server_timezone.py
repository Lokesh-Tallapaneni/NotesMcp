"""NOTESMCP_TIMEZONE end to end: the real app decides "today" in the configured zone."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from veloce import TestClient

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
# 01:30 on 14 Nov in India; still the 13th in UTC.
NOW = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)


async def _service(settings: Settings) -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, clock=lambda: NOW
    )


@pytest.fixture
def india(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Asia/Kolkata")
    settings = Settings()
    return TestClient(create_app(service=asyncio.run(_service(settings)), settings=settings))


def _task(client: TestClient, title: str, due: str) -> dict:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    item_id = str(r.json()["id"])
    r = client.patch(f"/api/v1/items/{item_id}", json={"due": due}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_today_view_and_nav_counts_use_the_configured_day(india: TestClient) -> None:
    _task(india, "due today", "2026-11-14")
    _task(india, "due tomorrow", "2026-11-15")
    view = india.get("/api/v1/today/view", headers=H).json()
    assert view["date"] == "2026-11-14"
    assert [r["title"] for r in view["act_now"]] == ["due today"]
    nav = india.get("/api/v1/nav/counts", headers=H).json()
    assert nav["today"] == 1
    assert nav["timezone"] == "Asia/Kolkata"


def test_a_plain_due_date_keeps_the_local_offset_on_the_wire(india: TestClient) -> None:
    item = _task(india, "plain", "2026-11-20")
    assert item["due_at"] == "2026-11-20T00:00:00+05:30"


def test_date_parse_preview_counts_local_days(india: TestClient) -> None:
    data = india.get("/api/v1/dates/parse", params={"text": "tomorrow"}, headers=H).json()
    assert data["ok"] is True
    assert data["date"] == "2026-11-15" and data["days_from_today"] == 1


def test_the_default_server_reports_utc(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/v1/nav/counts", headers=H).json()["timezone"] == "UTC"


def test_an_unknown_zone_stops_the_app_from_being_built(monkeypatch: pytest.MonkeyPatch) -> None:
    from notesmcp.core.errors import ConfigError

    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Not/AZone")
    with pytest.raises(ConfigError, match="Not/AZone"):
        Settings()
