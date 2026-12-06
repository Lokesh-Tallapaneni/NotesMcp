"""Source registry — name → SourceProvider, backed by the unified registry.

Source classes are listed in ``notesmcp.sources._registry``.
``build_sources`` looks the name up there, resolves its credentials
via the CredentialStore (env-wins), and constructs the source through its
``from_credentials`` classmethod. Sources whose required credentials are missing
register as ``UnconfiguredSource`` stubs so the UI can render a "needs
configuration" card; the real instance is swapped in by ``rebuild_source()``
once credentials land. A remote source whose saved credentials fail to build is a stub
carrying the error; only the local source failing stops startup.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.credentials.resolver import is_source_configured, resolve_all

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore


async def build_sources(
    *,
    names: list[str],
    cache: UnifiedCache,
    settings: Settings,
    credential_store: CredentialStore,
) -> dict[str, SourceProvider]:
    """Build a dict of configured ``SourceProvider`` instances by registered name.

    Unknown names raise ``ConfigError``. Sources with missing required
    credentials are returned as ``UnconfiguredSource`` stubs.
    """
    # Imported here: the source modules import aggregator.provider, so a top-level import cycles.
    from notesmcp.adapters._http_base import warm_tls_context
    from notesmcp.sources._registry import all_sources, get_source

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
            out[name] = await entry.cls.from_credentials(
                cache=cache, creds=creds, settings=settings
            )
            continue
        try:
            creds = await resolve_all(
                schema.fields, source=name, store=credential_store, configured=configured
            )
            await warm_tls_context()
            out[name] = await entry.cls.from_credentials(
                cache=cache, creds=creds, settings=settings
            )
        except Exception as exc:
            # One bad remote credential must not keep the server and the other sources down.
            logger.exception("source_build_failed", extra={"source": name})
            out[name] = UnconfiguredSource(name=name, schema=schema, error=str(exc))
    return out


__all__ = ["build_sources"]
