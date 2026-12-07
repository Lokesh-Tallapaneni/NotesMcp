"""The item contract the legacy StorageAdapter conformance suite asserted, on AggregatorService.

Ported from ``tests/adapters/_conformance.py`` (``ConformanceTests``) and the item half of
``tests/adapters/test_atomic_tag_writes.py``; the sync half is in ``tests/sources/_conformance.py``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id
from notesmcp.core.models import ItemQuery
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local.source import LocalSource
from tests.providers._context import source_context


@pytest.fixture
async def svc(tmp_path: Path) -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    yield AggregatorService(
        cache=cache,
        sources={"local": LocalSource(source_context(cache, "local"))},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    await cache.close()


async def test_a_created_item_reads_back(svc: AggregatorService) -> None:
    item = await svc.add_item(title="x")
    assert (await svc.get_item(item.id)).item.title == "x"


async def test_reading_a_missing_item_is_not_found(svc: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await svc.get_item(new_item_id())


async def test_creating_a_tag_twice_returns_the_same_tag(svc: AggregatorService) -> None:
    first, created = await svc.create_tag("foo")
    second, created_again = await svc.create_tag("foo")
    assert first.id == second.id
    assert (created, created_again) == (True, False)


async def test_search_finds_title_and_body_but_not_archived(svc: AggregatorService) -> None:
    await svc.add_item(title="apple")
    await svc.add_item(title="t", body="orange juice")
    banana = await svc.add_item(title="banana")
    await svc.archive_item(banana.id)
    assert len(await svc.search("apple")) == 1
    assert len(await svc.search("orange")) == 1
    assert await svc.search("banana") == []


async def test_a_blocked_task_becomes_ready_when_its_blocker_is_done(
    svc: AggregatorService,
) -> None:
    blocker = await svc.add_item(title="blocker", is_task=True)
    blocked = await svc.add_item(title="blocked", is_task=True)
    await svc.add_dependency(ItemId(blocker.id), ItemId(blocked.id))
    ready = {i.id for i in await svc.find_items(ItemQuery(ready_only=True))}
    assert blocked.id not in ready
    await svc.mark_done(ItemId(blocker.id))
    ready = {i.id for i in await svc.find_items(ItemQuery(ready_only=True))}
    assert blocked.id in ready


async def test_a_dependency_needs_both_items_to_exist(svc: AggregatorService) -> None:
    item = await svc.add_item(title="a", is_task=True)
    with pytest.raises(NotFoundError):
        await svc.add_dependency(ItemId(item.id), new_item_id())


async def test_a_failed_create_leaves_no_half_saved_item(svc: AggregatorService) -> None:
    before = await svc._cache.count_items(source="local")
    with pytest.raises(NotFoundError):
        await svc.add_item(title="orphan", project_id=ProjectId("no-such-project"), tags=("t",))
    assert await svc._cache.count_items(source="local") == before
