"""resolve_or_mint and sync_tags, the steps every provider sync shares."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.providers.kit import resolve_or_mint, sync_tags
from tests.databases import add_trigger, make_cache

# The source each test item is stored under; the helpers write through that source's store.
_SOURCE_OF = {"i1": "github", "g": "github", "t": "todoist"}


@pytest.fixture
async def cache(tmp_path: Path):
    c = make_cache(str(tmp_path / "h.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_resolve_or_mint_reuses_the_id_of_a_known_item(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="known-id", source="github", external_id="a/b#1", title="t")
    assert await resolve_or_mint(cache.get_source_store("github"), "a/b#1") == "known-id"


async def test_resolve_or_mint_mints_a_fresh_id_for_an_unknown_item(cache: UnifiedCache) -> None:
    first = await resolve_or_mint(cache.get_source_store("github"), "a/b#2")
    second = await resolve_or_mint(cache.get_source_store("github"), "a/b#2")
    assert first and second and first != second  # nothing stored yet, so each call mints
    same_number_other_source = await resolve_or_mint(cache.get_source_store("azure"), "a/b#1")
    assert same_number_other_source != "known-id"


async def _tag_names(cache: UnifiedCache, item_id: str) -> set[str]:
    names = {str(t["id"]): str(t["name"]) for t in await cache.list_tag_rows()}
    return {names[t] for t in await cache.get_item_tag_ids(item_id)}


async def test_sync_tags_creates_links_and_is_idempotent(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "  urgent  ", "bug"])
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "urgent"])
    assert {t["name"] for t in await cache.list_tag_rows()} == {"bug", "urgent"}
    assert await _tag_names(cache, "i1") == {"bug", "urgent"}


async def test_sync_tags_ignores_blank_names(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["", "   ", ";"])
    assert {t["name"] for t in await cache.list_tag_rows()} == {";"}


async def test_a_label_removed_upstream_is_unlinked(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "urgent"])
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug"])
    assert await _tag_names(cache, "i1") == {"bug"}
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", [])
    assert await _tag_names(cache, "i1") == set()


async def test_a_tag_the_user_added_survives_a_sync_without_it(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await cache.upsert_tag(id="mine", name="mine")
    await cache.add_item_tag(item_id="i1", tag_id="mine")
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug"])
    assert await _tag_names(cache, "i1") == {"bug", "mine"}


async def test_a_user_tag_the_provider_then_lists_follows_the_provider(
    cache: UnifiedCache,
) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await cache.upsert_tag(id="bug-id", name="bug")
    await cache.add_item_tag(item_id="i1", tag_id="bug-id")
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug"])
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", [])
    assert await _tag_names(cache, "i1") == set()


async def _count_tag_link_writes(cache: UnifiedCache) -> None:
    async with cache.connect() as conn:
        await conn.execute("CREATE TABLE tag_link_writes (op TEXT NOT NULL)")
    for op in ("INSERT", "UPDATE", "DELETE"):
        await add_trigger(
            cache,
            name=f"count_tag_link_{op.lower()}",
            on=f"AFTER {op}",
            table="item_tags",
            run=f"INSERT INTO tag_link_writes (op) VALUES ('{op}')",
        )


async def _tag_link_writes(cache: UnifiedCache) -> list[str]:
    async with cache.connect() as conn, conn.execute("SELECT op FROM tag_link_writes") as cur:
        ops = [str(r[0]) async for r in cur]
    async with cache.connect() as conn:
        await conn.execute("DELETE FROM tag_link_writes")
    return sorted(ops)


async def test_a_sync_of_unchanged_labels_writes_no_tag_link(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await _count_tag_link_writes(cache)
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "urgent", "ui"])
    assert await _tag_link_writes(cache) == ["INSERT", "INSERT", "INSERT"]
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "urgent", "ui"])
    assert await _tag_link_writes(cache) == []
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug", "urgent", "docs"])
    assert await _tag_link_writes(cache) == ["DELETE", "INSERT"]
    assert await _tag_names(cache, "i1") == {"bug", "urgent", "docs"}


async def test_a_user_tag_the_provider_lists_is_taken_over_with_one_write(
    cache: UnifiedCache,
) -> None:
    await cache.upsert_item(id="i1", source="github", external_id="i1", title="t")
    await cache.upsert_tag(id="bug-id", name="bug")
    await cache.add_item_tag(item_id="i1", tag_id="bug-id")
    await _count_tag_link_writes(cache)
    await sync_tags(cache.get_source_store(_SOURCE_OF["i1"]), "i1", ["bug"])
    assert await _tag_link_writes(cache) == ["UPDATE"]


async def test_another_sources_labels_are_not_touched(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="g", source="github", external_id="g", title="t")
    await cache.upsert_item(id="t", source="todoist", external_id="t", title="t")
    await sync_tags(cache.get_source_store(_SOURCE_OF["g"]), "g", ["bug"])
    await sync_tags(cache.get_source_store(_SOURCE_OF["t"]), "t", ["bug"])
    await sync_tags(cache.get_source_store(_SOURCE_OF["g"]), "g", [])
    assert await _tag_names(cache, "t") == {"bug"}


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
    folder = tmp_path / "attachments"
    folder.mkdir()
    c = make_cache(str(tmp_path / "f.db"), attachments_path=folder)
    await c.open()
    await c.migrate()
    try:
        gone = await _item_with_file(c, folder, "a/b#1")
        kept = await _item_with_file(c, folder, "a/b#2")
        store = c.get_source_store("github")
        if removal == "missing_upstream":
            await store.remove_missing_upstream(["a/b#2"])
        else:
            await store.remove_by_external_id(["a/b#1"])
        assert not gone.exists()
        assert kept.exists()
    finally:
        await c.close()


@pytest.mark.parametrize(
    ("identity", "assignees", "expected"),
    [
        ("Octo", ["octo"], True),
        ("me@corp.com", ["x", " ME@Corp.com "], True),
        ("12345", [12345 and "12345"], True),
        ("octo", ["octocat"], False),
        ("octo", [], False),
        ("octo", [None, ""], False),
        ("", [""], False),
        (None, ["octo"], False),
    ],
)
def test_is_assigned_to_me(identity: str | None, assignees: list, expected: bool) -> None:
    from notesmcp.providers.kit import is_assigned_to_me

    assert is_assigned_to_me(identity, assignees) is expected
