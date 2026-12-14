"""A wake-up is never lost between a waiter's inbox read and its wait."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.messaging import recv, register, send
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "agents.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def test_a_wake_before_the_wait_starts_is_not_lost() -> None:
    registry = WakeRegistry()
    async with registry.waiting("alice") as wakeup:
        registry.wake("alice")  # lands while the waiter is still reading its inbox
        await asyncio.wait_for(wakeup.wait(), timeout=0.5)


async def test_each_wake_is_used_once() -> None:
    registry = WakeRegistry()
    async with registry.waiting("alice") as wakeup:
        registry.wake("alice")
        await asyncio.wait_for(wakeup.wait(), timeout=0.5)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(wakeup.wait(), timeout=0.1)


async def test_a_wake_for_someone_else_does_not_count() -> None:
    registry = WakeRegistry()
    async with registry.waiting("alice") as wakeup:
        registry.wake("bob")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(wakeup.wait(), timeout=0.1)


async def test_recv_sees_a_message_sent_while_it_was_reading(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register(cache, prefix="a", display_name="A")
    await register(cache, prefix="b", display_name="B")
    real = messaging._select_inbox
    reads = 0

    async def racing_read(*args: object, **kwargs: object) -> object:
        nonlocal reads
        reads += 1
        rows = await real(*args, **kwargs)  # type: ignore[arg-type]
        if reads == 2:  # the read inside the wait loop just missed it; the send lands now
            await send(cache, wake, from_prefix="a", to_prefix="b", body="hi")
        return rows

    monkeypatch.setattr(messaging, "_select_inbox", racing_read)
    loop = asyncio.get_running_loop()
    started = loop.time()
    got = await recv(cache, wake, recipient_prefix="b", wait_secs=10)
    assert [m.body for m in got] == ["hi"]
    assert loop.time() - started < 1.0
