"""A provider's store reaches only its own rows and checkpoints (audit G1, P1-2)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import LinkType
from tests.databases import make_cache


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    try:
        yield c
    finally:
        await c.close()


async def test_writes_are_stored_under_the_stores_source(cache: UnifiedCache) -> None:
    store = cache.get_source_store("acme")
    item_id = await store.upsert_item(external_id="A-1", title="one", source="github")
    row = await cache.get_item_row(item_id)
    assert row is not None and row["source"] == "acme"
    await store.upsert_project(id="p1", external_id="P", name="Proj", source="github")
    assert [p["source"] for p in await store.list_projects()] == ["acme"]


async def test_reads_see_only_the_stores_source(cache: UnifiedCache) -> None:
    await cache.get_source_store("acme").upsert_item(external_id="X", title="mine")
    await cache.get_source_store("other").upsert_item(external_id="X", title="theirs")
    acme = cache.get_source_store("acme")
    found = await acme.item_by_external("X")
    assert found is not None and found["title"] == "mine"
    assert [r["title"] for r in await acme.find_items(include_archived=True)] == ["mine"]
    assert await acme.count_items() == 1


async def test_another_sources_item_id_is_refused(cache: UnifiedCache) -> None:
    theirs = await cache.get_source_store("other").upsert_item(external_id="T", title="theirs")
    acme = cache.get_source_store("acme")
    mine = await acme.upsert_item(external_id="M", title="mine")
    with pytest.raises(ValidationError):
        await acme.reconcile_tags(theirs, set())
    with pytest.raises(ValidationError):
        await acme.set_parent(mine, theirs)
    with pytest.raises(ValidationError):
        await acme.replace_dependencies(theirs, blocker_ids=frozenset(), blocked_ids=None)
    with pytest.raises(ValidationError):
        await acme.replace_links(theirs, frozenset(), now=datetime.now(UTC))


async def test_an_own_item_not_handed_out_by_this_store_is_accepted(cache: UnifiedCache) -> None:
    item_id = await cache.get_source_store("acme").upsert_item(external_id="M", title="mine")
    fresh = cache.get_source_store("acme")  # a new store has not seen the id: it checks the row
    tag = await fresh.upsert_tag("red")
    await fresh.reconcile_tags(item_id, {tag})
    assert (await cache.get_tag_names_for_items([item_id]))[item_id] == ["red"]


async def test_relations_are_recorded_with_the_source_as_origin(cache: UnifiedCache) -> None:
    acme = cache.get_source_store("acme")
    a = await acme.upsert_item(external_id="A", title="a")
    b = await acme.ensure_placeholder("B", title="b", external_url=None)
    await acme.replace_links(a, frozenset({(b, LinkType.RELATED_TO)}), now=datetime.now(UTC))
    await acme.replace_dependencies(a, blocker_ids=frozenset({b}), blocked_ids=None)
    assert await cache.get_source_store("acme").set_parent(a, b) is True


async def test_checkpoints_are_kept_apart_and_cleared_together(cache: UnifiedCache) -> None:
    acme, other = cache.get_source_store("acme"), cache.get_source_store("other")
    await acme.set_checkpoint("sync_token", "a1")
    await other.set_checkpoint("sync_token", "o1")
    assert await cache.get_sync_checkpoint("acme:sync_token") == "a1"
    assert (await acme.checkpoint("sync_token"), await other.checkpoint("sync_token")) == (
        "a1",
        "o1",
    )
    await acme.clear_checkpoints()
    assert await acme.checkpoint("sync_token") is None
    assert await other.checkpoint("sync_token") == "o1"


async def test_removals_touch_only_the_stores_source(cache: UnifiedCache) -> None:
    acme, other = cache.get_source_store("acme"), cache.get_source_store("other")
    keep = await acme.upsert_item(external_id="K", title="keep")
    gone = await acme.upsert_item(external_id="G", title="gone")
    await other.upsert_item(external_id="G", title="theirs")
    assert await acme.remove_missing_upstream(["K"]) == [gone]
    assert await acme.remove_by_external_id(["K"]) == [keep]
    assert await other.count_items() == 1


async def test_a_store_needs_a_source_name(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError):
        cache.get_source_store("")
