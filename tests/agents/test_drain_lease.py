"""drain_messages leases what it returns under a lease token: only ``ack=<lease>`` (or
``ack_through``, inside the batch that delivered it) acks it, so a retried drain never settles a
batch nobody saw; a batch never acked comes back once its lease runs out."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.messaging import drain_inbox, drain_page, recv, register, send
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


async def test_a_retried_drain_does_not_ack_the_batch_it_never_saw(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _send(cache, wake, "one")
    await drain_inbox(cache, prefix="b")  # its answer is lost on the way back
    assert await drain_inbox(cache, prefix="b") == []  # the retry: still under the first lease
    assert await _unread(cache, wake) == ["one"]  # back once the lease runs out (test above)


async def test_ack_settles_exactly_the_batch_it_names(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _send(cache, wake, "one")
    first = await drain_page(cache, prefix="b")
    await _send(cache, wake, "two")
    second = await drain_page(cache, prefix="b", ack=first.lease)
    assert [m.body for m in second.messages] == ["two"]
    assert await _unread(cache, wake) == ["two"]  # the second batch waits for its own ack
    assert first.lease and second.lease and first.lease != second.lease


async def test_an_ack_sent_again_changes_nothing(cache: UnifiedCache, wake: WakeRegistry) -> None:
    await _send(cache, wake, "one")
    first = await drain_page(cache, prefix="b")
    await drain_page(cache, prefix="b", ack=first.lease)
    await _send(cache, wake, "two")
    again = await drain_page(cache, prefix="b", ack=first.lease)
    assert [m.body for m in again.messages] == ["two"]
    assert await _unread(cache, wake) == ["two"]


async def test_an_empty_drain_has_no_lease(cache: UnifiedCache) -> None:
    assert (await drain_page(cache, prefix="b")).lease is None


async def test_ack_through_acks_what_was_handled_and_hands_back_the_rest(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    first = await _send(cache, wake, "one")
    await _send(cache, wake, "two")
    assert len(await drain_inbox(cache, prefix="b")) == 2
    # The client handled only "one": it says so, and gets "two" again at once.
    again = await drain_inbox(cache, prefix="b", ack_through=first)
    assert [m.body for m in again] == ["two"]
    assert await _unread(cache, wake) == ["two"]


async def test_ack_through_must_name_a_message_to_the_caller(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    theirs = (await send(cache, wake, from_prefix="b", to_prefix="a", body="x")).id
    with pytest.raises(NotFoundError):
        await drain_inbox(cache, prefix="b", ack_through=theirs)


async def test_ack_through_settles_only_the_batch_that_delivered_it(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    first = await _send(cache, wake, "one")
    await drain_inbox(cache, prefix="b")
    await drain_inbox(cache, prefix="b", ack_through=first)
    await _send(cache, wake, "two")
    later = await drain_page(cache, prefix="b")
    # The same id again (a retry) does not settle "two", which a later drain delivered.
    again = await drain_page(cache, prefix="b", ack_through=first)
    assert again.messages == []
    assert await _unread(cache, wake) == ["two"]
    assert later.lease is not None


async def test_ack_through_needs_a_message_that_was_delivered(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    waiting = await _send(cache, wake, "never drained")
    with pytest.raises(NotFoundError):
        await drain_inbox(cache, prefix="b", ack_through=waiting)
    assert await _unread(cache, wake) == ["never drained"]
