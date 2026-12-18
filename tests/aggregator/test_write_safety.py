"""Write safety: a remote write that the cache cannot mirror, re-reads under the lock, races."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.security.scope import Actor, acting_as
from tests.aggregator.test_remote_writes_extended import (
    _make_svc,
    _seed_remote,
    _Source,
)
from tests.databases import make_cache


class _BodySource(_Source):
    async def set_body(self, *, external_id, external_url, body) -> None:  # type: ignore[no-untyped-def]
        self.calls.append(("set_body", {"external_id": external_id, "body": body}))


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_cache_write_failing_after_a_remote_write_is_logged_and_heals(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = _BodySource("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    synced: list[str] = []
    monkeypatch.setattr(svc._sync, "spawn_on_access_sync", synced.append)

    async def _boom(**_kwargs: Any) -> None:
        raise RuntimeError("cache write failed")

    monkeypatch.setattr(cache, "upsert_item", _boom)
    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(RuntimeError, match="cache write failed"),
    ):
        await svc.set_body("R1", "new body")  # type: ignore[arg-type]
    assert gh.calls == [("set_body", {"external_id": "42", "body": "new body"})]
    drift = [r for r in caplog.records if r.getMessage() == "tag_mirror_drift"]
    assert drift and drift[0].__dict__["op"] == "set_body", caplog.records
    assert synced == ["github"]


class _RepeatSource(_Source):
    async def set_repeat(self, *, external_id, external_url, phrase) -> None:  # type: ignore[no-untyped-def]
        self.calls.append(("set_repeat", {"external_id": external_id, "phrase": phrase}))


async def test_set_remote_repeat_keeps_a_change_made_while_it_waited_for_the_lock(
    cache: UnifiedCache,
) -> None:
    todoist = _RepeatSource("todoist")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "todoist": todoist})
    await _seed_remote(cache, source="todoist")
    lock = svc._writes._locks["todoist"]
    await lock.acquire()
    task = asyncio.create_task(svc.set_remote_repeat("R1", "every day"))  # type: ignore[arg-type]
    while not lock._waiters:  # the write has read the row and now waits for the lock
        await asyncio.sleep(0)
    row = await cache.get_item_row("R1")
    assert row is not None
    await cache.upsert_item(**{**_upsert_args(row), "title": "renamed by sync"})
    lock.release()
    await task
    after = await cache.get_item_row("R1")
    assert after is not None and after["title"] == "renamed by sync"
    assert json.loads(after["raw_payload"])["due"]["string"] == "every day"


async def test_two_concurrent_reparents_cannot_create_a_cycle(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    for item_id in ("A", "B"):
        await cache.upsert_item(id=item_id, source="local", external_id=None, title=item_id)
    write_parent = cache.set_item_parent

    async def slow_write(**kwargs: Any) -> None:
        await asyncio.sleep(0.05)  # both checks would finish before either write lands
        await write_parent(**kwargs)

    monkeypatch.setattr(cache, "set_item_parent", slow_write)
    results = await asyncio.gather(
        svc.set_parent("A", "B"),  # type: ignore[arg-type]
        svc.set_parent("B", "A"),  # type: ignore[arg-type]
        return_exceptions=True,
    )
    assert sum(isinstance(r, ValidationError) for r in results) == 1, results
    a, b = await cache.get_item_row("A"), await cache.get_item_row("B")
    assert a is not None and b is not None
    assert not (a["parent_item_id"] == "B" and b["parent_item_id"] == "A")


async def test_a_deep_cycle_is_refused(cache: UnifiedCache) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    for item_id in ("A", "B", "C", "D"):
        await cache.upsert_item(id=item_id, source="local", external_id=None, title=item_id)
    await svc.set_parent("B", "A")  # type: ignore[arg-type]
    await svc.set_parent("C", "B")  # type: ignore[arg-type]
    await svc.set_parent("D", "C")  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="cycle"):
        await svc.set_parent("A", "D")  # type: ignore[arg-type]
    await svc.set_parent("A", None)  # type: ignore[arg-type]
    await svc.set_parent("D", "B")  # type: ignore[arg-type]


async def _rename_behind_the_lock(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    await conn.execute("UPDATE items SET title = 'renamed elsewhere' WHERE id = 'L1'")


async def _logged_diff(cache: UnifiedCache) -> dict[str, Any]:
    changes = await cache.list_changes(item_id="L1")
    assert len(changes) == 1, changes
    return dict(json.loads(changes[0]["diff"]))


@pytest.mark.parametrize("hook", ["_read_back", "_guard_row"])
async def test_the_change_log_diff_holds_only_this_write(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch, hook: str
) -> None:
    """A write by someone else just before the lock or just after it must not enter the diff."""
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await cache.upsert_item(id="L1", source="local", external_id=None, title="t", is_task=True)
    original = getattr(svc._writes, hook)

    async def interleaved(*args: Any, **kwargs: Any) -> Any:
        await _rename_behind_the_lock(cache)
        return await original(*args, **kwargs)

    monkeypatch.setattr(svc._writes, hook, interleaved)
    with acting_as(Actor(prefix="nmk_agent", label="agent", scope="write")):
        await svc.set_due("L1", datetime(2030, 1, 1, tzinfo=UTC))  # type: ignore[arg-type]
    assert set(await _logged_diff(cache)) == {"due_at"}


def _upsert_args(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "source": row["source"],
        "external_id": row["external_id"],
        "external_url": row["external_url"],
        "title": row["title"],
        "is_task": bool(row["is_task"]),
    }
