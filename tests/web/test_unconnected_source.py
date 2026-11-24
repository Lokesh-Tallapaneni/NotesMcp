"""A5 (design A05): a source that is not connected answers plainly."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app

H = {"X-Requested-With": "NotesMCP"}


async def _aggregator_with_unconnected_github() -> tuple[AggregatorService, str]:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key="k")
    sources = await build_sources(
        names=["local", "github"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    await cache.upsert_item(
        id="gh1", source="github", external_id="o/r#1", title="A GitHub issue", is_task=True
    )
    return svc, "gh1"


def test_comments_of_an_unconnected_source_say_it_is_not_connected() -> None:
    svc, item = asyncio.run(_aggregator_with_unconnected_github())
    client = TestClient(create_app(service=svc))
    r = client.get(f"/api/v1/items/{item}/comments", headers=H)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["code"] == "source_not_configured" and "github" in body["message"]
    assert "does not support" not in r.text


def test_local_items_still_have_an_empty_thread() -> None:
    svc, _ = asyncio.run(_aggregator_with_unconnected_github())
    note = asyncio.run(svc.add_item(title="mine"))
    client = TestClient(create_app(service=svc))
    r = client.get(f"/api/v1/items/{note.id}/comments", headers=H)
    assert r.status_code == 200 and r.json()["comments"] == []
