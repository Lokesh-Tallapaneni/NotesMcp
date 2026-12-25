"""A delivery id is remembered only once the source has accepted the delivery."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core import errors
from notesmcp.core.clock import utc_now
from notesmcp.services import inbound_webhooks as webhooks
from tests.databases import make_cache

HEADERS = {"x-github-delivery": "guid-1"}
_CACHE: UnifiedCache | None = None


def _agg(accepted: bool) -> Any:
    async def handle(source: str, *, headers: dict, body: bytes) -> dict[str, Any]:
        return {
            "accepted": accepted,
            "detail": "ok" if accepted else "bad signature",
            "triggered_sync": False,
            "changed_item_ids": [],
        }

    return SimpleNamespace(
        is_configured=lambda source: True,
        handle_webhook_for=handle,
        cache=_CACHE,
        clock=utc_now,
    )


@pytest.fixture(autouse=True)
async def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncIterator[None]:
    global _CACHE
    _CACHE = make_cache(str(tmp_path / "u.db"))
    await _CACHE.open()
    await _CACHE.migrate()
    monkeypatch.setattr(webhooks, "require_source", lambda agg, source: None)

    async def no_secret_check(agg: Any, source: str) -> None:
        return None

    monkeypatch.setattr(webhooks, "_require_secret_when_declared", no_secret_check)
    yield
    await _CACHE.close()


async def test_a_refused_delivery_does_not_poison_the_real_one() -> None:
    with pytest.raises(errors.WebhookRefused):
        await webhooks.process_webhook(_agg(False), "github", headers=HEADERS, body=b"{}")
    outcome = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    assert outcome.replay is False


async def test_an_accepted_delivery_repeated_is_a_replay() -> None:
    first = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    again = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    assert first.replay is False and again.replay is True


async def test_two_concurrent_deliveries_with_one_id_are_processed_once() -> None:
    calls = 0

    async def slow_handle(source: str, *, headers: dict, body: bytes) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"accepted": True, "detail": "ok", "triggered_sync": False, "changed_item_ids": []}

    agg = _agg(True)
    agg.handle_webhook_for = slow_handle
    outcomes = await asyncio.gather(
        *(webhooks.process_webhook(agg, "github", headers=HEADERS, body=b"{}") for _ in range(2))
    )
    assert calls == 1
    assert sorted(o.replay for o in outcomes) == [False, True]


async def test_a_refused_delivery_lets_a_concurrent_real_one_through() -> None:
    results = iter([False, True])

    async def handle(source: str, *, headers: dict, body: bytes) -> dict[str, Any]:
        accepted = next(results)
        await asyncio.sleep(0.02)
        return {
            "accepted": accepted,
            "detail": "ok" if accepted else "bad signature",
            "triggered_sync": False,
            "changed_item_ids": [],
        }

    agg = _agg(True)
    agg.handle_webhook_for = handle
    forged, real = await asyncio.gather(
        *(webhooks.process_webhook(agg, "github", headers=HEADERS, body=b"{}") for _ in range(2)),
        return_exceptions=True,
    )
    assert isinstance(forged, errors.WebhookRefused)
    assert isinstance(real, webhooks.WebhookOutcome) and real.replay is False


@pytest.mark.parametrize("headers", [{}, {"x-github-delivery": "guid-2"}])
async def test_a_captured_body_sent_again_under_a_new_or_no_id_is_a_replay(
    headers: dict[str, str],
) -> None:
    await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b'{"n":1}')
    again = await webhooks.process_webhook(_agg(True), "github", headers=headers, body=b'{"n":1}')
    assert again.replay is True


async def test_a_different_body_without_an_id_is_processed() -> None:
    for body in (b'{"n":1}', b'{"n":2}'):
        outcome = await webhooks.process_webhook(_agg(True), "github", headers={}, body=body)
        assert outcome.replay is False


async def test_a_replay_is_recognised_after_a_restart(tmp_path: Path) -> None:
    await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    assert _CACHE is not None
    await _CACHE.close()
    reopened = make_cache(str(tmp_path / "u.db"))
    await reopened.open()
    agg = _agg(True)
    agg.cache = reopened
    try:
        outcome = await webhooks.process_webhook(agg, "github", headers=HEADERS, body=b"{}")
    finally:
        await reopened.close()
    assert outcome.replay is True
    await _CACHE.open()


async def test_a_repeated_delivery_id_is_a_replay_only_for_the_same_source() -> None:
    agg = _agg(True)
    await webhooks.remember_delivery(agg, "github", "abc")
    assert await webhooks.delivery_seen(agg, "github", "abc") is True
    assert await webhooks.delivery_seen(agg, "todoist", "abc") is False


async def test_a_delivery_older_than_the_window_is_forgotten() -> None:
    assert _CACHE is not None
    long_ago = datetime.now(UTC) - webhooks.DELIVERY_TTL - timedelta(minutes=1)
    await _CACHE.record_webhook_delivery(
        source="github", delivery_id="old", now=long_ago, expire_before=long_ago
    )
    assert await webhooks.delivery_seen(_agg(True), "github", "old") is False
    await webhooks.remember_delivery(_agg(True), "github", "new")
    async with (
        _CACHE.connect() as conn,
        conn.execute("SELECT delivery_id FROM webhook_deliveries") as cur,
    ):
        assert [r[0] for r in await cur.fetchall()] == ["new"]
