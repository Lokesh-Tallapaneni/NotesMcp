"""The azure provider's manifest. Imports nothing heavier than the registry."""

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


def load_azure() -> type[ProviderClass]:
    from notesmcp.sources.azure.source import AzureSource

    return AzureSource


def _work_item_ref(external_id: str) -> str | None:
    """A work item reads as ``AB#1234``, the form Azure Boards uses to link one elsewhere."""
    return f"AB#{external_id}" if external_id.isdigit() else None


def _work_item_pattern(ref: str) -> str | None:
    head, _, number = ref.partition("#")
    return number if head.upper() == "AB" and number.isdigit() else None


AZURE_SPEC = ProviderSpec(
    item_ref=_work_item_ref,
    item_ref_pattern=_work_item_pattern,
    order=30,
    name="azure",
    title="Azure DevOps",
    display=Display(short_code="AZ"),
    credentials=CredentialSchema(
        source="azure",
        title="Azure DevOps",
        fields=(
            CredentialField(
                key="org",
                env_var="NOTESMCP_AZURE_ORG",
                label="Azure DevOps org",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="project",
                env_var="NOTESMCP_AZURE_PROJECT",
                label="Project name",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="token",
                env_var="NOTESMCP_AZURE_TOKEN",
                label="Personal Access Token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="upn",
                env_var="NOTESMCP_AZURE_UPN",
                label="Your UPN (user@org)",
                kind="text",
                required=True,
                help_text="Used to filter work items assigned to you.",
            ),
        ),
    ),
    load_source=load_azure,
    capabilities=REMOTE_EDITS
    | {Capability.ATTACHMENTS, Capability.FETCH_ATTACHMENT, Capability.PEOPLE},
    sync=SyncPolicy(stale_secs=300, ratelimit_floor=50),
)
SPEC = AZURE_SPEC

__all__ = ["AZURE_SPEC", "SPEC"]
