"""Build a transient source from supplied creds and run its health check.

The trial source is never registered with AggregatorService: this is purely a connectivity probe
used by /settings before persisting credentials. Sources are resolved through the same registry
the aggregator uses, so a new source needs no entry here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import SourceName, is_local

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import HealthCheck
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings


async def trial_health_check(
    name: str,
    creds: dict[str, str | None],
    *,
    cache: UnifiedCache,
    settings: Settings,
) -> HealthCheck:
    src = await _build_trial_source(name, creds, cache=cache, settings=settings)
    return await src.health_check()


async def _build_trial_source(
    name: str, creds: dict[str, str | None], *, cache: UnifiedCache, settings: Settings
) -> SourceProvider:
    # Imported here: the source modules import the aggregator, so a top-level import cycles.
    from notesmcp.sources._registry import get_source

    # `is_local` accepts legacy aliases for the local source.
    key = SourceName.LOCAL.value if is_local(name) else name
    entry = get_source(key)
    if entry is None:
        raise ConfigError(f"unknown source: {name!r}")
    entry.cls.CREDENTIAL_SCHEMA.validate_values(creds)
    source: SourceProvider = await entry.cls.from_credentials(
        cache=cache, creds=creds, settings=settings
    )
    return source


__all__ = ["trial_health_check"]
