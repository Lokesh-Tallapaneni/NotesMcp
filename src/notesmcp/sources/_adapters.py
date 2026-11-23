"""Single-backend adapter construction for each remote source, keyed by source name.

``storage_backend`` can name a remote source to run the legacy single-backend mode (and the
``--doctor`` probe). Each factory reads its own settings and raises ``ConfigError`` naming the
missing field, so ``bootstrap.build_adapter`` is one registry lookup rather than a branch per
source. Adapter modules are imported lazily so an unused backend's dependencies never load.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from notesmcp.core.errors import ConfigError
from notesmcp.core.models import SourceName

if TYPE_CHECKING:
    from notesmcp.config import Settings
    from notesmcp.core.ports import StorageAdapter

AdapterFactory = Callable[["Settings"], "StorageAdapter"]


def require_setting(settings: Settings, field: str, backend: str) -> Any:
    """Return a required Settings field or raise ConfigError explaining why.

    The error names the field and the backend (``postgres_url is required for
    storage_backend='postgres'``) and, unlike an assert, survives ``python -O``.
    """
    value = getattr(settings, field)
    if value is None:
        raise ConfigError(f"{field} is required for storage_backend={backend!r}")
    return value


def _github(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.github import GitHubAdapter

    backend = SourceName.GITHUB.value
    return GitHubAdapter(
        token=require_setting(settings, "github_token", backend),
        owner=require_setting(settings, "github_owner", backend),
        repo=require_setting(settings, "github_repo", backend),
        cache_path=settings.github_cache_path,
        request_timeout=settings.github_request_timeout,
    )


def _todoist(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.todoist import TodoistAdapter

    return TodoistAdapter(
        token=require_setting(settings, "todoist_token", SourceName.TODOIST.value),
        cache_path=settings.todoist_cache_path,
        request_timeout=settings.todoist_request_timeout,
    )


def _azure(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.azure import AzureDevOpsAdapter

    backend = SourceName.AZURE.value
    return AzureDevOpsAdapter(
        org=require_setting(settings, "azure_org", backend),
        project=require_setting(settings, "azure_project", backend),
        token=require_setting(settings, "azure_token", backend),
        cache_path=settings.azure_cache_path,
        request_timeout=settings.azure_request_timeout,
    )


def _notion(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.notion import NotionAdapter

    backend = SourceName.NOTION.value
    return NotionAdapter(
        token=require_setting(settings, "notion_token", backend),
        database_id=require_setting(settings, "notion_database_id", backend),
        cache_path=settings.notion_cache_path,
        request_timeout=settings.notion_request_timeout,
    )


def _dropbox(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.blob import BlobAdapter

    backend = SourceName.DROPBOX.value
    return BlobAdapter.for_store(
        backend,
        cache_path=settings.blob_cache_path,
        app_key=require_setting(settings, "dropbox_app_key", backend),
        app_secret=require_setting(settings, "dropbox_app_secret", backend),
        refresh_token=require_setting(settings, "dropbox_refresh_token", backend),
        path=settings.dropbox_path,
        request_timeout=settings.blob_request_timeout,
    )


def _s3(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.blob import BlobAdapter

    backend = SourceName.S3.value
    return BlobAdapter.for_store(
        backend,
        cache_path=settings.blob_cache_path,
        bucket=require_setting(settings, "s3_bucket", backend),
        key=settings.s3_key,
        region=require_setting(settings, "s3_region", backend),
        access_key_id=require_setting(settings, "s3_access_key_id", backend),
        secret_access_key=require_setting(settings, "s3_secret_access_key", backend),
        request_timeout=settings.blob_request_timeout,
    )


def _gdrive(settings: Settings) -> StorageAdapter:
    from notesmcp.adapters.blob import BlobAdapter

    backend = SourceName.GDRIVE.value
    return BlobAdapter.for_store(
        backend,
        cache_path=settings.blob_cache_path,
        client_id=require_setting(settings, "gdrive_client_id", backend),
        client_secret=require_setting(settings, "gdrive_client_secret", backend),
        refresh_token=require_setting(settings, "gdrive_refresh_token", backend),
        file_id=require_setting(settings, "gdrive_file_id", backend),
        request_timeout=settings.blob_request_timeout,
    )


ADAPTER_FACTORIES: dict[str, AdapterFactory] = {
    SourceName.GITHUB.value: _github,
    SourceName.TODOIST.value: _todoist,
    SourceName.AZURE.value: _azure,
    SourceName.NOTION.value: _notion,
    SourceName.DROPBOX.value: _dropbox,
    SourceName.S3.value: _s3,
    SourceName.GDRIVE.value: _gdrive,
}

__all__ = ["ADAPTER_FACTORIES", "AdapterFactory", "require_setting"]
