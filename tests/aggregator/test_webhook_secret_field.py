"""The webhook secret handed to a source is read from the key its WebhookSpec names."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import WebhookResult
from notesmcp.registry import Capability, Display, ProviderSpec, SyncPolicy, WebhookSpec, lookup
from tests.web.conftest import _build_aggregator

_SPEC = ProviderSpec(
    name="signed",
    title="Signed Hooks",
    display=Display(short_code="SG"),
    credentials=CredentialSchema(
        source="signed",
        title="Signed Hooks",
        fields=(
            CredentialField(
                key="signing_secret",
                env_var="NOTESMCP_SIGNED_SIGNING_SECRET",
                label="Signing secret",
                kind="secret",
                required=False,
            ),
        ),
    ),
    load_source=lambda: pytest.fail("the loader is not needed"),
    sync=SyncPolicy(stale_secs=60, ratelimit_floor=0),
    capabilities=frozenset({Capability.WEBHOOK}),
    webhook=WebhookSpec(delivery_header="x-signed-delivery", secret_field="signing_secret"),
)


@pytest.fixture(autouse=True)
def _registered() -> Iterator[None]:
    with lookup.extended(_SPEC):
        yield


class _SignedSource(BaseSource):
    name = "signed"

    async def handle_webhook(
        self, *, headers: dict[str, str], body: bytes, secret: str | None
    ) -> WebhookResult:
        self.secret = secret
        return {"accepted": True, "triggered_sync": False, "changed_item_ids": [], "detail": ""}


async def test_the_source_receives_the_secret_stored_under_its_spec_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = await _build_aggregator()
    try:
        stored = {"signing_secret": "hush"}

        async def resolve(source: str, key: str) -> Any:
            return stored.get(key)

        source = _SignedSource()
        svc._sync._sources["signed"] = source  # type: ignore[assignment]
        monkeypatch.setattr(svc._sync, "resolve_credential", resolve)
        await svc.handle_webhook_for("signed", headers={}, body=b"{}")
        assert source.secret == "hush"
    finally:
        await svc.cache.close()
