"""Storage-adapter + aggregator wiring — shared by every entry mode.

Callers: ``notesmcp.entrypoint`` (all three CLI modes), ``notesmcp.doctor``
(config dump + migrations), and web/mcp tests that spin up an app around
a real ``AggregatorService``. Nothing in here decides transport, argparse,
or event-loop policy — that's ``entrypoint``'s job.

``build_service(settings) → (AggregatorService, MasterKey)`` opens the unified cache on the
configured database (``cache_for``), loads or generates the master key, wires the credential
store, and fans out through ``notesmcp.aggregator.build_sources`` — returning the aggregator ready
to serve, and the master key so the entry point can install it on
``app.state``.
"""

from __future__ import annotations

import functools
import logging

from notesmcp.aggregator import AggregatorService, build_sources
from notesmcp.aggregator._stub import is_unconfigured
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.master_key import MasterKey, load_or_generate
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.services import automation_delivery

logger = logging.getLogger(__name__)


_BLOB_FAMILY = "blob"


def resolve_source_names(settings: Settings) -> list[str]:
    """The enabled sources: NOTESMCP_SOURCES, else every registered one (unconfigured as cards)."""
    if not settings.sources:
        return list(lookup.names())
    names = [s.strip() for s in settings.sources.split(",") if s.strip()]
    if _BLOB_FAMILY in names:
        members = ", ".join(n for n in lookup.names() if lookup.family(n) == _BLOB_FAMILY)
        raise ConfigError(
            f"NOTESMCP_SOURCES names 'blob', which is no longer read: name the store ({members})"
        )
    return _known(names)


def _known(names: list[str]) -> list[str]:
    """``names`` unchanged; an unregistered one is a ConfigError before anything is opened."""
    for name in names:
        if not lookup.is_registered(name):
            raise ConfigError(f"unknown source: {name!r}; known: {sorted(lookup.names())}")
    return names


def cache_for(settings: Settings, *, serving: bool = False) -> UnifiedCache:
    """The cache on the configured database (NOTESMCP_DATABASE_URL), not opened yet.

    Only the server that will serve (``serving``, the web server) asks a running one to hand
    a Postgres database over; a one-off command (doctor, backup, a stdio session) is refused
    while one runs, so it never pauses the server it cannot replace.
    """
    return UnifiedCache.open_url(
        settings.database(),
        attachments_path=settings.attachments_path,
        pool_max=settings.database_pool_max,
        handoff_wait_s=settings.database_handoff_wait_s if serving else 0,
        keep_migration_backups=settings.migration_backups_keep,
    )


async def build_service(
    settings: Settings, *, serving: bool = False
) -> tuple[AggregatorService, MasterKey]:
    names = resolve_source_names(settings)
    cache = cache_for(settings, serving=serving)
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
    await cache.records.prune_record_events()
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
    # Automation delivery renders templates in services, which build on the aggregator.
    svc.use_automation_runner(functools.partial(automation_delivery.deliver_due, svc))
    await svc.restore_sync_states()
    return svc, master_key
