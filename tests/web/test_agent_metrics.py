"""/metrics reports agent inbox depth, held messages, refused sends, and turn outcomes and time."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.security.agent_rate_limit import BROADCAST_BURST
from tests.web.conftest import client  # noqa: F401

LOCAL = messaging.LOOPBACK_PREFIX


def _metric(client: TestClient, line: str) -> bool:  # noqa: F811
    return line in client.get("/metrics").text.splitlines()


def test_metrics_report_unread_and_held_agent_messages(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache

    async def seed() -> None:
        wake = WakeRegistry()
        for prefix in ("amy", "zed"):
            await messaging.register(cache, prefix=prefix, display_name=prefix.title())
        for body in ("one", "two"):
            await messaging.send(cache, wake, from_prefix=LOCAL, to_prefix="amy", body=body)
        held = await messaging.send_post(
            cache, wake, from_prefix="zed", to_prefixes=["amy"], body="held"
        )
        assert held.held == "approval"

    asyncio.run(seed())
    assert _metric(client, 'notesmcp_agent_inbox_unread{agent="amy"} 2.0')
    assert _metric(client, "notesmcp_agent_messages_held 1.0")


def test_metrics_report_turn_outcomes_and_times_of_the_last_hour(
    client: TestClient,  # noqa: F811
) -> None:
    cache = client.app.state.service.cache

    async def seed() -> None:
        agent = await cache.agents.add_managed_agent(
            agent_id="ag1", name="Builder", runtime="claude", workdir=".",
            permission_mode="read-only", key_prefix="amy", settings={},
        )  # fmt: skip
        now = datetime.now(UTC)
        for n, (outcome, secs) in enumerate([("done", 4), ("done", 10), ("failed", 2)]):
            turn = await cache.agents.add_agent_turn(
                agent.id, message_id=f"m{n}", peer=LOCAL, attempt=1
            )
            await cache.agents.update_agent_turn(turn.id, outcome=outcome)
            await cache._db.execute(
                "UPDATE agent_turns SET started_at = ?, ended_at = ? WHERE id = ?",
                ((now - timedelta(seconds=secs)).isoformat(), now.isoformat(), turn.id),
            )
        old = await cache.agents.add_agent_turn(agent.id, message_id="old", peer=LOCAL, attempt=1)
        await cache.agents.update_agent_turn(old.id, outcome="timed_out")
        await cache._db.execute(
            "UPDATE agent_turns SET started_at = ?, ended_at = ? WHERE id = ?",
            (
                (now - timedelta(hours=3)).isoformat(),
                (now - timedelta(hours=2)).isoformat(),
                old.id,
            ),
        )

    asyncio.run(seed())
    text = client.get("/metrics").text
    assert 'notesmcp_agent_turns_last_hour{outcome="done"} 2.0' in text
    assert 'notesmcp_agent_turns_last_hour{outcome="failed"} 1.0' in text
    assert 'notesmcp_agent_turns_last_hour{outcome="timed_out"} 0.0' in text
    assert 'notesmcp_agent_turn_seconds_last_hour{quantile="0.5"} 4.0' in text
    assert 'notesmcp_agent_turn_seconds_last_hour{quantile="0.95"} 10.0' in text


def test_metrics_count_refused_agent_sends_by_reason(client: TestClient) -> None:  # noqa: F811
    for n in range(BROADCAST_BURST + 1):
        client.post("/api/v1/messages/broadcast", json={"body": f"b{n}"})
    r = client.post("/api/v1/messages", json={"to_prefix": "nobody", "body": "hi"})
    assert r.status_code == 404, r.text
    text = client.get("/metrics").text
    assert 'notesmcp_agent_send_refusals{code="rate_limited"} 1.0' in text
    assert 'notesmcp_agent_send_refusals{code="not_found"} 1.0' in text
