"""A fenced copy of the cache answers only for rows inside the fence's projects."""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.fence import Fence
from notesmcp.core.models import LinkType
from tests.databases import make_cache

FENCE = Fence(roots=(("pa", "write"),), read=frozenset({"pa"}), write=frozenset({"pa"}))

# Methods that read items for sync, purge or integrity work, never on a caller's behalf.
SYNC_ONLY_SITES = {
    "_catalog.count_synced_items_with_tag",
    "_catalog.reconcile_provider_tags",
    "_changes.record_refusal",
    "_catalog.restore_tag",  # an undone tag change, on the items its log entry names
    "_purge.delete_archived_items",
    "_purge._remove_item",
    "_purge.list_archived_local_ids",
    "_purge.remove_items_missing_upstream",
    "_purge.remove_source_items",
    "_purge.remove_items_by_external_id",
    "_purge.remove_orphan_placeholders",
    "_relationships.is_self_or_ancestor",
    "_search.get_fts_status",
    "_types.search_filters_sql",
    "unified._index_cached_mentions",
    "unified.verify_write_path",
    "unified.get_item_by_external",
    "unified.get_items_by_external_ids",
}


@pytest.fixture
async def cache(tmp_path: pathlib.Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    for pid in ("pa", "pb"):
        await c.upsert_project(id=pid, source="local", external_id=None, name=pid.upper())
    for iid, project in (("a1", "pa"), ("a2", "pa"), ("b1", "pb"), ("inbox", None)):
        await c.upsert_item(
            id=iid,
            source="local",
            external_id=None,
            title=f"shared word {iid}",
            body="shared word",
            is_task=True,
            project_id=project,
        )
    yield c
    await c.close()


async def test_fenced_lists_hide_outside_rows(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert {r["id"] for r in await fenced.find_item_rows()} == {"a1", "a2"}
    assert [p["id"] for p in await fenced.list_project_rows()] == ["pa"]
    assert await fenced.count_item_rows() == 2
    assert await cache.count_item_rows() == 4


async def test_fenced_get_item_row_returns_none_outside(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert (await fenced.get_item_row("a1")) is not None
    assert await fenced.get_item_row("b1") is None
    assert await fenced.get_project_row("pb") is None
    assert [r["id"] for r in await fenced.get_item_rows_by_ids(["a1", "b1"])] == ["a1"]


async def test_inbox_items_outside_every_fence(cache: UnifiedCache) -> None:
    assert await cache.get_fenced_copy(FENCE).get_item_row("inbox") is None
    empty = Fence(roots=(), read=frozenset(), write=frozenset())
    assert await cache.get_fenced_copy(empty).find_item_rows() == []


async def test_links_to_outside_items_are_left_out(cache: UnifiedCache) -> None:
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="a1", to_item_id="b1", link_type=LinkType.RELATED_TO, now=now)
    await cache.add_link(from_item_id="a1", to_item_id="a2", link_type=LinkType.RELATED_TO, now=now)
    outgoing = await cache.get_fenced_copy(FENCE).list_links_from("a1")
    assert [r["to_item_id"] for r in outgoing] == ["a2"]


async def test_fenced_record_reads_follow_type_project(cache: UnifiedCache) -> None:
    kinds = {}
    for project in ("pa", "pb"):
        kinds[project] = await cache.create_record_type(
            project_id=project,
            name="Kind",
            purpose="p",
            schema_json=json.dumps({"name": "Kind"}),
            summary_fields=["name"],
            key_fields=["name"],
            mode="enforce",
            author="tester",
        )
    outside = await cache.insert_record(
        type_id=kinds["pb"]["id"],
        project_id="pb",
        data_json="{}",
        key_norm=None,
        author="tester",
        validated_version=1,
    )
    fenced = cache.get_fenced_copy(FENCE)
    assert await fenced.get_record_type(kinds["pb"]["id"]) is None
    assert await fenced.get_record(outside["id"]) is None
    assert await fenced.list_record_types("pb") == []
    assert await fenced.list_record_type_projects() == ["pa"]


async def test_search_hits_stay_inside_fence(cache: UnifiedCache) -> None:
    hits = await cache.get_fenced_copy(FENCE).search_item_rows("shared")
    assert {r["id"] for r in hits} == {"a1", "a2"}


async def test_fenced_copy_is_reused_and_shares_writes(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert cache.get_fenced_copy(FENCE) is fenced
    await cache.upsert_item(
        id="a3", source="local", external_id=None, title="late", project_id="pa"
    )
    assert (await fenced.get_item_row("a3")) is not None


def test_every_items_query_is_fenced_or_listed() -> None:
    unfenced = set()
    for path in sorted(pathlib.Path("src/notesmcp/cache").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            body = ast.get_source_segment(source, node) or ""
            is_write = any(
                isinstance(d, ast.Name) and d.id == "writes" for d in node.decorator_list
            )
            if re.search(r"\b(FROM|JOIN)\s+items\b", body) and "fence" not in body and not is_write:
                unfenced.add(f"{path.stem}.{node.name}")
    assert unfenced == SYNC_ONLY_SITES
