"""/metrics reports each outbound webhook's failures in a row."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401


def test_metrics_report_a_webhooks_failures_in_a_row(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache
    now = datetime.now(UTC)

    async def fail_once() -> str:
        hook = await cache.add_webhook(
            webhook_id="wh1", url="https://hooks.example.com/in", events=["item.created"],
            project_id=None, at=now,
        )  # fmt: skip
        await cache.add_webhook_attempts(
            hook.id, read_from=hook.cursor, read_to=hook.cursor,
            attempts=[("d1", "item.created", "{}")], at=now,
        )  # fmt: skip
        (attempt,) = await cache.list_due_webhook_attempts(now, limit=5)
        await cache.record_webhook_attempt(
            attempt, code=500, excerpt="", duration_ms=3, at=now, retry_at=now,
            failure="the receiver answered HTTP 500",
        )  # fmt: skip
        return hook.id

    webhook_id = asyncio.run(fail_once())
    assert f'notesmcp_webhook_failures{{webhook="{webhook_id}"}} 1.0' in client.get("/metrics").text
