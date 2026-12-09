"""The notion provider's manifest. Imports nothing heavier than the registry."""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.credentials.schema import CredentialField, CredentialSchema

if TYPE_CHECKING:
    from pydantic import BaseModel

from notesmcp.registry.spec import (
    REMOTE_EDITS,
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
)


def load_notion() -> type[ProviderClass]:
    from notesmcp.sources.notion.source import NotionSource

    return NotionSource


def load_notion_settings() -> type[BaseModel]:
    from notesmcp.sources.notion.settings import NotionSettings

    return NotionSettings


NOTION_SPEC = ProviderSpec(
    order=20,
    name="notion",
    title="Notion",
    display=Display(short_code="NT", hide_ref=True),
    credentials=CredentialSchema(
        source="notion",
        title="Notion",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_NOTION_TOKEN",
                label="Integration token",
                kind="secret",
                required=True,
                help_text="Internal integration token from notion.so/my-integrations.",
            ),
            CredentialField(
                key="database_id",
                env_var="NOTESMCP_NOTION_DATABASE_ID",
                label="Database ID",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="user_id",
                env_var="NOTESMCP_NOTION_USER_ID",
                label="Your Notion user ID",
                kind="text",
                required=True,
                help_text="Used to filter rows assigned to you.",
            ),
        ),
    ),
    load_source=load_notion,
    load_settings=load_notion_settings,
    capabilities=REMOTE_EDITS
    | {Capability.MARK_UNDONE, Capability.SET_BODY, Capability.ATTACHMENTS, Capability.PEOPLE},
    sync=SyncPolicy(stale_secs=1800, ratelimit_floor=50),
)
SPEC = NOTION_SPEC

__all__ = ["NOTION_SPEC", "SPEC"]
