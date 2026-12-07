"""Storage-adapter + aggregator wiring — shared by every entry mode.

Callers: ``notesmcp.entrypoint`` (all three CLI modes), ``notesmcp.doctor``
(config dump + migrations), and web/mcp tests that spin up an app around
a real ``AggregatorService``. Nothing in here decides transport, argparse,
or event-loop policy — that's ``entrypoint``'s job.

Two public builders:

    build_adapter(settings) → PostgresAdapter
    build_service(settings) → (AggregatorService, MasterKey)

``build_adapter`` opens the legacy Postgres store for the doctor's schema
check (removed with WP9). ``build_service`` layers
on top: opens the unified cache, loads or generates the master key,
wires the credential store, and fans out through
``notesmcp.aggregator.build_sources`` — returning the aggregator ready
to serve, and the master key so the entry point can install it on
``app.state``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from notesmcp.aggregator import AggregatorService, build_sources
from notesmcp.aggregator._stub import is_unconfigured
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import LEGACY_LOCAL_BACKENDS, Settings, reveal
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.credentials.master_key import MasterKey, load_or_generate
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup

if TYPE_CHECKING:
    from notesmcp.adapters.postgres.adapter import PostgresAdapter

logger = logging.getLogger(__name__)


_BLOB_FAMILY = "blob"


def _blob_source(backend: str) -> str | None:
    """The provider a legacy 'blob' source means: storage_backend when it is in the blob family."""
    if lookup.is_registered(backend) and lookup.family(backend) == _BLOB_FAMILY:
        return backend
    return None


def _rewrite_legacy_blob(name: str, settings: Settings) -> str:
    if name != _BLOB_FAMILY:
        return name
    target = _blob_source(settings.storage_backend)
    if target is None:
        members = "/".join(n for n in lookup.names() if lookup.family(n) == _BLOB_FAMILY)
        raise ConfigError(
            f"cannot resolve legacy 'blob' source: NOTESMCP_STORAGE_BACKEND must be "
            f"one of {members} (got {settings.storage_backend!r})"
        )
    logger.info("legacy_blob_source_split", extra={"resolved_to": target})
    return target


def resolve_source_names(settings: Settings) -> list[str]:
    """Resolve enabled source names from config.

    Precedence: explicit NOTESMCP_SOURCES > synth from NOTESMCP_STORAGE_BACKEND.
    Legacy 'sqlite'/'postgres' map to 'local'; legacy 'blob' splits to
    dropbox/s3/gdrive via storage_backend.
    """
    # storage_backend defaults to "sqlite"; only a value from some settings source is a choice.
    backend_set = "storage_backend" in settings.model_fields_set
    if settings.sources:
        if backend_set:
            raise ConfigError(
                f"NOTESMCP_SOURCES is set ({settings.sources!r}) but NOTESMCP_STORAGE_BACKEND "
                f"is also set ({settings.storage_backend!r}). Pick one — they conflict."
            )
        names = [s.strip() for s in settings.sources.split(",") if s.strip()]
        return _known([_rewrite_legacy_blob(n, settings) for n in names])
    backend = settings.storage_backend
    if backend in LEGACY_LOCAL_BACKENDS:
        if not backend_set:
            # Default Settings.storage_backend is "sqlite" — treat it as "no
            # explicit user choice" and register every source as a stub.
            return list(lookup.names())
        return [LOCAL_SOURCE]
    return _known([backend])


def _known(names: list[str]) -> list[str]:
    """``names`` unchanged; an unregistered one is a ConfigError before anything is opened."""
    for name in names:
        if not lookup.is_registered(name):
            raise ConfigError(f"unknown source: {name!r}; known: {sorted(lookup.names())}")
    return names


async def build_adapter(settings: Settings) -> PostgresAdapter:
    """Open and migrate the legacy Postgres store for the doctor's schema check (until WP9)."""
    backend = settings.storage_backend
    if backend != "postgres":
        raise ConfigError(f"build_adapter only opens storage_backend=postgres, not {backend!r}")
    if not reveal(settings.postgres_url):
        raise ConfigError(f"postgres_url is required for storage_backend={backend!r}")
    try:
        from notesmcp.adapters.postgres.adapter import PostgresAdapter
    except ImportError as e:  # the driver ships in the optional "postgres" extra
        raise ConfigError(
            "the Postgres check needs the postgres extra: pip install 'notesmcp[postgres]'"
        ) from e
    adapter = PostgresAdapter(
        url=reveal(settings.postgres_url),
        pool_min=settings.postgres_pool_min,
        pool_max=settings.postgres_pool_max,
    )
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
    names = resolve_source_names(settings)
    cache = UnifiedCache(
        path=str(settings.sqlite_path),
        attachments_path=settings.attachments_path,
        keep_migration_backups=settings.migration_backups_keep,
    )
    await cache.open()
    try:
        return await _open_service(settings, cache, names)
    except BaseException:
        # An open connection's thread is not a daemon: left open, it keeps the process alive.
        await cache.close()
        raise


async def _open_service(
    settings: Settings, cache: UnifiedCache, names: list[str]
) -> tuple[AggregatorService, MasterKey]:
    await cache.migrate()
    # A short-lived stdio server may never reach the every-200th-write prune.
    await cache.prune_change_log()
    await reconcile_staged_rotation(CredentialStore(cache=cache, master_key=None))
    master_key = load_or_generate()
    credential_store = CredentialStore(cache=cache, master_key=master_key.value)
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
