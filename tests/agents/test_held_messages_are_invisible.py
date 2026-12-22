"""A message waiting for approval, or declined, never reaches the agent it is addressed to."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotFoundError
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
OLD = "2000-01-01T00:00:00+00:00"
HELD = pytest.mark.parametrize("held", ["approval", "declined"])


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "held.db"))
    await c.open()
    await c.migrate()
    for prefix in ("amy", "zed"):
        await messaging.register(c, prefix=prefix, display_name=prefix.title())
    yield c
    await c.close()


async def _held_from_amy_to_zed(cache: UnifiedCache, held: str) -> str:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="approve", now=NOW)
    ok = await cache.agents.insert_post(
        chat_id=chat.id, post_id="h1", message_ids=["h1"], to_prefixes=["zed"],
        from_prefix="amy", body="secret", reply_to=None, mentions=None, held=held,
        notice=False, created_at=NOW, max_unacked=100,
    )  # fmt: skip
    assert ok
    return "h1"


@HELD
async def test_held_message_invisible_to_recv_without_cursor(
    cache: UnifiedCache, held: str
) -> None:
    await _held_from_amy_to_zed(cache, held)
    assert await messaging.recv(cache, WakeRegistry(), recipient_prefix="zed") == []


@HELD
async def test_held_message_invisible_to_recv_with_cursor(cache: UnifiedCache, held: str) -> None:
    wake = WakeRegistry()
    first = await messaging.send(cache, wake, from_prefix="amy", to_prefix="zed", body="open")
    await _held_from_amy_to_zed(cache, held)
    after = await messaging.recv(cache, wake, recipient_prefix="zed", after_message_id="0" * 26)
    assert [m.id for m in after] == [first.id]


@HELD
async def test_held_message_invisible_to_an_unacked_read(cache: UnifiedCache, held: str) -> None:
    await _held_from_amy_to_zed(cache, held)
    assert await messaging.recv(cache, WakeRegistry(), recipient_prefix="zed") == []
    assert await messaging.has_unacked(cache, prefix="zed") is False


@HELD
async def test_held_message_invisible_to_list_messages(cache: UnifiedCache, held: str) -> None:
    await _held_from_amy_to_zed(cache, held)
    assert await messaging.list_messages(cache, prefix="zed", with_prefix="amy") == []
    assert await messaging.recent_messages(cache) == []


@HELD
async def test_held_message_cannot_be_acked_by_its_recipient(
    cache: UnifiedCache, held: str
) -> None:
    mid = await _held_from_amy_to_zed(cache, held)
    with pytest.raises(NotFoundError):
        await messaging.ack(cache, prefix="zed", message_id=mid)
