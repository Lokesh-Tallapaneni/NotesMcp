"""Webhook delivery headers and the secret's env var come from each provider's WebhookSpec."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core import errors
from notesmcp.core.clock import utc_now
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry import Capability, Display, ProviderSpec, SyncPolicy, WebhookSpec, lookup
from notesmcp.services import inbound_webhooks as webhooks
from tests.databases import make_cache

_FAKE = ProviderSpec(
    name="fakehook",
    title="Fake Hook",
    display=Display(short_code="FH"),
    credentials=CredentialSchema(
        source="fakehook",
        title="Fake Hook",
        fields=(
            CredentialField(
                key="signing_secret",
                env_var="NOTESMCP_FAKEHOOK_SIGNING_SECRET",
                label="Signing secret",
                kind="secret",
                required=False,
            ),
        ),
    ),
    load_source=lambda: pytest.fail("the loader is not needed"),
    sync=SyncPolicy(stale_secs=60, ratelimit_floor=0),
    capabilities=frozenset({Capability.WEBHOOK}),
    webhook=WebhookSpec(delivery_header="x-fake-delivery", secret_field="signing_secret"),
)


@pytest.fixture
async def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[UnifiedCache]:
    monkeypatch.setattr(webhooks, "require_source", lambda agg, source: None)
    with lookup.extended(_FAKE):
        c = make_cache(str(tmp_path / "u.db"))
        await c.open()
        await c.migrate()
        yield c
        await c.close()


def _agg(cache: UnifiedCache, secret: str | None) -> Any:
    asked: list[str] = []

    async def handle(source: str, *, headers: dict, body: bytes) -> dict[str, Any]:
        return {"accepted": True, "detail": "ok", "triggered_sync": False, "changed_item_ids": []}

    async def resolve_credential(source: str, key: str) -> str | None:
        asked.append(key)
        return secret

    return SimpleNamespace(
        is_configured=lambda source: True,
        handle_webhook_for=handle,
        resolve_credential=resolve_credential,
        get_source=lambda source: object(),
        cache=cache,
        clock=utc_now,
        asked=asked,
    )


async def test_a_fake_providers_delivery_header_is_used_for_replays(cache: UnifiedCache) -> None:
    agg = _agg(cache, "s3cret")
    headers = {"x-fake-delivery": "d-1"}
    first = await webhooks.process_webhook(agg, "fakehook", headers=headers, body=b"{}")
    again = await webhooks.process_webhook(agg, "fakehook", headers=headers, body=b"{}")
    assert (first.replay, again.replay) == (False, True)
    assert agg.asked == ["signing_secret", "signing_secret"]


async def test_another_providers_header_is_not_a_delivery_id(cache: UnifiedCache) -> None:
    agg = _agg(cache, "s3cret")
    headers = {"x-github-delivery": "d-2"}
    await webhooks.process_webhook(agg, "fakehook", headers=headers, body=b'{"n":1}')
    again = await webhooks.process_webhook(agg, "fakehook", headers=headers, body=b'{"n":2}')
    assert again.replay is False


async def test_a_missing_secret_names_the_spec_env_var(cache: UnifiedCache) -> None:
    with pytest.raises(errors.WebhookSecretRequired, match="NOTESMCP_FAKEHOOK_SIGNING_SECRET"):
        await webhooks.process_webhook(_agg(cache, None), "fakehook", headers={}, body=b"{}")


async def test_github_keeps_its_header_and_env_var(cache: UnifiedCache) -> None:
    agg = _agg(cache, "s3cret")
    headers = {"x-github-delivery": "g-1"}
    await webhooks.process_webhook(agg, "github", headers=headers, body=b"{}")
    again = await webhooks.process_webhook(agg, "github", headers=headers, body=b"{}")
    assert again.replay is True
    with pytest.raises(errors.WebhookSecretRequired, match="NOTESMCP_GITHUB_WEBHOOK_SECRET"):
        await webhooks.process_webhook(_agg(cache, None), "github", headers={}, body=b"{}")
