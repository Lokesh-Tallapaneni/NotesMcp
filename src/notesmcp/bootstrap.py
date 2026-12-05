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

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.aggregator import AggregatorService, build_sources
from notesmcp.aggregator._stub import is_unconfigured
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import ALL_SOURCE_NAMES, SourceName
from notesmcp.core.ports import StorageAdapter
from notesmcp.credentials.master_key import MasterKey, load_or_generate
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources._adapters import require_setting
from notesmcp.sources._registry import get_source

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


async def build_adapter(settings: Settings) -> StorageAdapter:
    backend = settings.storage_backend
    # sqlite/postgres are local-storage backends; every other value names a source whose
    # registry entry knows how to build its single-backend adapter.
    if backend == "sqlite":
        adapter: StorageAdapter = SQLiteAdapter(path=settings.sqlite_path)
    elif backend == "postgres":
        adapter = PostgresAdapter(
            url=require_setting(settings, "postgres_url", backend),
            pool_min=settings.postgres_pool_min,
            pool_max=settings.postgres_pool_max,
        )
    else:
        entry = get_source(backend)
        if entry is None or entry.adapter_factory is None:
            raise ConfigError(f"unknown storage_backend: {backend!r}")
        adapter = entry.adapter_factory(settings)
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
    cache = UnifiedCache(
        path=str(settings.sqlite_path),
        attachments_path=settings.attachments_path,
        keep_migration_backups=settings.migration_backups_keep,
    )
    await cache.open()
    await cache.migrate()
    await reconcile_staged_rotation(CredentialStore(cache=cache, master_key=None))
    master_key = load_or_generate()
    credential_store = CredentialStore(cache=cache, master_key=master_key.value)
    names = _resolve_source_names(settings)
    sources = await build_sources(
        names=names, cache=cache, settings=settings, credential_store=credential_store
    )
    logger.info(
        "opened aggregator",
        extra={
            "sources": [n for n in names if not is_unconfigured(sources.get(n))],
            "needs_setup": [n for n in names if is_unconfigured(sources.get(n))],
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
    await svc.restore_sync_states()
    return svc, master_key
