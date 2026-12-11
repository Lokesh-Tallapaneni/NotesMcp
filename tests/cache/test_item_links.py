from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import LinkType
from tests.databases import make_cache


async def _seed_item(cache: UnifiedCache, *, id: str, source: str = "local") -> None:
    await cache.upsert_item(
        id=id,
        source=source,
        external_id=None,
        title=f"t-{id}",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_add_link_persists(cache: UnifiedCache) -> None:
    await _seed_item(cache, id="A")
    await _seed_item(cache, id="B")
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    outgoing = await cache.list_links_from("A")
    assert len(outgoing) == 1
    assert outgoing[0]["to_item_id"] == "B"
    assert outgoing[0]["link_type"] == "related_to"


@pytest.mark.asyncio
async def test_add_link_self_raises(cache: UnifiedCache) -> None:
    await _seed_item(cache, id="A")
    with pytest.raises(ValidationError):
        await cache.add_link(
            from_item_id="A",
            to_item_id="A",
            link_type=LinkType.RELATED_TO,
            now=datetime.now(UTC),
        )


@pytest.mark.asyncio
async def test_add_link_idempotent(cache: UnifiedCache) -> None:
    await _seed_item(cache, id="A")
    await _seed_item(cache, id="B")
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    outgoing = await cache.list_links_from("A")
    assert len(outgoing) == 1


@pytest.mark.asyncio
async def test_list_links_from_only_returns_outgoing(cache: UnifiedCache) -> None:
    for x in ("A", "B", "C"):
        await _seed_item(cache, id=x)
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    await cache.add_link(from_item_id="C", to_item_id="A", link_type=LinkType.REFERENCES, now=now)
    outgoing = await cache.list_links_from("A")
    assert {r["to_item_id"] for r in outgoing} == {"B"}


@pytest.mark.asyncio
async def test_list_links_to_only_returns_incoming(cache: UnifiedCache) -> None:
    for x in ("A", "B", "C"):
        await _seed_item(cache, id=x)
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    await cache.add_link(from_item_id="C", to_item_id="A", link_type=LinkType.REFERENCES, now=now)
    incoming = await cache.list_links_to("A")
    assert {r["from_item_id"] for r in incoming} == {"C"}


@pytest.mark.asyncio
async def test_remove_link_returns_true_when_deleted_false_when_not_present(
    cache: UnifiedCache,
) -> None:
    await _seed_item(cache, id="A")
    await _seed_item(cache, id="B")
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    assert (
        await cache.remove_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO)
        is True
    )
    assert (
        await cache.remove_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO)
        is False
    )


@pytest.mark.asyncio
async def test_cascade_delete_with_items(cache: UnifiedCache) -> None:
    await _seed_item(cache, id="A")
    await _seed_item(cache, id="B")
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=LinkType.RELATED_TO, now=now)
    async with cache.connect() as conn:
        await conn.execute("DELETE FROM items WHERE id = ?", ("A",))
    assert await cache.list_links_from("A") == []
    assert await cache.list_links_to("B") == []


async def test_upsert_returns_the_id_a_provider_item_is_already_stored_as(
    cache: UnifiedCache,
) -> None:
    first = await cache.upsert_item(
        id="01J000000000000000000FIRST", source="github", external_id="a/b#1", title="t"
    )
    again = await cache.upsert_item(
        id="01J00000000000000000SECOND", source="github", external_id="a/b#1", title="t2"
    )
    assert (first, again) == ("01J000000000000000000FIRST", "01J000000000000000000FIRST")
