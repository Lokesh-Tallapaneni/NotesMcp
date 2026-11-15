"""A delivery id is remembered only once the source has accepted the delivery."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.services import webhooks

HEADERS = {"x-github-delivery": "guid-1"}


def _agg(accepted: bool) -> Any:
    async def handle(source: str, *, headers: dict, body: bytes) -> dict[str, Any]:
        return {
            "accepted": accepted,
            "detail": "ok" if accepted else "bad signature",
            "triggered_sync": False,
            "changed_item_ids": [],
        }

    return SimpleNamespace(is_configured=lambda source: True, handle_webhook_for=handle)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> None:
    webhooks._DELIVERIES_SEEN.clear()
    monkeypatch.setattr(webhooks, "require_source", lambda agg, source: None)

    async def no_secret_check(agg: Any, source: str) -> None:
        return None

    monkeypatch.setattr(webhooks, "_require_secret_when_declared", no_secret_check)


async def test_a_refused_delivery_does_not_poison_the_real_one() -> None:
    with pytest.raises(webhooks.WebhookRefused):
        await webhooks.process_webhook(_agg(False), "github", headers=HEADERS, body=b"{}")
    outcome = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    assert outcome.replay is False


async def test_an_accepted_delivery_repeated_is_a_replay() -> None:
    first = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    again = await webhooks.process_webhook(_agg(True), "github", headers=HEADERS, body=b"{}")
    assert first.replay is False and again.replay is True


async def test_a_delivery_with_no_id_is_always_processed() -> None:
    for _ in range(2):
        outcome = await webhooks.process_webhook(_agg(True), "github", headers={}, body=b"{}")
        assert outcome.replay is False
