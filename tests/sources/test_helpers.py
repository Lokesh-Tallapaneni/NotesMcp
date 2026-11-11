"""resolve_or_mint and sync_tags, the steps every provider sync shares."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.aggregator.provider import SyncResult  # noqa: F401  (import order: breaks a cycle)
from notesmcp.cache.unified import UnifiedCache
from notesmcp.sources._helpers import resolve_or_mint, sync_tags


@pytest.fixture
async def cache(tmp_path: Path):
    c = UnifiedCache(path=str(tmp_path / "h.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_resolve_or_mint_reuses_the_id_of_a_known_item(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="known-id", source="github", external_id="a/b#1", title="t")
    assert await resolve_or_mint(cache, source="github", external_id="a/b#1") == "known-id"


async def test_resolve_or_mint_mints_a_fresh_id_for_an_unknown_item(cache: UnifiedCache) -> None:
    first = await resolve_or_mint(cache, source="github", external_id="a/b#2")
    second = await resolve_or_mint(cache, source="github", external_id="a/b#2")
    assert first and second and first != second  # nothing stored yet, so each call mints
    same_number_other_source = await resolve_or_mint(cache, source="azure", external_id="a/b#1")
    assert same_number_other_source != "known-id"


async def test_sync_tags_creates_links_and_is_idempotent(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="local", external_id="i1", title="t")
    await sync_tags(cache, "i1", ["bug", "  urgent  ", "bug"])
    await sync_tags(cache, "i1", ["bug"])
    names = {t["name"] for t in await cache.list_tag_rows()}
    assert names == {"bug", "urgent"}
    assert len(await cache.get_item_tag_ids("i1")) == 2


async def test_sync_tags_ignores_blank_names(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="local", external_id="i1", title="t")
    await sync_tags(cache, "i1", ["", "   ", ";"])
    names = {t["name"] for t in await cache.list_tag_rows()}
    assert names == {";"}
    await sync_tags(cache, "i1", [])
    assert len(await cache.get_item_tag_ids("i1")) == 1
