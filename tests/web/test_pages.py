from __future__ import annotations

from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache
from tests.web.conftest import aggregator_app


def _client() -> TestClient:
    return aggregator_app()[1]


async def _build_aggregator_with_mixed_items() -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    await cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="rollout local note",
        is_task=False,
    )
    await cache.upsert_item(
        id="G1",
        source="github",
        external_id="gh-1",
        title="rollout github issue",
        is_task=True,
    )
    return svc


def test_root_redirects_today() -> None:
    c = _client()
    # Once setup is put off (or a password chosen: test_first_run_setup.py), / is Today.
    r = c.get("/", follow_redirects=False, headers={"Cookie": "nm_setup_later=1"})
    assert r.status_code in (302, 307)
    assert r.headers["location"].endswith("/today")


# Legacy list routes now 307-redirect into /console (one triage template).
# These tests verify the redirect target is correct — the content lives
# in the console template + is exercised by tests/web/test_console_route.py.


def test_today_renders_the_v3_page() -> None:
    c = _client()
    r = c.get("/today", follow_redirects=False)
    assert r.status_code == 200
    assert '<h1 class="page-title">Today</h1>' in r.text
