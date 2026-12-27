"""The record event log: nothing is lost to the History cap or a delete before it is read."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.automations import NewRun
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.fence import Fence
from notesmcp.core.limits import MAX_RECORD_CHANGES
from tests.cache.test_automations_store import NOW, _automation, _channel
from tests.databases import make_cache

LATER = datetime.now(UTC) + timedelta(days=200)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "events.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _record(cache: UnifiedCache, project: str = "p1", stage: str = "New") -> str:
    kind = await cache.records.create_record_type(
        project_id=project, name=f"Deal {project}", purpose="", schema_json="{}",
        summary_fields=[], key_fields=[], mode="report", author="t",
    )  # fmt: skip
    made = await cache.records.insert_record(
        type_id=kind["id"], project_id=project, data_json=json.dumps({"stage": stage}),
        key_norm=None, author="t", validated_version=1,
    )  # fmt: skip
    await _log(cache, made["id"], "create", {"stage": [None, stage]})
    return str(made["id"])


async def _log(cache: UnifiedCache, record_id: str, op: str, diff: Any = None) -> None:
    await cache.records.add_record_change(
        record_id, op, actor="web", actor_kind="person", diff=diff
    )


async def _delete(cache: UnifiedCache, record_id: str) -> None:
    await cache.records.add_record_deletion(record_id, actor="web", actor_kind="person")
    await cache.records.delete_record(record_id)
    await cache.records.clear_deleted_record_events(record_id)


async def _webhook(cache: UnifiedCache, events: list[str]) -> None:
    await cache.add_webhook(webhook_id="w1", url="https://x", events=events, project_id=None,
                            at=NOW)  # fmt: skip


async def _all(cache: UnifiedCache) -> list[dict[str, Any]]:
    return await cache.records.list_record_events_after(0, limit=5000)


async def test_a_busy_record_loses_history_but_no_event(cache: UnifiedCache) -> None:
    rid = await _record(cache)
    for n in range(MAX_RECORD_CHANGES + 5):
        await _log(cache, rid, "update", {"n": [n, n + 1]})
    history = await cache.records.list_record_changes(rid, limit=500)
    assert len(history) == MAX_RECORD_CHANGES
    assert len(await _all(cache)) == MAX_RECORD_CHANGES + 6


async def test_a_deleted_record_keeps_its_values_until_its_reader_has_passed(
    cache: UnifiedCache,
) -> None:
    await _webhook(cache, ["record.deleted"])
    rid = await _record(cache, stage="Won")
    await _delete(cache, rid)
    await cache.records.prune_record_events(LATER)
    rows = await _all(cache)
    assert [r["op"] for r in rows] == ["create", "delete"]
    assert all(r["data"] == {"stage": "Won"} and r["archived"] is None for r in rows)
    hook = await cache.get_webhook("w1")
    assert hook is not None
    assert await cache.add_webhook_attempts(
        "w1", read_from=hook.cursor, read_to=hook.cursor, attempts=[], at=NOW,
        records=(hook.record_cursor, rows[-1]["id"]),
    )  # fmt: skip
    await cache.records.clear_deleted_record_events()
    assert [(r["op"], r["data"], r["diff"]) for r in await _all(cache)] == [
        ("create", None, None),
        ("delete", None, None),
    ]
    await cache.records.prune_record_events(LATER)
    assert await _all(cache) == []


async def test_a_delete_nobody_waits_for_erases_its_values_at_once(cache: UnifiedCache) -> None:
    # A reader of item events only does not hold record values back.
    await _webhook(cache, ["item.created"])
    await _delete(cache, await _record(cache, stage="Secret"))
    async with cache._db.query("SELECT diff_json, data_json FROM record_events") as cur:
        assert [tuple(r) async for r in cur] == [(None, None), (None, None)]


async def test_two_passes_over_records_alone_queue_once(cache: UnifiedCache) -> None:
    await _webhook(cache, ["record.created"])
    await _record(cache)
    hook = await cache.get_webhook("w1")
    assert hook is not None
    one = {"read_from": hook.cursor, "read_to": hook.cursor, "at": NOW,
           "records": (hook.record_cursor, hook.record_cursor + 1)}  # fmt: skip
    moved = [await cache.add_webhook_attempts("w1", attempts=[(f"d{n}", "record.created", "{}")],
                                              **one) for n in range(2)]  # type: ignore[arg-type]  # fmt: skip
    assert moved == [True, False]
    assert len(await cache.list_webhook_attempts("w1", limit=9)) == 1


async def test_an_automation_starts_at_the_end_when_turned_on_or_first_given_record_events(
    cache: UnifiedCache,
) -> None:
    from dataclasses import replace

    store = cache.automations
    await store.save_channel(_channel(), bump=True)
    items_only = _automation()
    await store.save_automation(items_only)
    await _record(cache)
    end = (await _all(cache))[-1]["id"]
    await store.save_automation(replace(items_only, events=("record.created",)))
    first = await store.get_automation("a1")
    assert first is not None and first.record_cursor == end
    await store.set_automation_enabled("a1", False, seen=None, by="you", at="t1")
    await _record(cache, "p2")
    await store.set_automation_enabled("a1", True, seen=None, by="you", at="t2")
    again = await store.get_automation("a1")
    assert again is not None and again.record_cursor == end + 1


async def test_a_deleted_records_values_leave_its_runs_once_they_are_finished(
    cache: UnifiedCache,
) -> None:
    store = cache.automations
    await store.save_channel(_channel(), bump=True)
    await store.save_automation(_automation())
    rid = await _record(cache)
    at = (await store.get_automation("a1")).cursor  # type: ignore[union-attr]
    runs = [NewRun(f"d{n}", "record.updated", None, '{"body": "Won"}', record_id=rid)
            for n in range(2)]  # fmt: skip
    assert await store.add_automation_runs("a1", "ch1", read_from=at, read_to=at, runs=runs, at=NOW)
    first, waiting = await store.list_due_runs(NOW, limit=5)

    async def sent(run: Any) -> None:
        await store.record_run(run, code=200, excerpt="Won", duration_ms=1, at=NOW, retry_at=None,
                               failure=None)  # fmt: skip

    async def shown() -> dict[int, tuple[str, str | None]]:
        return {r.id: (r.request, r.response_excerpt) for r in await store.list_runs("a1", limit=5)}

    await sent(first)
    assert (await shown())[first.id] == ('{"body": "Won"}', "Won")
    await _delete(cache, rid)
    # The finished one is erased, not removed: it counts toward the messages a minute.
    assert await shown() == {first.id: ("{}", None), waiting.id: ('{"body": "Won"}', None)}
    assert await store.count_runs_since("a1", NOW - timedelta(minutes=1)) == 2
    await sent(waiting)
    assert (await shown())[waiting.id] == ("{}", None)


async def test_a_preview_reads_no_values_of_a_deleted_record_a_reader_still_holds(
    cache: UnifiedCache,
) -> None:
    await _webhook(cache, ["record.deleted"])
    await _delete(cache, await _record(cache, stage="Won"))
    assert all(r["data"] == {"stage": "Won"} for r in await _all(cache))
    recent = await cache.records.list_record_events(since=NOW - timedelta(days=9), limit=50)
    assert [(r["op"], r["data"], r["diff"]) for r in recent] == [
        ("delete", None, None),
        ("create", None, None),
    ]


@pytest.mark.sqlite_only(reason="reads SQLite's query plan; the parity test compares the indexes")
async def test_the_lookup_of_a_deletion_reads_an_index_of_deletions(cache: UnifiedCache) -> None:
    from notesmcp.cache._record_events import _READ

    plan = await cache._db.fetch_all(f"EXPLAIN QUERY PLAN {_READ} WHERE e.id > 0")
    assert any("idx_record_events_deleted" in str(r["detail"]) for r in plan)


async def test_a_fenced_reader_sees_only_its_projects_records(cache: UnifiedCache) -> None:
    await _record(cache, "p1")
    outside = await _record(cache, "p2")
    await _delete(cache, outside)
    fence = Fence(roots=(("p1", "read"),), read=frozenset({"p1"}), write=frozenset())
    fenced = cache.get_fenced_copy(fence).records
    assert {r["project_id"] for r in await fenced.list_record_events_after(0, limit=50)} == {"p1"}
    recent = await fenced.list_record_events(since=NOW - timedelta(days=9), limit=50)
    assert {r["project_id"] for r in recent} <= {"p1"}
    assert await fenced.count_record_events_after(0) == 1
    assert {t["project_id"] for t in await fenced.list_active_record_types()} == {"p1"}
