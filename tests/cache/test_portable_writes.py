"""Writes that once leaned on SQLite's ``OR IGNORE`` / ``OR REPLACE`` keep their meaning (WP9)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache._project_people import StoredPerson
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _remote_keys(cache: UnifiedCache) -> set[tuple[str, str, str]]:
    async with cache._require_conn().execute(
        "SELECT source, remote_key, item_id FROM item_remote_keys"
    ) as cur:
        return {(str(r[0]), str(r[1]), str(r[2])) async for r in cur}


async def test_a_new_remote_key_replaces_the_items_old_key(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="a", source="github", external_id="o/r#1", title="a")
    await cache.set_remote_key(source="github", item_id="a", remote_key="N1")
    await cache.set_remote_key(source="github", item_id="a", remote_key="N2")
    assert await _remote_keys(cache) == {("github", "N2", "a")}


async def test_a_remote_key_moves_to_the_item_that_now_holds_it(cache: UnifiedCache) -> None:
    for item_id in ("a", "b"):
        await cache.upsert_item(id=item_id, source="github", external_id=item_id, title=item_id)
    await cache.set_remote_key(source="github", item_id="a", remote_key="N1")
    await cache.set_remote_key(source="github", item_id="b", remote_key="N1")
    assert await _remote_keys(cache) == {("github", "N1", "b")}


async def test_merging_tags_keeps_one_row_for_an_item_with_both(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="a", source="local", external_id="a", title="a")
    await cache.upsert_item(id="b", source="local", external_id="b", title="b")
    src = await cache.upsert_tag(id="t1", name="old")
    dst = await cache.upsert_tag(id="t2", name="new")
    await cache.add_item_tag(item_id="a", tag_id=src)
    await cache.add_item_tag(item_id="a", tag_id=dst)
    await cache.add_item_tag(item_id="b", tag_id=src)
    await cache.merge_tag(src, dst)
    async with cache._require_conn().execute("SELECT item_id, tag_id FROM item_tags") as cur:
        rows = sorted([(str(r[0]), str(r[1])) async for r in cur])
    assert rows == [("a", dst), ("b", dst)]


async def test_a_source_person_overwrites_a_local_one_with_the_same_id(
    cache: UnifiedCache,
) -> None:
    await cache.add_local_person("p", "ann")
    await cache.replace_source_people(
        "p", [StoredPerson("ann", "Ann Lee", "ann@x", "42", "source")]
    )
    assert await cache.list_project_people("p") == [
        StoredPerson("ann", "Ann Lee", "ann@x", "42", "source")
    ]


async def test_a_view_name_taken_in_another_case_is_refused(cache: UnifiedCache) -> None:
    assert await cache.save_view("tasks", "Mine", {}) is not None
    assert await cache.save_view("tasks", "MINE", {}) is None
    assert await cache.save_view("notes", "mine", {}) is not None


async def test_ensure_app_setting_keeps_the_first_value(cache: UnifiedCache) -> None:
    assert await cache.ensure_app_setting("k", "one") == "one"
    assert await cache.ensure_app_setting("k", "two") == "one"


async def test_a_repeated_dependency_is_reported_as_not_new(cache: UnifiedCache) -> None:
    for item_id in ("a", "b"):
        await cache.upsert_item(id=item_id, source="local", external_id=item_id, title=item_id)
    assert await cache.add_dependency(blocker_id="a", blocked_id="b") is True
    assert await cache.add_dependency(blocker_id="a", blocked_id="b") is False


async def test_pinning_twice_keeps_one_pin(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="a", source="local", external_id="a", title="a")
    await cache.pin_item("a")
    await cache.pin_item("a")
    assert await cache.list_pinned_ids() == ["a"]
