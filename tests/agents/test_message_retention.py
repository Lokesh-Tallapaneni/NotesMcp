"""Acknowledged agent messages are kept for a while, then dropped; unread ones never are."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents.messaging import ACKED_MESSAGE_RETENTION, ack, register, send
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


async def _ids(cache: UnifiedCache) -> set[str]:
    async with cache._require_conn().execute("SELECT id FROM agent_messages") as cur:
        return {str(r["id"]) async for r in cur}


async def _age(cache: UnifiedCache, message_id: str, by: timedelta) -> None:
    then = (datetime.now(UTC) - by).isoformat()
    await cache._require_conn().execute(
        "UPDATE agent_messages SET created_at = ? WHERE id = ?", (then, message_id)
    )


async def test_old_acknowledged_messages_go_when_a_new_one_is_sent(cache: UnifiedCache) -> None:
    wake = WakeRegistry()
    await register(cache, prefix="a", display_name="A")
    await register(cache, prefix="b", display_name="B")
    old_read = await send(cache, wake, from_prefix="a", to_prefix="b", body="old, read")
    old_unread = await send(cache, wake, from_prefix="a", to_prefix="b", body="old, unread")
    recent_read = await send(cache, wake, from_prefix="a", to_prefix="b", body="recent, read")
    await ack(cache, prefix="b", message_id=old_read.id)
    await ack(cache, prefix="b", message_id=recent_read.id)
    older = ACKED_MESSAGE_RETENTION + timedelta(days=1)
    await _age(cache, old_read.id, older)
    await _age(cache, old_unread.id, older)

    latest = await send(cache, wake, from_prefix="a", to_prefix="b", body="new")

    assert await _ids(cache) == {old_unread.id, recent_read.id, latest.id}


def test_history_is_kept_long_enough_to_recover_context() -> None:
    assert timedelta(days=30) <= ACKED_MESSAGE_RETENTION
