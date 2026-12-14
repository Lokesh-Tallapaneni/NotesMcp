"""Assignee, label, status and comment writes honour expected_updated_at like every item write."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import StaleWriteError
from notesmcp.core.ids import ItemId
from tests.aggregator.test_remote_writes_extended import (
    _make_svc,
    _seed_local,
    _seed_remote,
    _Source,
)
from tests.databases import make_cache

STALE = datetime(2000, 1, 1, tzinfo=UTC)

Write = Callable[[AggregatorService, datetime], Awaitable[object]]

REMOTE_WRITES: dict[str, Write] = {
    "comment": lambda s, e: s.add_comment(ItemId("R1"), "hi", expected_updated_at=e),
    "assignee": lambda s, e: s.set_assignee(ItemId("R1"), "alice", expected_updated_at=e),
    "status": lambda s, e: s.set_remote_status(ItemId("R1"), "completed", expected_updated_at=e),
    "label-add": lambda s, e: s.add_remote_label(ItemId("R1"), "bug", expected_updated_at=e),
    "label-remove": lambda s, e: s.remove_remote_label(ItemId("R1"), "bug", expected_updated_at=e),
}


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _current(cache: UnifiedCache, item_id: str) -> datetime:
    row = await cache.get_item_row(item_id)
    assert row is not None
    return datetime.fromisoformat(str(row["updated_at"])).astimezone(UTC)


@pytest.mark.parametrize("name", REMOTE_WRITES)
async def test_a_stale_remote_write_changes_nothing(cache: UnifiedCache, name: str) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    before = await cache.get_item_row("R1")
    with pytest.raises(StaleWriteError) as ctx:
        await REMOTE_WRITES[name](svc, STALE)
    assert ctx.value.current_updated_at is not None
    assert gh.calls == []
    assert await cache.get_item_row("R1") == before


@pytest.mark.parametrize("name", REMOTE_WRITES)
async def test_a_fresh_remote_write_goes_through(cache: UnifiedCache, name: str) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await REMOTE_WRITES[name](svc, await _current(cache, "R1"))
    assert len(gh.calls) == 1


async def test_a_stale_local_assignee_is_refused_and_a_fresh_one_applies(
    cache: UnifiedCache,
) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await _seed_local(cache)
    with pytest.raises(StaleWriteError):
        await svc.set_assignee(ItemId("L1"), "bob", expected_updated_at=STALE)
    assert await cache.get_assignees(["L1"]) == {}
    fresh = await _current(cache, "L1")
    await svc.set_assignee(ItemId("L1"), "bob", expected_updated_at=fresh)
    assert await cache.get_assignees(["L1"]) == {"L1": "bob"}


async def test_a_retried_keyed_comment_replays_after_the_item_moved_on(
    cache: UnifiedCache,
) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    seen = await _current(cache, "R1")
    await svc.add_comment(ItemId("R1"), "hi", idempotency_key="k1", expected_updated_at=seen)
    conn = cache._require_conn()
    await conn.execute(
        "UPDATE items SET updated_at = ? WHERE id = 'R1'", ("2099-01-01T00:00:00+00:00",)
    )
    await svc.add_comment(ItemId("R1"), "hi", idempotency_key="k1", expected_updated_at=seen)
    assert len(gh.calls) == 1


async def test_a_stale_first_keyed_comment_is_refused_without_a_provider_call(
    cache: UnifiedCache,
) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    with pytest.raises(StaleWriteError):
        await svc.add_comment(ItemId("R1"), "hi", idempotency_key="k2", expected_updated_at=STALE)
    assert gh.calls == []


REFILED_WRITES: dict[str, Callable[[AggregatorService], Awaitable[object]]] = {
    "comment": lambda s: s.add_comment(ItemId("R1"), "hi"),
    "status": lambda s: s.set_remote_status(ItemId("R1"), "completed"),
    "label-add": lambda s: s.add_remote_label(ItemId("R1"), "bug"),
}


@pytest.mark.parametrize("name", REFILED_WRITES)
async def test_a_write_waiting_on_a_sync_goes_to_where_the_sync_refiled_the_item(
    cache: UnifiedCache, name: str
) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    async with svc._locks["github"]:
        write = asyncio.create_task(REFILED_WRITES[name](svc))
        await asyncio.sleep(0.05)
        # A sync holding the lock refiles the item (a renamed repository).
        await cache._require_conn().execute("UPDATE items SET external_id = '43' WHERE id = 'R1'")
    await write
    assert [call[1]["external_id"] for call in gh.calls] == ["43"]


async def test_a_stale_remote_repeat_changes_nothing(cache: UnifiedCache) -> None:
    todoist = _Source("todoist")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "todoist": todoist})
    await _seed_remote(cache, "todoist")
    with pytest.raises(StaleWriteError):
        await svc.set_remote_repeat(ItemId("R1"), "every day", expected_updated_at=STALE)
    assert todoist.calls == []
