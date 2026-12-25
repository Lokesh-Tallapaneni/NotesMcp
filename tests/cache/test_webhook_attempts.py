"""A webhook try's outcome is stored over the attempt as it was read, never over a newer one."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_late_failure_never_puts_a_newer_success_back_to_pending(
    cache: UnifiedCache,
) -> None:
    """Two servers (a handoff) sent the same attempt; the slower one's retry must not win."""
    now = datetime.now(UTC)
    hook = await cache.add_webhook(
        webhook_id="wh1", url="https://hooks.example.com/in", events=["item.created"],
        project_id=None, at=now,
    )  # fmt: skip
    await cache.add_webhook_attempts(
        hook.id, read_from=hook.cursor, read_to=hook.cursor,
        attempts=[("d1", "item.created", "{}")], at=now,
    )  # fmt: skip
    (slow,) = await cache.list_due_webhook_attempts(now, limit=5)
    (fast,) = await cache.list_due_webhook_attempts(now, limit=5)
    await cache.record_webhook_attempt(
        fast, code=200, excerpt="ok", duration_ms=5, at=now, retry_at=None, failure=None
    )
    turned_off = await cache.record_webhook_attempt(
        slow, code=503, excerpt="", duration_ms=15000, at=now + timedelta(seconds=15),
        retry_at=now + timedelta(minutes=1), failure="the receiver answered HTTP 503",
    )  # fmt: skip
    assert turned_off is False
    (stored,) = await cache.list_webhook_attempts(hook.id, limit=5)
    assert (stored.status, stored.response_code) == ("sent", 200)
    webhook = await cache.get_webhook(hook.id)
    assert webhook is not None and webhook.consecutive_failures == 0
