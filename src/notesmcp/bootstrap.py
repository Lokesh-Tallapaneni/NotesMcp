from __future__ import annotations

import logging
import os

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.ports import StorageAdapter

logger = logging.getLogger(__name__)


# Legacy single-backend names that map to the new "local" aggregator source.
_LEGACY_LOCAL_BACKENDS = frozenset({"sqlite", "postgres"})


def _resolve_source_names(settings: Settings) -> list[str]:
    """Resolve enabled source names from config.

    Precedence: explicit NOTESMCP_SOURCES > synth from NOTESMCP_STORAGE_BACKEND.
    Legacy 'sqlite' and 'postgres' map to 'local' since they are storage,
    not aggregator-style sources.
    """
    if settings.sources:
        # Settings.storage_backend has a default ("sqlite"), so check the env
        # directly to detect a user-supplied value.
        if "NOTESMCP_STORAGE_BACKEND" in os.environ:
            logger.warning("legacy_backend_ignored", extra={"backend": settings.storage_backend})
        return [s.strip() for s in settings.sources.split(",") if s.strip()]
    backend = settings.storage_backend
    if backend in _LEGACY_LOCAL_BACKENDS:
        return ["local"]
    return [backend]


async def build_adapter(settings: Settings) -> StorageAdapter:
    if settings.storage_backend == "sqlite":
        adapter: StorageAdapter = SQLiteAdapter(path=settings.sqlite_path)
    elif settings.storage_backend == "postgres":
        assert settings.postgres_url is not None  # validated by Settings
        adapter = PostgresAdapter(
            url=settings.postgres_url,
            pool_min=settings.postgres_pool_min,
            pool_max=settings.postgres_pool_max,
        )
    elif settings.storage_backend == "github":
        from notesmcp.adapters.github import GitHubAdapter

        assert settings.github_token is not None  # validated by Settings
        assert settings.github_owner is not None
        assert settings.github_repo is not None
        adapter = GitHubAdapter(
            token=settings.github_token,
            owner=settings.github_owner,
            repo=settings.github_repo,
            cache_path=settings.github_cache_path,
            request_timeout=settings.github_request_timeout,
        )
    elif settings.storage_backend == "todoist":
        from notesmcp.adapters.todoist import TodoistAdapter

        assert settings.todoist_token is not None  # validated by Settings
        adapter = TodoistAdapter(
            token=settings.todoist_token,
            cache_path=settings.todoist_cache_path,
            request_timeout=settings.todoist_request_timeout,
        )
    elif settings.storage_backend == "azure":
        from notesmcp.adapters.azure import AzureDevOpsAdapter

        assert settings.azure_org is not None
        assert settings.azure_project is not None
        assert settings.azure_token is not None
        adapter = AzureDevOpsAdapter(
            org=settings.azure_org,
            project=settings.azure_project,
            token=settings.azure_token,
            cache_path=settings.azure_cache_path,
            request_timeout=settings.azure_request_timeout,
        )
    elif settings.storage_backend == "notion":
        from notesmcp.adapters.notion import NotionAdapter

        assert settings.notion_token is not None
        assert settings.notion_database_id is not None
        adapter = NotionAdapter(
            token=settings.notion_token,
            database_id=settings.notion_database_id,
            cache_path=settings.notion_cache_path,
            request_timeout=settings.notion_request_timeout,
        )
    elif settings.storage_backend == "dropbox":
        from notesmcp.adapters.blob import DropboxAdapter

        assert settings.dropbox_token is not None
        adapter = DropboxAdapter(
            token=settings.dropbox_token,
            path=settings.dropbox_path,
            cache_path=settings.blob_cache_path,
            request_timeout=settings.blob_request_timeout,
        )
    elif settings.storage_backend == "s3":
        from notesmcp.adapters.blob import S3Adapter

        assert settings.s3_bucket is not None
        assert settings.s3_region is not None
        assert settings.s3_access_key_id is not None
        assert settings.s3_secret_access_key is not None
        adapter = S3Adapter(
            bucket=settings.s3_bucket,
            key=settings.s3_key,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            cache_path=settings.blob_cache_path,
            request_timeout=settings.blob_request_timeout,
        )
    elif settings.storage_backend == "gdrive":
        from notesmcp.adapters.blob import GoogleDriveAdapter

        assert settings.gdrive_token is not None
        assert settings.gdrive_file_id is not None
        adapter = GoogleDriveAdapter(
            token=settings.gdrive_token,
            file_id=settings.gdrive_file_id,
            cache_path=settings.blob_cache_path,
            request_timeout=settings.blob_request_timeout,
        )
    else:
        raise ConfigError(f"unknown storage_backend: {settings.storage_backend!r}")
    await adapter.open()
    await adapter.migrate()
    logger.info("opened adapter", extra={"backend": settings.storage_backend})
    return adapter


async def build_service(settings: Settings) -> AggregatorService:
    cache = UnifiedCache(path=str(settings.sqlite_path))
    await cache.open()
    await cache.migrate()
    names = _resolve_source_names(settings)
    sources = await build_sources(names=names, cache=cache, settings=settings)
    logger.info("opened aggregator", extra={"sources": names})
    return AggregatorService(cache=cache, sources=sources, settings=settings)
