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
    assert r.json() == {
        "code": "forbidden",
        "message": "ip_not_allowed",
        "details": {},
        "error": "ip_not_allowed",
    }


def test_missing_session_redirects_to_login(client_requires_master_key: TestClient) -> None:
    r = client_requires_master_key.get("/today", follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("/settings/login?next=")
    assert "%2Ftoday" in loc or "/today" in loc


@pytest.fixture
def remote_keyed_with_dashboard_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[TestClient, str]:
    from notesmcp.security import api_key_middleware as akmw
    from notesmcp.security import api_keys as ak

    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    svc = asyncio.run(_build_and_persist(tmp_path / "u.db", require_master_key_for_dashboard=True))
    key = asyncio.run(ak.mint(svc.cache, label="scraper", scope="admin"))
    return TestClient(create_app(service=svc)), key.token


@pytest.mark.parametrize("path", ["/metrics", "/openapi.json", "/docs", "/redoc"])
def test_keyed_callers_reach_gated_paths_with_the_dashboard_lock_on(
    remote_keyed_with_dashboard_lock: tuple[TestClient, str], path: str
) -> None:
    client, token = remote_keyed_with_dashboard_lock
    r = client.get(path, headers={"Authorization": f"Bearer {token}"}, follow_redirects=False)
    assert r.status_code == 200


@pytest.mark.parametrize("path", ["/metrics", "/openapi.json"])
def test_keyless_callers_get_the_key_error_not_the_login_page(
    remote_keyed_with_dashboard_lock: tuple[TestClient, str], path: str
) -> None:
    client, _ = remote_keyed_with_dashboard_lock
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 401
    assert r.json()["code"] == "missing_api_key"


def test_dashboard_pages_still_need_the_session_with_a_key(
    remote_keyed_with_dashboard_lock: tuple[TestClient, str],
) -> None:
    client, token = remote_keyed_with_dashboard_lock
    r = client.get("/today", headers={"Authorization": f"Bearer {token}"}, follow_redirects=False)
    assert r.status_code == 303


def test_the_push_channel_honours_the_ip_allowlist(client_with_ip_denied: TestClient) -> None:
    """The WebSocket upgrade skips the HTTP gate, so the handler applies the allowlist itself."""
    with (
        client_with_ip_denied.websocket_connect("/api/v1/agents/ws") as ws,
        pytest.raises(Exception) as closed,
    ):
        ws.receive_json()
    assert "4403" in str(closed.value)
