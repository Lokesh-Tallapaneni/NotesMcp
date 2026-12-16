"""Agent messages are pruned on a schedule: old read or declined ones, and old unread ones whose
recipient can never read them. Sending never prunes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.chat_routing import LOOPBACK_PREFIX
from notesmcp.agents.messaging import (
    ACKED_MESSAGE_RETENTION,
    UNREAD_TO_GONE_RETENTION,
    ack,
    register,
    send,
)
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

NOW = datetime.now(UTC)
OLD_READ = ACKED_MESSAGE_RETENTION + timedelta(days=1)
OLD_UNREAD = UNREAD_TO_GONE_RETENTION + timedelta(days=1)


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


async def _ids(cache: UnifiedCache) -> set[str]:
    async with cache._require_conn().execute("SELECT id FROM agent_messages") as cur:
        return {str(r["id"]) async for r in cur}


async def _age(cache: UnifiedCache, message_id: str, by: timedelta) -> None:
    await cache._require_conn().execute(
        "UPDATE agent_messages SET created_at = ? WHERE id = ?",
        ((NOW - by).isoformat(), message_id),
    )


async def _last_seen(cache: UnifiedCache, prefix: str, ago: timedelta) -> None:
    await cache._require_conn().execute(
        "UPDATE agents SET last_seen_at = ? WHERE prefix = ?", ((NOW - ago).isoformat(), prefix)
    )


async def _key(cache: UnifiedCache, prefix: str) -> None:
    await cache.insert_api_key(
        prefix=prefix,
        secret_sha256=prefix.encode().ljust(32, b"x"),
        label=prefix,
        created_at="2026-01-01T00:00:00+00:00",
        scope="write",
        expires_at=None,
        kind="agent",
    )


async def test_sending_does_not_prune(cache: UnifiedCache, wake: WakeRegistry) -> None:
    await register(cache, prefix="a", display_name="A")
    await register(cache, prefix="b", display_name="B")
    old = await send(cache, wake, from_prefix="a", to_prefix="b", body="old, read")
    await ack(cache, prefix="b", message_id=old.id)
    await _age(cache, old.id, OLD_READ)
    await send(cache, wake, from_prefix="a", to_prefix="b", body="new")
    assert old.id in await _ids(cache)


async def test_prune_drops_old_read_messages_and_keeps_recent_and_unread(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await register(cache, prefix="a", display_name="A")
    await register(cache, prefix="b", display_name="B")
    old_read = await send(cache, wake, from_prefix="a", to_prefix="b", body="old, read")
    old_unread = await send(cache, wake, from_prefix="a", to_prefix="b", body="old, unread")
    recent_read = await send(cache, wake, from_prefix="a", to_prefix="b", body="recent, read")
    await ack(cache, prefix="b", message_id=old_read.id)
    await ack(cache, prefix="b", message_id=recent_read.id)
    await _age(cache, old_read.id, OLD_READ)
    await _age(cache, old_unread.id, OLD_READ)

    assert await messaging.prune_messages(cache, now=NOW) == 1
    assert await _ids(cache) == {old_unread.id, recent_read.id}


async def test_prune_drops_old_unread_messages_to_a_revoked_or_expired_key(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    for prefix in ("nmcp_gone", "nmcp_lapsed", "nmcp_live"):
        await _key(cache, prefix)
        await register(cache, prefix=prefix, display_name=prefix)
    sent = {
        to: await send(cache, wake, from_prefix=LOOPBACK_PREFIX, to_prefix=to, body="hi")
        for to in ("nmcp_gone", "nmcp_lapsed", "nmcp_live")
    }
    recent_to_gone = await send(
        cache, wake, from_prefix="nmcp_live", to_prefix="nmcp_gone", body="x"
    )
    for message in sent.values():
        await _age(cache, message.id, OLD_UNREAD)
    await cache.mark_api_key_revoked("nmcp_gone", NOW.isoformat())
    await cache._require_conn().execute(
        "UPDATE api_keys SET expires_at = ? WHERE prefix = 'nmcp_lapsed'", (NOW.isoformat(),)
    )

    assert await messaging.prune_messages(cache, now=NOW + timedelta(seconds=1)) == 2
    assert await _ids(cache) == {sent["nmcp_live"].id, recent_to_gone.id}


async def test_prune_drops_old_unread_messages_to_a_keyless_session_gone_quiet(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await register(cache, prefix="mcp-quiet", display_name="Quiet")
    await register(cache, prefix="mcp-active", display_name="Active")
    to_quiet = await send(cache, wake, from_prefix=LOOPBACK_PREFIX, to_prefix="mcp-quiet", body="1")
    to_active = await send(
        cache, wake, from_prefix=LOOPBACK_PREFIX, to_prefix="mcp-active", body="2"
    )
    to_person = await send(
        cache, wake, from_prefix="mcp-quiet", to_prefix=LOOPBACK_PREFIX, body="3"
    )
    for message in (to_quiet, to_active, to_person):
        await _age(cache, message.id, OLD_UNREAD)
    await _last_seen(cache, "mcp-quiet", OLD_UNREAD)

    assert await messaging.prune_messages(cache, now=NOW) == 1
    assert await _ids(cache) == {to_active.id, to_person.id}


def test_history_is_kept_long_enough_to_recover_context() -> None:
    assert timedelta(days=30) <= ACKED_MESSAGE_RETENTION
    assert timedelta(days=7) <= UNREAD_TO_GONE_RETENTION <= ACKED_MESSAGE_RETENTION
