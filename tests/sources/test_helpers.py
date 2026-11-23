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


async def _item_with_file(cache: UnifiedCache, folder: Path, external_id: str) -> Path:
    item_id = f"item-{external_id}"
    await cache.upsert_item(id=item_id, source="github", external_id=external_id, title="t")
    stored = folder / f"file-{external_id.replace('/', '-').replace('#', '-')}"
    stored.write_bytes(b"x")
    await cache.add_attachment(
        id=f"att-{external_id}",
        item_id=item_id,
        file_name="a.txt",
        mime_type="text/plain",
        size_bytes=1,
        stored_name=stored.name,
        added_by="test",
        created_at="2026-01-01T00:00:00+00:00",
    )
    return stored


@pytest.mark.parametrize("removal", ["missing_upstream", "reported_deleted"])
async def test_removing_an_item_upstream_deletes_its_attachment_files(
    tmp_path: Path, removal: str
) -> None:
    from notesmcp.sources._helpers import remove_deleted_upstream, remove_reported_deleted

    folder = tmp_path / "attachments"
    folder.mkdir()
    c = UnifiedCache(path=str(tmp_path / "f.db"), attachments_path=folder)
    await c.open()
    await c.migrate()
    try:
        gone = await _item_with_file(c, folder, "a/b#1")
        kept = await _item_with_file(c, folder, "a/b#2")
        if removal == "missing_upstream":
            await remove_deleted_upstream(c, source="github", present_external_ids=["a/b#2"])
        else:
            await remove_reported_deleted(c, source="github", external_ids=["a/b#1"])
        assert not gone.exists()
        assert kept.exists()
    finally:
        await c.close()
