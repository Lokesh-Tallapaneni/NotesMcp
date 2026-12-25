"""The automations repository: channels, automations with their change-log cursor, and runs."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.cache.automations import (
    DISABLE_AFTER_FAILURES,
    NewRun,
    StoredAutomation,
    StoredChannel,
)
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "auto.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _channel(channel_id: str = "ch1") -> StoredChannel:
    return StoredChannel(
        id=channel_id,
        name="Telegram",
        preset="telegram",
        method="POST",
        url="https://api.telegram.org/bot{{ secrets.bot_token }}/sendMessage",
        headers={},
        content_type="application/json",
        body='{"chat_id": "1", "text": {{ message | tojson }}}',
        sign=False,
        secret_names=("bot_token",),
        enabled=True,
        disabled_reason=None,
        consecutive_failures=0,
        last_delivered_at=None,
        created_at=NOW.isoformat(),
        updated_at=NOW.isoformat(),
    )


def _automation(enabled: bool = True, automation_id: str = "a1") -> StoredAutomation:
    return StoredAutomation(
        id=automation_id,
        name="Done to Telegram",
        enabled=enabled,
        events=("item.completed",),
        conditions={},
        message="Done: {{ item.title }}",
        channel_id="ch1",
        per_minute=20,
        cursor=0,
        created_by="you",
        updated_by="you",
        created_at=NOW.isoformat(),
        updated_at=NOW.isoformat(),
    )


async def _change(cache: UnifiedCache, item_id: str = "i1") -> int:
    return await cache.record_item_change(
        item_id=item_id,
        op="mark_done",
        actor_prefix="local",
        actor_label="you",
        request_id=None,
        by_agent=False,
        diff={"done": [False, True]},
    )


async def test_a_new_automation_starts_at_the_end_of_the_change_log(cache: UnifiedCache) -> None:
    last = await _change(cache)
    await cache.automations.save_channel(_channel(), bump=True)
    await cache.automations.save_automation(_automation())
    stored = await cache.automations.get_automation("a1")
    assert stored is not None and stored.cursor == last


async def test_turning_an_automation_on_skips_what_happened_while_it_was_off(
    cache: UnifiedCache,
) -> None:
    await cache.automations.save_channel(_channel(), bump=True)
    await cache.automations.save_automation(_automation(enabled=False))
    off = await cache.automations.get_automation("a1")
    assert off is not None
    later = await _change(cache)
    # Saved again while still off: the cursor stays where it was.
    await cache.automations.save_automation(replace(off, name="Renamed"))
    still_off = await cache.automations.get_automation("a1")
    assert still_off is not None and still_off.cursor == off.cursor
    await cache.automations.save_automation(replace(off, enabled=True))
    on = await cache.automations.get_automation("a1")
    assert on is not None and on.cursor == later


async def test_runs_are_queued_once_with_the_cursor(cache: UnifiedCache) -> None:
    await cache.automations.save_channel(_channel(), bump=True)
    await cache.automations.save_automation(_automation())
    start = (await cache.automations.get_automation("a1")).cursor  # type: ignore[union-attr]
    run = NewRun(delivery_id="d1", event="item.completed", item_id="i1", request="{}")
    store = cache.automations
    assert await store.add_automation_runs(
        "a1", "ch1", read_from=start, read_to=start + 5, runs=[run], at=NOW
    )
    # A second pass that read from the old cursor queues nothing.
    assert not await store.add_automation_runs(
        "a1", "ch1", read_from=start, read_to=start + 5, runs=[run], at=NOW
    )
    assert [r.delivery_id for r in await store.list_runs("a1", limit=10)] == ["d1"]
    assert await store.count_runs_since("a1", NOW - timedelta(minutes=1)) == 1


async def test_only_enabled_automations_and_channels_have_due_runs(cache: UnifiedCache) -> None:
    store = cache.automations
    await store.save_channel(_channel(), bump=True)
    await store.save_automation(_automation())
    start = (await store.get_automation("a1")).cursor  # type: ignore[union-attr]
    run = NewRun(delivery_id="d1", event="item.completed", item_id="i1", request="{}")
    await store.add_automation_runs("a1", "ch1", read_from=start, read_to=start, runs=[run], at=NOW)
    assert [r.delivery_id for r in await store.list_due_runs(NOW, limit=5)] == ["d1"]
    await store.set_channel_enabled("ch1", False, at=NOW)
    assert await store.list_due_runs(NOW, limit=5) == []
    assert not await store.has_enabled_automation()


async def test_a_channel_turns_off_after_failures_in_a_row(cache: UnifiedCache) -> None:
    store = cache.automations
    await store.save_channel(_channel(), bump=True)
    await store.save_automation(_automation())
    start = (await store.get_automation("a1")).cursor  # type: ignore[union-attr]
    runs = [
        NewRun(delivery_id=f"d{n}", event="item.completed", item_id="i1", request="{}")
        for n in range(DISABLE_AFTER_FAILURES)
    ]
    await store.add_automation_runs("a1", "ch1", read_from=start, read_to=start, runs=runs, at=NOW)
    turned_off = []
    for run in await store.list_due_runs(NOW, limit=50):
        turned_off.append(
            await store.record_run(
                run, code=500, excerpt="", duration_ms=1, at=NOW, retry_at=None, failure="HTTP 500"
            )
        )
    assert turned_off == [False] * (DISABLE_AFTER_FAILURES - 1) + [True]
    channel = await store.get_channel("ch1")
    assert channel is not None and not channel.enabled and channel.disabled_reason == "HTTP 500"


async def test_the_change_log_keeps_what_an_enabled_automation_has_not_read(
    cache: UnifiedCache,
) -> None:
    await cache.automations.save_channel(_channel(), bump=True)
    await cache.automations.save_automation(_automation())
    kept = await _change(cache)
    await cache.prune_change_log(now=datetime.now(UTC) + timedelta(days=200))
    rows = await cache.list_changes_after(kept - 1, limit=5)
    assert [r["id"] for r in rows] == [kept]
    automation = await cache.automations.get_automation("a1")
    assert automation is not None
    await cache.automations.save_automation(replace(automation, enabled=False))
    await cache.prune_change_log(now=datetime.now(UTC) + timedelta(days=200))
    assert await cache.list_changes_after(kept - 1, limit=5) == []


async def test_old_sent_runs_are_pruned(cache: UnifiedCache) -> None:
    store = cache.automations
    await store.save_channel(_channel(), bump=True)
    await store.save_automation(_automation())
    start = (await store.get_automation("a1")).cursor  # type: ignore[union-attr]
    run = NewRun(delivery_id="d1", event="item.completed", item_id="i1", request="{}")
    await store.add_automation_runs("a1", "ch1", read_from=start, read_to=start, runs=[run], at=NOW)
    (due,) = await store.list_due_runs(NOW, limit=5)
    await store.record_run(due, code=200, excerpt="ok", duration_ms=3, at=NOW, retry_at=None,
                           failure=None)  # fmt: skip
    await store.prune_automation_runs(NOW + timedelta(days=8))
    assert await store.list_runs("a1", limit=5) == []
