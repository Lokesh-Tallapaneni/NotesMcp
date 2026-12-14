"""UnifiedCache queries that the per-backend caches (``PerBackendSqliteCache``) used to own.

Ported from ``tests/adapters/test_sqlite_cache_base.py``, ``test_sqlite_cache_get_project_row.py``
and ``test_atomic_tag_writes.py``: the same behaviours, asserted on the one cache every source
writes into.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError, CycleError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _item(
    cache: UnifiedCache,
    item_id: str,
    *,
    source: str = "github",
    done: bool = False,
    archived: bool = False,
    project_id: str | None = None,
) -> None:
    await cache.upsert_item(
        id=item_id,
        source=source,
        external_id=f"ext-{item_id}",
        title=item_id,
        is_task=True,
        done=done,
        archived=archived,
        project_id=project_id,
    )


async def _ids(cache: UnifiedCache, **filters: object) -> set[str]:
    return {str(r["id"]) for r in await cache.find_item_rows(**filters)}  # type: ignore[arg-type]


async def test_find_item_rows_filters_by_project(cache: UnifiedCache) -> None:
    for pid in ("p1", "p2"):
        await cache.upsert_project(id=pid, source="github", external_id=pid, name=pid)
    await _item(cache, "a", project_id="p1")
    await _item(cache, "b", project_id="p2")
    assert await _ids(cache, project_id="p1") == {"a"}


@pytest.mark.parametrize(("done", "expected"), [(False, {"open1"}), (True, {"done1"})])
async def test_find_item_rows_filters_by_done(
    cache: UnifiedCache, done: bool, expected: set[str]
) -> None:
    await _item(cache, "open1")
    await _item(cache, "done1", done=True)
    assert await _ids(cache, done=done) == expected


async def test_ready_only_hides_an_item_with_an_open_blocker(cache: UnifiedCache) -> None:
    for name in ("blocker", "blocked", "free"):
        await _item(cache, name)
    await cache.add_dependency(blocker_id="blocker", blocked_id="blocked")
    assert await _ids(cache, ready_only=True) == {"blocker", "free"}


async def test_ready_only_shows_the_item_once_its_blocker_is_done(cache: UnifiedCache) -> None:
    await _item(cache, "blocker")
    await _item(cache, "blocked")
    await cache.add_dependency(blocker_id="blocker", blocked_id="blocked")
    await _item(cache, "blocker", done=True)
    assert "blocked" in await _ids(cache, ready_only=True)


async def test_find_item_rows_tag_filter_needs_every_tag(cache: UnifiedCache) -> None:
    for name in ("both", "one", "none"):
        await _item(cache, name)
    t1 = await cache.upsert_tag(id="t1", name="t1")
    t2 = await cache.upsert_tag(id="t2", name="t2")
    await cache.reconcile_provider_tags(item_id="both", tag_ids={t1, t2})
    await cache.reconcile_provider_tags(item_id="one", tag_ids={t1})
    assert await _ids(cache, tag_ids=frozenset({t1, t2})) == {"both"}


@pytest.mark.parametrize(
    ("include_archived", "expected"), [(False, {"live"}), (True, {"live", "dead"})]
)
async def test_find_item_rows_include_archived(
    cache: UnifiedCache, include_archived: bool, expected: set[str]
) -> None:
    await _item(cache, "live")
    await _item(cache, "dead", archived=True)
    assert await _ids(cache, include_archived=include_archived) == expected


@pytest.mark.parametrize("order_by", ["created", "updated", "due", "title"])
async def test_find_item_rows_accepts_every_order(cache: UnifiedCache, order_by: str) -> None:
    await _item(cache, "a")
    rows = await cache.find_item_rows(order_by=order_by)  # type: ignore[arg-type]
    assert [r["id"] for r in rows] == ["a"]


async def test_a_self_dependency_is_a_cycle(cache: UnifiedCache) -> None:
    assert await cache.has_dep_cycle(blocker_id="a", blocked_id="a") is True


@pytest.mark.parametrize(("blocker", "blocked", "cycle"), [("c", "a", True), ("a", "c", False)])
async def test_a_dependency_that_closes_a_chain_is_a_cycle(
    cache: UnifiedCache, blocker: str, blocked: str, cycle: bool
) -> None:
    for name in ("a", "b", "c"):
        await _item(cache, name)
    await cache.add_dependency(blocker_id="a", blocked_id="b")
    await cache.add_dependency(blocker_id="b", blocked_id="c")
    assert await cache.has_dep_cycle(blocker_id=blocker, blocked_id=blocked) is cycle


async def test_add_dependency_refuses_an_edge_that_closes_a_cycle(cache: UnifiedCache) -> None:
    await _item(cache, "a")
    await _item(cache, "b")
    await cache.add_dependency(blocker_id="a", blocked_id="b")
    with pytest.raises(CycleError):
        await cache.add_dependency(blocker_id="b", blocked_id="a")


async def test_blocker_lists_follow_the_edges(cache: UnifiedCache) -> None:
    await _item(cache, "a")
    await _item(cache, "b")
    await cache.add_dependency(blocker_id="a", blocked_id="b")
    assert await cache.list_blockers(item_id="b") == ["a"]
    assert await cache.list_blocked_by(item_id="a") == ["b"]
    await cache.remove_dependency(blocker_id="a", blocked_id="b")
    assert await cache.list_blockers(item_id="b") == []


@pytest.mark.parametrize(("include_archived", "expected"), [(False, 1), (True, 2)])
async def test_count_items_include_archived(
    cache: UnifiedCache, include_archived: bool, expected: int
) -> None:
    await _item(cache, "live")
    await _item(cache, "dead", archived=True)
    assert await cache.count_items(source="github", include_archived=include_archived) == expected


async def test_get_project_row_returns_the_row(cache: UnifiedCache) -> None:
    await cache.upsert_project(id="p1", source="github", external_id="p1", name="p1")
    row = await cache.get_project_row("p1")
    assert row is not None
    assert row["name"] == "p1"


async def test_get_project_row_returns_none_when_missing(cache: UnifiedCache) -> None:
    assert await cache.get_project_row("nope") is None


async def test_get_project_row_includes_an_archived_project(cache: UnifiedCache) -> None:
    await cache.upsert_project(
        id="dead", source="github", external_id="dead", name="dead", archived=True
    )
    row = await cache.get_project_row("dead")
    assert row is not None
    assert row["archived"] == 1


async def test_replacing_provider_tags_swaps_the_set(cache: UnifiedCache) -> None:
    await _item(cache, "i1")
    a = await cache.upsert_tag(id="a", name="a")
    b = await cache.upsert_tag(id="b", name="b")
    await cache.reconcile_provider_tags(item_id="i1", tag_ids={a})
    await cache.reconcile_provider_tags(item_id="i1", tag_ids={b})
    assert set(await cache.get_item_tag_ids("i1")) == {b}


async def test_a_failed_provider_tag_replacement_keeps_the_old_tags(cache: UnifiedCache) -> None:
    await _item(cache, "i1")
    a = await cache.upsert_tag(id="a", name="a")
    b = await cache.upsert_tag(id="b", name="b")
    await cache.reconcile_provider_tags(item_id="i1", tag_ids={a})
    # "b" sorts first and links before the unknown tag fails.
    with pytest.raises(ConflictError):
        await cache.reconcile_provider_tags(item_id="i1", tag_ids={b, "zz-no-such-tag"})
    assert set(await cache.get_item_tag_ids("i1")) == {a}


async def test_schema_versions_are_sorted_ints(cache: UnifiedCache) -> None:
    versions = await cache.list_schema_versions()
    assert versions
    assert all(isinstance(v, int) for v in versions)
    assert versions == sorted(versions)
