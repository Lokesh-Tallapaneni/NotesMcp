"""drain_messages leases what it returns: the next drain acks it, a client that never comes back
gets it again, and ack_through acks exactly what the client handled."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.messaging import drain_inbox, recv, register, send
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotFoundError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "agents.db"))
    await c.open()
    await c.migrate()
    for prefix in ("a", "b"):
        await register(c, prefix=prefix, display_name=prefix.upper())
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _send(cache: UnifiedCache, wake: WakeRegistry, body: str) -> str:
    return (await send(cache, wake, from_prefix="a", to_prefix="b", body=body)).id


async def _unread(cache: UnifiedCache, wake: WakeRegistry) -> list[str]:
    return [m.body for m in await recv(cache, wake, recipient_prefix="b")]


async def test_a_drained_message_comes_back_when_the_client_never_returns(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _send(cache, wake, "hi")
    monkeypatch.setattr(messaging, "DRAIN_LEASE", timedelta(seconds=-1))  # runs out at once
    assert [m.body for m in await drain_inbox(cache, prefix="b")] == ["hi"]
    assert [m.body for m in await drain_inbox(cache, prefix="b")] == ["hi"]


async def test_a_leased_message_is_not_handed_out_twice_meanwhile(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _send(cache, wake, "hi")
    await drain_inbox(cache, prefix="b", ack_through=None)
    second = await _send(cache, wake, "again")
    got = await drain_inbox(cache, prefix="b")
    assert [m.id for m in got] == [second]


async def test_the_next_drain_acks_what_the_last_one_returned(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _send(cache, wake, "one")
    await drain_inbox(cache, prefix="b")
    assert await _unread(cache, wake) == ["one"]  # leased, not yet read
    await drain_inbox(cache, prefix="b")
    assert await _unread(cache, wake) == []


async def test_ack_through_acks_what_was_handled_and_hands_back_the_rest(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    first = await _send(cache, wake, "one")
    await _send(cache, wake, "two")
    assert len(await drain_inbox(cache, prefix="b")) == 2
    # The answer to that drain was lost after "one": the client says so, and gets "two" again.
    again = await drain_inbox(cache, prefix="b", ack_through=first)
    assert [m.body for m in again] == ["two"]
    assert await _unread(cache, wake) == ["two"]


async def test_ack_through_must_name_a_message_to_the_caller(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    theirs = (await send(cache, wake, from_prefix="b", to_prefix="a", body="x")).id
    with pytest.raises(NotFoundError):
        await drain_inbox(cache, prefix="b", ack_through=theirs)
