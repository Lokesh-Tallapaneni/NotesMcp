"""The github provider's manifest. Imports nothing heavier than the registry."""

from __future__ import annotations

from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry.spec import (
    REMOTE_EDITS,
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
    WebhookSpec,
)


def load_github() -> type[ProviderClass]:
    from notesmcp.sources.github.source import GitHubSource

    return GitHubSource


GITHUB_SPEC = ProviderSpec(
    order=10,
    name="github",
    title="GitHub",
    display=Display(short_code="GH"),
    credentials=CredentialSchema(
        source="github",
        title="GitHub",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_GITHUB_TOKEN",
                label="Personal Access Token",
                kind="secret",
                required=True,
                help_text="A classic or fine-grained PAT with read access to issues and PRs.",
            ),
            CredentialField(
                key="login",
                env_var="NOTESMCP_GITHUB_LOGIN",
                label="GitHub username",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="owners",
                env_var="NOTESMCP_GITHUB_OWNERS",
                label="Owners/orgs (comma list)",
                kind="list",
                required=True,
                help_text="Comma-separated list of users/orgs to scan for assigned issues.",
            ),
            # Opt-in: deliveries to /webhooks/github are HMAC-SHA256 verified against it.
            CredentialField(
                key="webhook_secret",
                env_var="NOTESMCP_GITHUB_WEBHOOK_SECRET",
                label="Webhook secret",
                kind="secret",
                required=False,
                help_text=(
                    "Optional. Configure the same value in GitHub's webhook UI "
                    "to enable push notifications for assigned-to-me deltas."
                ),
            ),
        ),
    ),
    load_source=load_github,
    capabilities=REMOTE_EDITS
    | {Capability.MARK_UNDONE, Capability.SET_BODY, Capability.WEBHOOK, Capability.PEOPLE},
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=50),
    webhook=WebhookSpec(delivery_header="x-github-delivery"),
)
SPEC = GITHUB_SPEC

__all__ = ["GITHUB_SPEC", "SPEC"]
