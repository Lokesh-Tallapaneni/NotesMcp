"""The todoist provider's manifest. Imports nothing heavier than the registry."""

from __future__ import annotations

from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry.spec import (
    REMOTE_EDITS,
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
)


def load_todoist() -> type[ProviderClass]:
    from notesmcp.sources.todoist.source import TodoistSource

    return TodoistSource


TODOIST_SPEC = ProviderSpec(
    order=40,
    name="todoist",
    title="Todoist",
    display=Display(short_code="TD", hide_ref=True),
    credentials=CredentialSchema(
        source="todoist",
        title="Todoist",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_TODOIST_TOKEN",
                label="API token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="user_id",
                env_var="NOTESMCP_TODOIST_USER_ID",
                label="Your Todoist user ID",
                kind="text",
                required=True,
            ),
        ),
    ),
    load_source=load_todoist,
    # Todoist has no status beyond open and done, so a status write is never offered.
    capabilities=(REMOTE_EDITS - {Capability.SET_STATUS})
    | {Capability.MARK_UNDONE, Capability.SET_REPEAT, Capability.PEOPLE},
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=50),
)
SPEC = TODOIST_SPEC

__all__ = ["SPEC", "TODOIST_SPEC"]
