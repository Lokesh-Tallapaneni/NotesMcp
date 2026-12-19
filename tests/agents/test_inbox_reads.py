"""One way to read an agent's inbox: a read never consumes, ack_many settles, a page says
whether more wait. (drain_messages and its leases were a second model that the two could mix.)"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents.messaging import ack_many, recv_page, register, send
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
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


async def _send(cache: UnifiedCache, wake: WakeRegistry, *bodies: str) -> list[str]:
    return [
        (await send(cache, wake, from_prefix="a", to_prefix="b", body=body)).id for body in bodies
    ]


async def test_a_message_read_but_not_acked_comes_back(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _send(cache, wake, "one", "two")
    first = await recv_page(cache, wake, recipient_prefix="b")
    again = await recv_page(cache, wake, recipient_prefix="b")
    assert [m.body for m in first.messages] == [m.body for m in again.messages] == ["one", "two"]
    await ack_many(cache, prefix="b", message_ids=[first.messages[0].id])
    left = await recv_page(cache, wake, recipient_prefix="b")
    assert [m.body for m in left.messages] == ["two"]


async def test_a_page_is_capped_and_says_more_wait(cache: UnifiedCache, wake: WakeRegistry) -> None:
    ids = await _send(cache, wake, "one", "two", "three")
    page = await recv_page(cache, wake, recipient_prefix="b", limit=2)
    assert [m.body for m in page.messages] == ["one", "two"] and page.more is True
    await ack_many(cache, prefix="b", message_ids=[m.id for m in page.messages])
    rest = await recv_page(cache, wake, recipient_prefix="b", limit=2)
    assert [m.id for m in rest.messages] == ids[2:] and rest.more is False


async def test_the_row_read_past_the_cap_is_not_marked_delivered(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    # Delivery freezes a message (it can no longer be edited): only what was returned counts.
    *_, past_the_cap = await _send(cache, wake, "one", "two")
    await recv_page(cache, wake, recipient_prefix="b", limit=1)
    assert await cache.agents.update_unread_body(past_the_cap, "two, edited") is True
