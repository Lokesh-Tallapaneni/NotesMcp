"""An item found by its provider key is refiled when its external_id moves (item_remote_keys)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _item(cache: UnifiedCache, item_id: str, external_id: str, key: str | None) -> None:
    await cache.upsert_item(id=item_id, source="github", external_id=external_id, title=item_id)
    if key is not None:
        await cache.set_remote_key(source="github", item_id=item_id, remote_key=key)


async def _external_ids(cache: UnifiedCache) -> dict[str, str]:
    return {str(r["id"]): str(r["external_id"]) for r in await cache.find_item_rows()}


async def test_an_item_found_by_its_key_is_refiled_under_the_new_external_id(
    cache: UnifiedCache,
) -> None:
    await _item(cache, "a", "o/old#1", "N1")
    found = await cache.resolve_remote_item(source="github", external_id="o/new#1", remote_key="N1")
    assert found == "a"
    assert await _external_ids(cache) == {"a": "o/new#1"}


async def test_an_item_without_a_key_is_found_by_its_external_id(cache: UnifiedCache) -> None:
    await _item(cache, "a", "o/r#1", None)
    found = await cache.resolve_remote_item(source="github", external_id="o/r#1", remote_key="N1")
    assert found == "a"


async def test_a_new_item_resolves_to_none(cache: UnifiedCache) -> None:
    found = await cache.resolve_remote_item(source="github", external_id="o/r#9", remote_key="N9")
    assert found is None


async def test_a_row_holding_the_external_id_with_another_key_is_moved_aside(
    cache: UnifiedCache,
) -> None:
    await _item(cache, "stale", "o/r#1", "N_OTHER")
    found = await cache.resolve_remote_item(source="github", external_id="o/r#1", remote_key="N1")
    assert found is None
    assert (await _external_ids(cache))["stale"] == "o/r#1~N_OTHER"


async def test_refiling_moves_a_stale_holder_of_the_new_external_id_aside(
    cache: UnifiedCache,
) -> None:
    await _item(cache, "a", "o/old#1", "N1")
    await _item(cache, "stale", "o/new#1", "N_OTHER")
    found = await cache.resolve_remote_item(source="github", external_id="o/new#1", remote_key="N1")
    assert found == "a"
    assert await _external_ids(cache) == {"a": "o/new#1", "stale": "o/new#1~N_OTHER"}


async def test_keys_belong_to_one_source(cache: UnifiedCache) -> None:
    await _item(cache, "a", "o/r#1", "N1")
    found = await cache.resolve_remote_item(source="azure", external_id="o/r#1", remote_key="N1")
    assert found is None


async def test_removing_an_item_forgets_its_key(cache: UnifiedCache) -> None:
    await _item(cache, "a", "o/r#1", "N1")
    store = cache.get_source_store("github")
    await store.remove_by_external_id(["o/r#1"])
    found = await cache.resolve_remote_item(source="github", external_id="o/r#2", remote_key="N1")
    assert found is None
