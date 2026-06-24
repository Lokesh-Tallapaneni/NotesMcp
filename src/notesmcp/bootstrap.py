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
from notesmcp.credentials.master_key import MasterKey, load_or_generate
from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)


# Legacy single-backend names that map to the new "local" aggregator source.
_LEGACY_LOCAL_BACKENDS = frozenset({"sqlite", "postgres"})
# Legacy 'blob' splits by storage_backend into a concrete blob source name.
_BLOB_BACKEND_TO_SOURCE = {"dropbox": "dropbox", "s3": "s3", "gdrive": "gdrive"}
# Default when neither NOTESMCP_SOURCES nor a legacy backend env is set: register
# all sources so the dashboard shows every card. Unconfigured ones are stubs.
_ALL_SOURCES: tuple[str, ...] = (
    "local",
    "github",
    "notion",
    "azure",
    "todoist",
    "dropbox",
    "s3",
    "gdrive",
)


def _rewrite_legacy_blob(name: str, settings: Settings) -> str:
    if name != "blob":
        return name
    target = _BLOB_BACKEND_TO_SOURCE.get(settings.storage_backend)
    if target is None:
        raise ConfigError(
            f"cannot resolve legacy 'blob' source: NOTESMCP_STORAGE_BACKEND must be "
            f"one of dropbox/s3/gdrive (got {settings.storage_backend!r})"
        )
    logger.info("legacy_blob_source_split", extra={"resolved_to": target})
    return target


def _resolve_source_names(settings: Settings) -> list[str]:
    """Resolve enabled source names from config.

    Precedence: explicit NOTESMCP_SOURCES > synth from NOTESMCP_STORAGE_BACKEND.
    Legacy 'sqlite'/'postgres' map to 'local'; legacy 'blob' splits to
    dropbox/s3/gdrive via storage_backend.
    """
    if settings.sources:
        # Settings.storage_backend has a default ("sqlite"), so check the env
        # directly to detect a user-supplied value. Both set is a misconfiguration.
        if "NOTESMCP_STORAGE_BACKEND" in os.environ:
            raise ConfigError(
                f"NOTESMCP_SOURCES is set ({settings.sources!r}) but NOTESMCP_STORAGE_BACKEND "
                f"is also set ({settings.storage_backend!r}). Pick one — they conflict."
            )
        names = [s.strip() for s in settings.sources.split(",") if s.strip()]
        return [_rewrite_legacy_blob(n, settings) for n in names]
    backend = settings.storage_backend
    backend_set = "NOTESMCP_STORAGE_BACKEND" in os.environ
    if backend in _LEGACY_LOCAL_BACKENDS:
        if not backend_set:
            # Default Settings.storage_backend is "sqlite" — treat it as "no
            # explicit user choice" and register every source as a stub.
            return list(_ALL_SOURCES)
        return ["local"]
    if backend in _BLOB_BACKEND_TO_SOURCE:
        return [_BLOB_BACKEND_TO_SOURCE[backend]]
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
        from notesmcp.adapters.blob import BlobAdapter

        assert settings.dropbox_token is not None
        adapter = BlobAdapter.for_store(
            "dropbox",
            cache_path=settings.blob_cache_path,
            token=settings.dropbox_token,
            path=settings.dropbox_path,
            request_timeout=settings.blob_request_timeout,
        )
    elif settings.storage_backend == "s3":
        from notesmcp.adapters.blob import BlobAdapter

        assert settings.s3_bucket is not None
        assert settings.s3_region is not None
        assert settings.s3_access_key_id is not None
        assert settings.s3_secret_access_key is not None
        adapter = BlobAdapter.for_store(
            "s3",
            cache_path=settings.blob_cache_path,
            bucket=settings.s3_bucket,
            key=settings.s3_key,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            request_timeout=settings.blob_request_timeout,
        )
    elif settings.storage_backend == "gdrive":
        from notesmcp.adapters.blob import BlobAdapter

        assert settings.gdrive_token is not None
        assert settings.gdrive_file_id is not None
        adapter = BlobAdapter.for_store(
            "gdrive",
            cache_path=settings.blob_cache_path,
            token=settings.gdrive_token,
            file_id=settings.gdrive_file_id,
            request_timeout=settings.blob_request_timeout,
        )
    else:
        raise ConfigError(f"unknown storage_backend: {settings.storage_backend!r}")
    await adapter.open()
    await adapter.migrate()
    logger.info("opened adapter", extra={"backend": settings.storage_backend})
    return adapter


async def build_service(settings: Settings) -> tuple[AggregatorService, MasterKey]:
    cache = UnifiedCache(path=str(settings.sqlite_path))
    await cache.open()
    await cache.migrate()
    master_key = load_or_generate()
    credential_store = CredentialStore(cache=cache, master_key=master_key.value)
    names = _resolve_source_names(settings)
    sources = await build_sources(
        names=names, cache=cache, settings=settings, credential_store=credential_store
    )
    logger.info(
        "opened aggregator",
        extra={
            "sources": names,
            "credential_store_locked": credential_store.is_locked,
            "master_key_source": master_key.source,
        },
    )
    svc = AggregatorService(
        cache=cache,
        sources=sources,
        settings=settings,
        credential_store=credential_store,
    )
    return svc, master_key
