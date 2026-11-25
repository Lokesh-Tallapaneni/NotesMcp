"""Two writes that add the same new tag at once both succeed and share one tag."""

from __future__ import annotations

import asyncio

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore


async def _service() -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


async def test_tagging_two_items_with_one_new_tag_at_once_succeeds() -> None:
    svc = await _service()
    try:
        first = await svc.add_item(title="first", is_task=True)
        second = await svc.add_item(title="second", is_task=True)
        tagged = await asyncio.gather(
            svc.add_tags(first.id, ["brand-new"]), svc.add_tags(second.id, ["brand-new"])
        )
        assert tagged[0].tag_ids == tagged[1].tag_ids and len(tagged[0].tag_ids) == 1
    finally:
        await svc.close_adapter()


async def test_a_second_id_for_an_existing_tag_name_keeps_the_first() -> None:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    try:
        assert await cache.upsert_tag(id="T1", name="urgent") == "T1"
        assert await cache.upsert_tag(id="T2", name="urgent") == "T1"
        rows = await cache.list_tag_rows()
    finally:
        await cache.close()
    assert [(r["id"], r["name"]) for r in rows] == [("T1", "urgent")]
