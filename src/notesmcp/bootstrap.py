"""Storage-adapter + aggregator wiring — shared by every entry mode.

Callers: ``notesmcp.entrypoint`` (all three CLI modes), ``notesmcp.doctor``
(config dump + migrations), and web/mcp tests that spin up an app around
a real ``AggregatorService``. Nothing in here decides transport, argparse,
or event-loop policy — that's ``entrypoint``'s job.

Two public builders:

    build_adapter(settings) → StorageAdapter
    build_service(settings) → (AggregatorService, MasterKey)

``build_adapter`` picks the right backend (sqlite / postgres) from
config, fails fast on missing required fields. ``build_service`` layers
on top: opens the unified cache, loads or generates the master key,
wires the credential store, and fans out through
``notesmcp.aggregator.build_sources`` — returning the aggregator ready
to serve, and the master key so the entry point can install it on
``app.state``.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.aggregator import AggregatorService, build_sources
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import ALL_SOURCE_NAMES, SourceName
from notesmcp.core.ports import StorageAdapter
from notesmcp.credentials.master_key import MasterKey, load_or_generate
from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)


# Legacy single-backend names that map to the new "local" aggregator source.
_LEGACY_LOCAL_BACKENDS = frozenset({"sqlite", "postgres"})
# Legacy 'blob' splits by storage_backend into a concrete blob source name.
_BLOB_BACKEND_TO_SOURCE: dict[str, str] = {
    SourceName.DROPBOX.value: SourceName.DROPBOX.value,
    SourceName.S3.value: SourceName.S3.value,
    SourceName.GDRIVE.value: SourceName.GDRIVE.value,
}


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
            return list(ALL_SOURCE_NAMES)
        return [SourceName.LOCAL.value]
    if backend in _BLOB_BACKEND_TO_SOURCE:
        return [_BLOB_BACKEND_TO_SOURCE[backend]]
    return [backend]


def _require(settings: Settings, field: str, backend: str) -> Any:
    """Return a required Settings field or raise ConfigError explaining why.

    F13 replaced the ``assert settings.X is not None`` narrowing dance with
    an explicit error that names the field and the backend, so operators see
    ``postgres_url is required for storage_backend='postgres'`` instead of
    ``AssertionError`` — and the check does not vanish under ``python -O``.
    """
    value = getattr(settings, field)
    if value is None:
        raise ConfigError(f"{field} is required for storage_backend={backend!r}")
    return value


async def build_adapter(settings: Settings) -> StorageAdapter:
    backend = settings.storage_backend
    # Dispatch keyed by the SourceName enum so a rename of "github" → "gh"
    # would surface as one central diff, not eight scattered string edits.
    # sqlite/postgres are local-storage backends (no SourceName member).
    if backend == "sqlite":
        adapter: StorageAdapter = SQLiteAdapter(path=settings.sqlite_path)
    elif backend == "postgres":
        adapter = PostgresAdapter(
            url=_require(settings, "postgres_url", backend),
            pool_min=settings.postgres_pool_min,
            pool_max=settings.postgres_pool_max,
        )
    elif backend == SourceName.GITHUB.value:
        from notesmcp.adapters.github import GitHubAdapter

        adapter = GitHubAdapter(
            token=_require(settings, "github_token", backend),
            owner=_require(settings, "github_owner", backend),
            repo=_require(settings, "github_repo", backend),
            cache_path=settings.github_cache_path,
            request_timeout=settings.github_request_timeout,
        )
    elif backend == SourceName.TODOIST.value:
        from notesmcp.adapters.todoist import TodoistAdapter

        adapter = TodoistAdapter(
            token=_require(settings, "todoist_token", backend),
            cache_path=settings.todoist_cache_path,
            request_timeout=settings.todoist_request_timeout,
        )
    elif backend == SourceName.AZURE.value:
        from notesmcp.adapters.azure import AzureDevOpsAdapter

        adapter = AzureDevOpsAdapter(
            org=_require(settings, "azure_org", backend),
            project=_require(settings, "azure_project", backend),
            token=_require(settings, "azure_token", backend),
            cache_path=settings.azure_cache_path,
            request_timeout=settings.azure_request_timeout,
        )
    elif backend == SourceName.NOTION.value:
        from notesmcp.adapters.notion import NotionAdapter

        adapter = NotionAdapter(
            token=_require(settings, "notion_token", backend),
            database_id=_require(settings, "notion_database_id", backend),
            cache_path=settings.notion_cache_path,
            request_timeout=settings.notion_request_timeout,
        )
    elif backend == SourceName.DROPBOX.value:
        from notesmcp.adapters.blob import BlobAdapter

        adapter = BlobAdapter.for_store(
            SourceName.DROPBOX.value,
            cache_path=settings.blob_cache_path,
            token=_require(settings, "dropbox_token", backend),
            path=settings.dropbox_path,
            request_timeout=settings.blob_request_timeout,
        )
    elif backend == SourceName.S3.value:
        from notesmcp.adapters.blob import BlobAdapter

        adapter = BlobAdapter.for_store(
            SourceName.S3.value,
            cache_path=settings.blob_cache_path,
            bucket=_require(settings, "s3_bucket", backend),
            key=settings.s3_key,
            region=_require(settings, "s3_region", backend),
            access_key_id=_require(settings, "s3_access_key_id", backend),
            secret_access_key=_require(settings, "s3_secret_access_key", backend),
            request_timeout=settings.blob_request_timeout,
        )
    elif backend == SourceName.GDRIVE.value:
        from notesmcp.adapters.blob import BlobAdapter

        adapter = BlobAdapter.for_store(
            SourceName.GDRIVE.value,
            cache_path=settings.blob_cache_path,
            token=_require(settings, "gdrive_token", backend),
            file_id=_require(settings, "gdrive_file_id", backend),
            request_timeout=settings.blob_request_timeout,
        )
    else:
        raise ConfigError(f"unknown storage_backend: {backend!r}")
    await adapter.open()
    await adapter.migrate()
    logger.info("opened adapter", extra={"backend": backend})
    return adapter


async def build_service(settings: Settings) -> tuple[AggregatorService, MasterKey]:
    if settings.storage_backend == "postgres":
        # The server always stores items in the SQLite unified cache; accepting this setting
        # would silently keep the data on local disk while the operator believes it is in Postgres.
        raise ConfigError(
            "storage_backend=postgres is not supported by the running server: items are stored "
            "in a local SQLite file whatever this is set to. Remove NOTESMCP_STORAGE_BACKEND / "
            "NOTESMCP_POSTGRES_URL (see README 'Data store'). `notesmcp --doctor` still checks a "
            "Postgres schema."
        )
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
