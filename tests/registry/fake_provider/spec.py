"""The fake provider's manifest: the one line a new provider adds to the registry."""

from __future__ import annotations

from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry import Capability, Display, ProviderClass, ProviderSpec, SyncPolicy
from notesmcp.registry.spec import WebhookSpec

NAME = "acme"
TITLE = "Acme Tasks"


def load_acme() -> type[ProviderClass]:
    from tests.registry.fake_provider.source import AcmeSource

    return AcmeSource


ACME_SPEC = ProviderSpec(
    name=NAME,
    title=TITLE,
    display=Display(short_code="AC", hide_ref=True),
    credentials=CredentialSchema(
        source=NAME,
        title=TITLE,
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_ACME_TOKEN",
                label="API token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="user",
                env_var="NOTESMCP_ACME_USER",
                label="Your Acme login",
                kind="text",
                required=True,
                help_text="Tasks assigned to this login count as yours.",
            ),
            CredentialField(
                key="webhook_secret",
                env_var="NOTESMCP_ACME_WEBHOOK_SECRET",
                label="Webhook secret",
                kind="secret",
                required=False,
            ),
        ),
    ),
    load_source=load_acme,
    capabilities=frozenset({Capability.MARK_DONE, Capability.MARK_UNDONE, Capability.WEBHOOK}),
    sync=SyncPolicy(stale_secs=120, ratelimit_floor=5),
    webhook=WebhookSpec(delivery_header="x-acme-delivery"),
)
