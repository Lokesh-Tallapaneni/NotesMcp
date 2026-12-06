"""The built-in provider specs, as data.

Each credential ``key`` and ``env_var`` is permanent: saved credentials are stored and encrypted
under them (``tests/registry/credential_schema_baseline.json`` pins them). Loaders import the
provider class only when called, so reading a spec loads no provider code or HTTP client.
"""

from __future__ import annotations

import re

from notesmcp.credentials.schema import CredentialField, CredentialSchema, check_public_host
from notesmcp.registry.spec import (
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
    WebhookSpec,
)


# Loaders import inside the body so reading a spec stays import-light.
def load_local() -> type[ProviderClass]:
    from notesmcp.sources.local import LocalSource

    return LocalSource


def load_github() -> type[ProviderClass]:
    from notesmcp.sources.github import GitHubSource

    return GitHubSource


def load_notion() -> type[ProviderClass]:
    from notesmcp.sources.notion import NotionSource

    return NotionSource


def load_azure() -> type[ProviderClass]:
    from notesmcp.sources.azure import AzureSource

    return AzureSource


def load_todoist() -> type[ProviderClass]:
    from notesmcp.sources.todoist import TodoistSource

    return TodoistSource


def load_dropbox() -> type[ProviderClass]:
    from notesmcp.sources.blob import DropboxSource

    return DropboxSource


def load_s3() -> type[ProviderClass]:
    from notesmcp.sources.blob import S3Source

    return S3Source


def load_gdrive() -> type[ProviderClass]:
    from notesmcp.sources.blob import GDriveSource

    return GDriveSource


_REMOTE_EDITS = frozenset(
    {
        Capability.MARK_DONE,
        Capability.SET_DUE,
        Capability.SET_ASSIGNEE,
        Capability.SET_STATUS,
        Capability.LABELS,
        Capability.COMMENT_WRITE,
        Capability.COMMENT_READ,
        Capability.REMOTE_SEARCH,
    }
)

LOCAL_SPEC = ProviderSpec(
    order=0,
    name="local",
    title="Local notes",
    display=Display(short_code="MD"),
    credentials=CredentialSchema(source="local", title="Local notes", fields=()),
    load_source=load_local,
    sync=SyncPolicy(stale_secs=0, ratelimit_floor=0),
)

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
    capabilities=_REMOTE_EDITS | {Capability.MARK_UNDONE, Capability.SET_BODY, Capability.WEBHOOK},
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=50),
    webhook=WebhookSpec(delivery_header="x-github-delivery"),
)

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
    capabilities=_REMOTE_EDITS
    | {Capability.MARK_UNDONE, Capability.SET_BODY, Capability.ATTACHMENTS},
    sync=SyncPolicy(stale_secs=1800, ratelimit_floor=50),
)

AZURE_SPEC = ProviderSpec(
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
    capabilities=_REMOTE_EDITS | {Capability.ATTACHMENTS, Capability.FETCH_ATTACHMENT},
    sync=SyncPolicy(stale_secs=300, ratelimit_floor=50),
)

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
    capabilities=_REMOTE_EDITS | {Capability.MARK_UNDONE, Capability.SET_REPEAT},
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=50),
)

DROPBOX_SPEC = ProviderSpec(
    order=50,
    name="dropbox",
    title="Dropbox",
    display=Display(short_code="DB"),
    credentials=CredentialSchema(
        source="dropbox",
        title="Dropbox",
        fields=(
            CredentialField(
                key="app_key",
                env_var="NOTESMCP_DROPBOX_APP_KEY",
                label="App key",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="app_secret",
                env_var="NOTESMCP_DROPBOX_APP_SECRET",
                label="App secret",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="refresh_token",
                env_var="NOTESMCP_DROPBOX_REFRESH_TOKEN",
                label="OAuth refresh token",
                kind="secret",
                required=True,
                help_text="From the offline OAuth flow (token_access_type=offline) of your app",
            ),
            CredentialField(
                key="path",
                env_var="NOTESMCP_DROPBOX_PATH",
                label="File path",
                kind="text",
                required=False,
                help_text="Defaults to /notesmcp.json",
            ),
        ),
    ),
    load_source=load_dropbox,
    sync=SyncPolicy(stale_secs=1800, ratelimit_floor=0),
    family="blob",
)

# Both go into the S3 host name, so nothing that could end or redirect it is allowed.
_S3_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{0,62}")
_S3_REGION = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def check_s3_bucket(value: str) -> None:
    if not _S3_BUCKET.fullmatch(value):
        raise ValueError("is not a valid bucket name")
    check_public_host(f"{value}.s3.amazonaws.com")


def check_s3_region(value: str) -> None:
    if not _S3_REGION.fullmatch(value):
        raise ValueError("is not a valid region (for example eu-west-1)")
    check_public_host(f"s3.{value}.amazonaws.com")


S3_SPEC = ProviderSpec(
    order=60,
    name="s3",
    title="Amazon S3",
    display=Display(short_code="S3"),
    credentials=CredentialSchema(
        source="s3",
        title="Amazon S3",
        fields=(
            CredentialField(
                key="bucket",
                env_var="NOTESMCP_S3_BUCKET",
                label="Bucket name",
                kind="text",
                required=True,
                validate=check_s3_bucket,
            ),
            CredentialField(
                key="region",
                env_var="NOTESMCP_S3_REGION",
                label="Region",
                kind="text",
                required=True,
                validate=check_s3_region,
            ),
            CredentialField(
                key="access_key_id",
                env_var="NOTESMCP_S3_ACCESS_KEY_ID",
                label="Access key ID",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="secret_access_key",
                env_var="NOTESMCP_S3_SECRET_ACCESS_KEY",
                label="Secret access key",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="key",
                env_var="NOTESMCP_S3_KEY",
                label="Object key (path)",
                kind="text",
                required=False,
            ),
            CredentialField(
                key="session_token",
                env_var="NOTESMCP_S3_SESSION_TOKEN",
                label="Session token",
                kind="secret",
                required=False,
                help_text="Only for temporary credentials (STS, SSO or an assumed role).",
            ),
        ),
    ),
    load_source=load_s3,
    sync=SyncPolicy(stale_secs=1800, ratelimit_floor=0),
    family="blob",
)

GDRIVE_SPEC = ProviderSpec(
    order=70,
    name="gdrive",
    title="Google Drive",
    display=Display(short_code="GD"),
    credentials=CredentialSchema(
        source="gdrive",
        title="Google Drive",
        fields=(
            CredentialField(
                key="client_id",
                env_var="NOTESMCP_GDRIVE_CLIENT_ID",
                label="OAuth client ID",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="client_secret",
                env_var="NOTESMCP_GDRIVE_CLIENT_SECRET",
                label="OAuth client secret",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="refresh_token",
                env_var="NOTESMCP_GDRIVE_REFRESH_TOKEN",
                label="OAuth refresh token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="file_id",
                env_var="NOTESMCP_GDRIVE_FILE_ID",
                label="File ID",
                kind="text",
                required=True,
            ),
        ),
    ),
    load_source=load_gdrive,
    sync=SyncPolicy(stale_secs=1800, ratelimit_floor=0),
    family="blob",
)

# In display order (each spec's ``order``); discovery must find the same specs (test_discovery.py).
BUILTINS: tuple[ProviderSpec, ...] = (
    LOCAL_SPEC,
    GITHUB_SPEC,
    NOTION_SPEC,
    AZURE_SPEC,
    TODOIST_SPEC,
    DROPBOX_SPEC,
    S3_SPEC,
    GDRIVE_SPEC,
)

__all__ = [
    "AZURE_SPEC",
    "BUILTINS",
    "DROPBOX_SPEC",
    "GDRIVE_SPEC",
    "GITHUB_SPEC",
    "LOCAL_SPEC",
    "NOTION_SPEC",
    "S3_SPEC",
    "TODOIST_SPEC",
    "check_s3_bucket",
    "check_s3_region",
]
