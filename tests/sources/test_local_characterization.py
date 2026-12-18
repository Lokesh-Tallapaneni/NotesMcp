"""Behaviour the legacy SQLiteAdapter tests asserted, checked on the local source path.

Local items, projects, tags and dependencies now live in UnifiedCache and are written through
AggregatorService; these tests pin the contract the deleted single-backend adapter carried.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import ItemQuery
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local.source import LocalSource
from tests.databases import SQLITE_PRAGMA, make_cache
from tests.providers._context import source_context


@pytest.fixture
async def svc(tmp_path: Any) -> AsyncIterator[AggregatorService]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    yield AggregatorService(
        cache=cache,
        sources={"local": LocalSource(source_context(cache, "local"))},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    await cache.close()


@SQLITE_PRAGMA
async def test_unified_cache_runs_in_wal_mode_with_foreign_keys(svc: AggregatorService) -> None:
    conn = svc._cache._require_conn()
    async with conn.execute("PRAGMA journal_mode") as cur:
        journal = await cur.fetchone()
    async with conn.execute("PRAGMA foreign_keys") as cur:
        foreign_keys = await cur.fetchone()
    assert journal is not None and str(journal[0]).lower() == "wal"
    assert foreign_keys is not None and foreign_keys[0] == 1


async def test_an_added_item_reads_back_with_its_fields(svc: AggregatorService) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    added = await svc.add_item(title="hello", body="world", is_task=True, due_at=due)
    item = (await svc.get_item(added.id)).item
    assert (item.title, item.body, item.is_task, item.due_at) == ("hello", "world", True, due)
    assert item.source == "local"


async def test_get_item_of_an_unknown_id_is_not_found(svc: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await svc.get_item(ItemId(new_item_id()))


async def test_an_archived_item_is_kept_but_flagged(svc: AggregatorService) -> None:
    added = await svc.add_item(title="t")
    await svc.archive_item(added.id)
    assert (await svc.get_item(added.id)).item.archived is True


async def test_search_leaves_out_archived_items(svc: AggregatorService) -> None:
    kept = await svc.add_item(title="visible needle")
    gone = await svc.add_item(title="hidden needle")
    await svc.archive_item(gone.id)
    assert [i.id for i in await svc.search("needle")] == [kept.id]


async def test_a_created_project_reads_back(svc: AggregatorService) -> None:
    project = await svc.create_project("Work")
    fetched = await svc.get_project(project.id)
    assert (fetched.id, fetched.name, fetched.parent_id) == (project.id, "Work", None)


async def test_get_project_of_an_unknown_id_is_not_found(svc: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await svc.get_project(ProjectId(new_project_id()))


async def test_a_project_under_an_unknown_parent_is_not_found(svc: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await svc.create_project("Child", ProjectId(new_project_id()))


async def test_list_projects_hides_archived_unless_asked(svc: AggregatorService) -> None:
    live = await svc.create_project("A")
    old = await svc.create_project("B")
    await svc.archive_project(old.id)
    assert [p.id for p in await svc.list_projects()] == [live.id]
    assert {p.id for p in await svc.list_projects(include_archived=True)} == {live.id, old.id}


@pytest.mark.parametrize("depth", [1, 2])
async def test_moving_a_project_under_its_own_descendant_is_refused(
    svc: AggregatorService, depth: int
) -> None:
    root = await svc.create_project("P0")
    parent = root
    for level in range(depth):
        parent = await svc.create_project(f"P{level + 1}", parent.id)
    with pytest.raises(ValidationError):
        await svc.update_project(root.id, parent_id=parent.id)


async def test_creating_a_tag_twice_returns_the_same_tag(svc: AggregatorService) -> None:
    first, created = await svc.create_tag("work")
    second, created_again = await svc.create_tag("work")
    assert first.id == second.id
    assert (created, created_again) == (True, False)
    assert [t.name for t in await svc.list_tags()] == ["work"]


async def test_list_tags_is_sorted_by_name(svc: AggregatorService) -> None:
    await svc.create_tag("zebra")
    await svc.create_tag("apple")
    assert [t.name for t in await svc.list_tags()] == ["apple", "zebra"]


async def test_an_item_view_lists_its_blockers_and_what_it_blocks(
    svc: AggregatorService,
) -> None:
    a = await svc.add_item(title="a", is_task=True)
    b = await svc.add_item(title="b", is_task=True)
    c = await svc.add_item(title="c", is_task=True)
    await svc.add_dependency(a.id, b.id)
    await svc.add_dependency(a.id, c.id)
    holds_up = (await svc.item_relationships(a.id)).holds_up
    assert sorted(node.id for node in holds_up) == sorted([b.id, c.id])
    assert (await svc.get_item(b.id)).blockers == (a.id,)


async def test_a_removed_dependency_no_longer_blocks(svc: AggregatorService) -> None:
    a = await svc.add_item(title="a", is_task=True)
    b = await svc.add_item(title="b", is_task=True)
    await svc.add_dependency(a.id, b.id)
    await svc.remove_dependency(a.id, b.id)
    assert (await svc.get_item(b.id)).blockers == ()


@pytest.mark.parametrize("missing_side", ["blocker", "blocked"])
async def test_a_dependency_on_an_unknown_item_is_not_found(
    svc: AggregatorService, missing_side: str
) -> None:
    real = (await svc.add_item(title="real", is_task=True)).id
    ghost = ItemId(new_item_id())
    blocker, blocked = (ghost, real) if missing_side == "blocker" else (real, ghost)
    with pytest.raises(NotFoundError):
        await svc.add_dependency(blocker, blocked)


async def test_a_blocked_task_becomes_ready_when_its_blocker_is_done(
    svc: AggregatorService,
) -> None:
    blocker = await svc.add_item(title="blocker", is_task=True)
    blocked = await svc.add_item(title="blocked", is_task=True)
    await svc.add_dependency(blocker.id, blocked.id)
    before = {i.id for i in await svc.find_items(ItemQuery(ready_only=True))}
    await svc.mark_done(blocker.id)
    after = {i.id for i in await svc.find_items(ItemQuery(ready_only=True))}
    assert (blocker.id in before, blocked.id in before) == (True, False)
    assert blocked.id in after
