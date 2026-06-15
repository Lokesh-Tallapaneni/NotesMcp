from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client_with_items(*titles: str) -> TestClient:
    a = FakeAdapter()
    svc = ItemService(adapter=a)
    for t in titles:
        asyncio.run(svc.add_item(title=t))
    return TestClient(create_app(service=svc))


def test_get_dashboard_returns_200_with_section_markers() -> None:
    c = _client_with_items("alpha", "bravo")
    r = c.get("/dashboard")
    assert r.status_code == 200
    body = r.text
    for marker in (
        'data-section="backend"',
        'data-section="kpis"',
        'data-section="backlog"',
        'data-section="recent"',
        'data-section="projects"',
        'data-section="tags"',
    ):
        assert marker in body, marker


def test_get_dashboard_empty_state() -> None:
    c = _client_with_items()
    r = c.get("/dashboard")
    assert r.status_code == 200
    assert 'data-section="empty"' in r.text


def test_post_dashboard_sync_local_returns_400() -> None:
    c = _client_with_items("only")
    r = c.post("/api/dashboard/sync")
    assert r.status_code == 400
    payload = r.json()
    assert payload["code"] == "not_remote"


def test_post_dashboard_sync_remote_returns_202() -> None:
    class _RemoteFake(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.sync_calls = 0

        async def backend_info(self) -> dict:  # type: ignore[override]
            return {"backend": "fake-remote", "identity": {}, "is_remote": True}

        async def sync(self) -> None:  # type: ignore[override]
            self.sync_calls += 1

    a = _RemoteFake()
    svc = ItemService(adapter=a)
    c = TestClient(create_app(service=svc))
    r = c.post("/api/dashboard/sync")
    assert r.status_code == 202
    # sync runs in background; drain the TestClient's event loop one tick
    c._loop.run_until_complete(asyncio.sleep(0.05))
    assert a.sync_calls == 1


def test_dashboard_includes_source_strip_section() -> None:
    c = _client_with_items()
    r = c.get("/dashboard")
    assert r.status_code == 200
    assert 'data-section="sources"' in r.text


def test_dashboard_source_filter_query_param_renders() -> None:
    c = _client_with_items("alpha", "bravo")
    r = c.get("/dashboard?source=local")
    assert r.status_code == 200
    assert 'data-section="kpis"' in r.text


def test_source_page_renders() -> None:
    c = _client_with_items()
    r = c.get("/source/local")
    assert r.status_code == 200
    assert "local" in r.text


def test_today_supports_source_query_param() -> None:
    c = _client_with_items("alpha")
    r = c.get("/today?source=local")
    assert r.status_code == 200


def test_dashboard_kicks_stale_sources_on_access(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Loading /dashboard must call AggregatorService.kick_stale_syncs() once."""
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

    async def build() -> AggregatorService:
        cache = UnifiedCache(path=":memory:")
        await cache.open()
        await cache.migrate()
        from notesmcp.sources.local import LocalSource

        local = await LocalSource.from_credentials(cache=cache, creds={})
        return AggregatorService(
            cache=cache,
            sources={"local": local},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    svc = asyncio.run(build())
    calls: list[None] = []

    async def fake_kick() -> list[str]:
        calls.append(None)
        return []

    monkeypatch.setattr(svc, "kick_stale_syncs", fake_kick)
    c = TestClient(create_app(service=svc))
    r = c.get("/dashboard")
    assert r.status_code == 200
    assert len(calls) == 1


def test_dashboard_renders_unconfigured_source_as_yellow_tile() -> None:
    """An UnconfiguredSource registered with the aggregator surfaces as an
    amber tile linking to /settings instead of /source/<name>."""
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.schema import CredentialSchema
    from notesmcp.credentials.store import CredentialStore

    async def build() -> AggregatorService:
        cache = UnifiedCache(path=":memory:")
        await cache.open()
        await cache.migrate()
        from notesmcp.sources.local import LocalSource

        local = await LocalSource.from_credentials(cache=cache, creds={})
        schema = CredentialSchema(source="github", title="GitHub", fields=())
        stub = UnconfiguredSource(name="github", schema=schema)
        return AggregatorService(
            cache=cache,
            sources={"local": local, "github": stub},  # type: ignore[dict-item]
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    svc = asyncio.run(build())
    c = TestClient(create_app(service=svc))
    r = c.get("/dashboard")
    assert r.status_code == 200
    body = r.text
    assert "source-tile--amber" in body
    assert "source-tile--unconfigured" in body
    assert "needs configuration" in body
    assert "/settings#source-github" in body
    assert "Configure" in body
