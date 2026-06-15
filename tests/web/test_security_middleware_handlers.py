"""End-to-end verification that Forbidden/SessionExpired raised by the gate
middleware are translated into HTTP responses by the web error handlers.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.settings_store import AppSettings, AppSettingsStore
from notesmcp.web.app import create_app

_TEST_PASSPHRASE = "test-master-key"


async def _build_and_persist(db_path: Path, **security_kwargs: object) -> AggregatorService:
    cache = UnifiedCache(path=str(db_path))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    app_store = AppSettingsStore(cache=cache)
    await app_store.save(AppSettings(**security_kwargs))  # type: ignore[arg-type]
    return svc


@pytest.fixture
def client_with_ip_denied(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    svc = asyncio.run(_build_and_persist(tmp_path / "u.db", allowed_ips=("10.0.0.0/8",)))
    return TestClient(create_app(service=svc))


@pytest.fixture
def client_requires_master_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_and_persist(tmp_path / "u.db", require_master_key_for_dashboard=True))
    return TestClient(create_app(service=svc))


def test_ip_denied_returns_403_json(client_with_ip_denied: TestClient) -> None:
    r = client_with_ip_denied.get("/today", follow_redirects=False)
    assert r.status_code == 403
    assert r.json() == {"error": "ip_not_allowed"}


def test_missing_session_redirects_to_login(client_requires_master_key: TestClient) -> None:
    r = client_requires_master_key.get("/today", follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("/settings/login?next=")
    assert "%2Ftoday" in loc or "/today" in loc
