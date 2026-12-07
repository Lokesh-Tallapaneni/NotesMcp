"""Source registry — name → SourceProvider, backed by the unified registry.

Provider classes come from ``notesmcp.registry`` (one folder per provider under
``notesmcp.sources``). ``build_sources`` resolves a provider's credentials via the
CredentialStore (env-wins), builds its ``ProviderContext`` and constructs it through its
``from_context`` classmethod. Sources whose required credentials are missing
register as ``UnconfiguredSource`` stubs so the UI can render a "needs
configuration" card; the real instance is swapped in by ``rebuild_source()``
once credentials land. A remote source whose saved credentials fail to build is a stub
carrying the error; only the local source failing stops startup.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.core.clock import Clock, load_zone, utc_now
from notesmcp.core.errors import ConfigError, NotesMCPError
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.credentials.resolver import is_source_configured, resolve_all
from notesmcp.providers.context import ProviderContext, provider_logger
from notesmcp.providers.contract import SourceProvider

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore


def provider_context(
    name: str,
    cls: type[SourceProvider],
    *,
    cache: UnifiedCache,
    settings: Settings,
    creds: Mapping[str, str | None],
    clock: Clock = utc_now,
) -> ProviderContext:
    """What provider ``name`` is given: its own rows, settings and credentials, and nothing else."""
    return ProviderContext(
        name=name,
        store=cache.get_source_store(name),
        settings=settings.provider(name),
        creds=MappingProxyType(dict(creds)),
        clock=clock,
        zone=load_zone(settings.timezone),
        logger=provider_logger(cls.__module__, name),
    )


async def build_provider(
    name: str,
    cls: type[SourceProvider],
    *,
    cache: UnifiedCache,
    settings: Settings,
    creds: dict[str, str | None],
    clock: Clock = utc_now,
) -> SourceProvider:
    """Construct provider ``name`` from its context."""
    ctx = provider_context(name, cls, cache=cache, settings=settings, creds=creds, clock=clock)
    return await cls.from_context(ctx)


async def build_sources(
    *,
    names: list[str],
    cache: UnifiedCache,
    settings: Settings,
    credential_store: CredentialStore,
    clock: Clock = utc_now,
) -> dict[str, SourceProvider]:
    """Build a dict of configured ``SourceProvider`` instances by registered name.

    Unknown names raise ``ConfigError``. Sources with missing required
    credentials are returned as ``UnconfiguredSource`` stubs.
    """
    # Imported here: the source modules import aggregator.provider, so a top-level import cycles.
    from notesmcp.adapters.http_base import warm_tls_context
    from notesmcp.sources._catalog import all_sources, get_source

    out: dict[str, SourceProvider] = {}
    for name in names:
        entry = get_source(name)
        if entry is None:
            known = sorted(e.name for e in all_sources())
            raise ConfigError(f"unknown source: {name!r}; known: {known}")
        schema = entry.cls.CREDENTIAL_SCHEMA
        configured = settings.configured_credential
        if not await is_source_configured(
            schema, source=name, store=credential_store, configured=configured
        ):
            out[name] = UnconfiguredSource(name=name, schema=schema)
            continue
        if name == LOCAL_SOURCE:
            creds = await resolve_all(
                schema.fields, source=name, store=credential_store, configured=configured
            )
            out[name] = await build_provider(
                name, entry.cls, cache=cache, settings=settings, creds=creds, clock=clock
            )
            continue
        try:
            creds = await resolve_all(
                schema.fields, source=name, store=credential_store, configured=configured
            )
            await warm_tls_context()
            out[name] = await build_provider(
                name, entry.cls, cache=cache, settings=settings, creds=creds, clock=clock
            )
        except Exception as exc:
            # One bad remote credential must not keep the server and the other sources down.
            logger.exception("source_build_failed", extra={"source": name})
            out[name] = UnconfiguredSource(name=name, schema=schema, error=_build_error(exc))
    return out


def _build_error(exc: Exception) -> str:
    """What the sources page shows: our own errors' text; any other error's text may carry a
    credential or a signed URL, so only its type (the log keeps the rest)."""
    if isinstance(exc, NotesMCPError):
        return str(exc)
    return f"build failed: {type(exc).__name__}"


__all__ = ["build_provider", "build_sources", "provider_context"]
