"""Build a transient source from supplied creds and run its health check.

The trial source is never registered with AggregatorService: this is purely a connectivity probe
used by /settings before persisting credentials. Sources are resolved through the same registry
the aggregator uses, so a new source needs no entry here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.core.errors import ConfigError
from notesmcp.core.models import LOCAL_SOURCE, is_local
from notesmcp.providers.contract import SourceProvider

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.providers.contract import HealthCheck


async def trial_health_check(
    name: str,
    creds: dict[str, str | None],
    *,
    cache: UnifiedCache,
    settings: Settings,
) -> HealthCheck:
    from notesmcp.aggregator.sync import safe_close

    src = await _build_trial_source(name, creds, cache=cache, settings=settings)
    try:
        return await src.health_check()
    finally:
        # A throwaway source: its HTTP client is closed whether the check answered or failed.
        await safe_close(src)


async def _build_trial_source(
    name: str, creds: dict[str, str | None], *, cache: UnifiedCache, settings: Settings
) -> SourceProvider:
    # Imported here: the source modules import the aggregator, so a top-level import cycles.
    from notesmcp.aggregator.build import build_provider
    from notesmcp.sources._catalog import get_source

    # `is_local` accepts legacy aliases for the local source.
    key = LOCAL_SOURCE if is_local(name) else name
    entry = get_source(key)
    if entry is None:
        raise ConfigError(f"unknown source: {name!r}")
    entry.cls.CREDENTIAL_SCHEMA.validate_values(creds)
    return await build_provider(key, entry.cls, cache=cache, settings=settings, creds=creds)


__all__ = ["trial_health_check"]
