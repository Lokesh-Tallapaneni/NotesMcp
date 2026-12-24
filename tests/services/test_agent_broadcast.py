"""A broadcast reports each peer's outcome, survives one peer failing, and is rate limited."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import RateLimitedError
from notesmcp.security.agent_rate_limit import BROADCAST_BURST, BroadcastLimiter
from notesmcp.services import agent_messaging as agents_service
from tests.aggregators import agg_for
from tests.databases import make_cache

NOW = "2026-12-14T10:00:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "broadcast.db"))
    await c.open()
    await c.migrate()
    for prefix in ("amy", "bob", "zed"):
        await c.insert_api_key(
            prefix=prefix, secret_sha256=prefix.encode() * 11, label=prefix, created_at=NOW,
            scope="write", expires_at=None, kind="agent",
        )  # fmt: skip
        await messaging.register(c, prefix=prefix, display_name=prefix.title())
    yield c
    await c.close()


async def test_peers_whose_copy_waits_for_approval_are_listed_as_held(
    cache: UnifiedCache,
) -> None:
    sent = await agents_service.broadcast(
        agg_for(cache), WakeRegistry(), from_prefix="zed", body="anyone?", publish_event=None
    )
    assert (sent.sent_to, sorted(sent.held), sent.skipped) == ([], ["amy", "bob"], {})


async def test_a_peer_revoked_during_the_fan_out_is_skipped_and_the_rest_still_get_it(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    await cache.agents.ensure_pair_chat("zed", "amy", mode="auto", now=NOW)
    await cache.agents.ensure_pair_chat("zed", "bob", mode="auto", now=NOW)
    listed = messaging.list_agents

    async def list_then_revoke(c: UnifiedCache, **kw: object) -> list[messaging.Agent]:
        peers = await listed(c, **kw)  # type: ignore[arg-type]
        await c.mark_api_key_revoked("amy", NOW)
        return peers

    monkeypatch.setattr(messaging, "list_agents", list_then_revoke)
    sent = await agents_service.broadcast(
        agg_for(cache), WakeRegistry(), from_prefix="zed", body="anyone?", publish_event=None
    )
    assert sent.sent_to == ["bob"]
    assert "gone" in sent.skipped["amy"]


def test_the_limiter_refuses_a_burst_per_sender_and_names_the_wait() -> None:
    limiter = BroadcastLimiter()
    clock = [1000.0]
    for _ in range(BROADCAST_BURST):
        limiter.check("zed", now=clock[0])
    with pytest.raises(RateLimitedError) as refused:
        limiter.check("zed", now=clock[0])
    assert refused.value.retry_after >= 1
    limiter.check("amy", now=clock[0])
    limiter.check("zed", now=clock[0] + refused.value.retry_after)
