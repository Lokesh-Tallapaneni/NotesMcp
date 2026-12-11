"""A message cursor follows insertion order, so a message from another process is never skipped."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents.messaging import recv, register, send
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "m.db"))
    await c.open()
    await c.migrate()
    for prefix in ("a", "b"):
        await register(c, prefix=prefix, display_name=prefix.upper())
    yield c
    await c.close()


async def test_a_later_insert_with_a_lower_id_is_still_delivered(cache: UnifiedCache) -> None:
    wake = WakeRegistry()
    first = await send(cache, wake, from_prefix="a", to_prefix="b", body="first")
    seen = await recv(cache, wake, recipient_prefix="b", after_message_id=None)
    assert [m.id for m in seen] == [first.id]
    # Another process minted its id in the same millisecond, so it sorts below the cursor.
    lower = first.id[:10] + "0" * 16  # same millisecond, lower random part
    await cache.insert_agent_message(
        message_id=lower,
        from_prefix="a",
        to_prefix="b",
        reply_to=None,
        body="late",
        created_at=first.created_at,
        max_unacked=100,
        prune_acked_before="2000-01-01T00:00:00+00:00",
    )
    after = await recv(cache, wake, recipient_prefix="b", after_message_id=first.id)
    assert [m.body for m in after] == ["late"]


async def test_a_cursor_whose_message_is_gone_still_pages_by_id(cache: UnifiedCache) -> None:
    wake = WakeRegistry()
    first = await send(cache, wake, from_prefix="a", to_prefix="b", body="first")
    second = await send(cache, wake, from_prefix="a", to_prefix="b", body="second")
    await cache._require_conn().execute("DELETE FROM agent_messages WHERE id = ?", (first.id,))
    after = await recv(cache, wake, recipient_prefix="b", after_message_id=first.id)
    assert [m.id for m in after] == [second.id]
