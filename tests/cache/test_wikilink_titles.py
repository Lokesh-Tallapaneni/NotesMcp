"""Links by title survive: they wait for their item, and follow it when it is renamed."""

from __future__ import annotations

import pathlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.cache._wikilinks import index_stored_wikilinks
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: pathlib.Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _put(
    cache: UnifiedCache, item: str, title: str, body: str = "", *, archived: bool = False
) -> None:
    await cache.upsert_item(
        id=item, source="local", external_id=None, title=title, body=body, archived=archived
    )


async def _targets(cache: UnifiedCache, item: str) -> set[str]:
    return {row["to_item_id"] for row in await cache.list_links_from(item)}


async def test_a_waiting_link_connects_when_its_item_is_created(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "see [[Road  Map]]")
    assert await _targets(cache, "note") == set()
    await _put(cache, "map", "**road map**")
    assert await _targets(cache, "note") == {"map"}


async def test_a_waiting_link_connects_when_a_synced_item_arrives(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "see [[Bug]]")
    await cache.upsert_item(id="bug", source="github", external_id="r#1", title="Bug")
    assert await _targets(cache, "note") == {"bug"}


async def test_a_waiting_link_connects_to_a_renamed_or_restored_item(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Plan]] [[Shelf]]")
    await _put(cache, "a", "Draft")
    await _put(cache, "b", "Shelf", archived=True)
    assert await _targets(cache, "note") == set()
    await _put(cache, "a", "Plan")
    await _put(cache, "b", "Shelf")
    assert await _targets(cache, "note") == {"a", "b"}


async def test_a_renamed_item_is_still_found_by_its_old_title(cache: UnifiedCache) -> None:
    await _put(cache, "a", "Old")
    await _put(cache, "note", "Note", "[[Old]]")
    await _put(cache, "a", "New")
    assert await cache.find_item_ids_by_title(["old", "new"]) == {"old": ["a"], "new": ["a"]}
    assert await cache.list_all_old_titles() == [{"item_id": "a", "title": "Old"}]


async def test_a_link_stays_when_another_item_takes_the_old_title(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Old]]")
    await _put(cache, "a", "Old")
    await _put(cache, "a", "New")
    await _put(cache, "b", "Old")
    await _put(cache, "late", "Late", "[[Old]] [[New]]")
    await cache.connect_item_wikilinks("late", {"old": "b", "new": "a"}, datetime.now(UTC))
    assert await cache.find_item_ids_by_title(["Old"]) == {"old": ["b"]}
    assert await _targets(cache, "note") == {"a"}
    assert await _targets(cache, "late") == {"a", "b"}
    await _put(cache, "note", "Note", "more on [[Old]]")
    assert await cache.list_wikilink_targets("note") == {"old": {"id": "a", "title": "New"}}
    assert await cache.list_titles_linked_as("old", besides="b") == ["New"]


async def test_a_link_moves_once_its_item_is_archived_or_deleted(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Old]] [[Was]]")
    for item, title in (("a", "Old"), ("c", "Was")):
        await _put(cache, item, title)
        await _put(cache, item, f"{title} now")
    await _put(cache, "b", "Old")
    assert await _targets(cache, "note") == {"a", "c"}
    await _put(cache, "a", "Old now", archived=True)
    await _put(cache, "c", "Was now", archived=True)
    await cache.delete_archived_items(["c"])
    await _put(cache, "b", "Old now")
    await _put(cache, "b", "Old")
    await _put(cache, "d", "Was")
    assert await _targets(cache, "note") == {"b", "d"}


async def test_a_shared_title_makes_no_link_and_drops_none(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Twin]]")
    await _put(cache, "one", "Twin")
    await _put(cache, "two", "Twin")
    assert await _targets(cache, "note") == {"one"}
    await _put(cache, "late", "Late", "[[Twin]]")
    assert await _targets(cache, "late") == set()
    await _put(cache, "one", "Twin", archived=True)
    assert await _targets(cache, "late") == {"two"}


async def test_a_title_named_back_leaves_no_old_title_behind(cache: UnifiedCache) -> None:
    for title in ("A", "B", "A"):
        await _put(cache, "a", title)
    assert [r["title"] for r in await cache.list_all_old_titles()] == ["B"]


async def test_a_purged_item_leaves_the_link_waiting_for_the_next_one(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Plan]]")
    await _put(cache, "a", "Was")
    await _put(cache, "a", "Plan")
    await _put(cache, "a", "Plan", archived=True)
    await cache.delete_archived_items(["a"])
    assert await _targets(cache, "note") == set()
    assert await cache.list_all_old_titles() == []
    await _put(cache, "b", "Plan")
    assert await _targets(cache, "note") == {"b"}


async def test_an_item_never_links_to_itself(cache: UnifiedCache) -> None:
    await _put(cache, "a", "Self", "[[Self]]")
    assert await _targets(cache, "a") == set()


async def test_stored_bodies_are_indexed_and_connected_once(cache: UnifiedCache) -> None:
    await _put(cache, "note", "Note", "[[Plan]] [[Twin]] [[Ghost]] `[[Code]]`")
    for item, title in (("a", "**Plan**"), ("b", "Twin"), ("c", "Twin"), ("d", "Code")):
        await _put(cache, item, title)
    async with cache.transaction() as db:
        await db.execute("DELETE FROM item_wikilinks")
        await db.execute("DELETE FROM item_links")
        for _ in range(2):
            await index_stored_wikilinks(db, datetime.now(UTC))
        named = await db.fetch_all("SELECT title FROM item_wikilinks ORDER BY title")
    assert [r["title"] for r in named] == ["Ghost", "Plan", "Twin"]
    assert await _targets(cache, "note") == {"a"}
