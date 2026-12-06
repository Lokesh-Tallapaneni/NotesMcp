"""Build a provider's context in tests the way ``build_sources`` does."""

from __future__ import annotations

from collections.abc import Mapping

from notesmcp.aggregator.registry import provider_context
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import Clock, utc_now
from notesmcp.providers.context import ProviderContext
from notesmcp.registry import lookup


def source_context(
    cache: UnifiedCache,
    name: str,
    settings: Settings | None = None,
    *,
    creds: Mapping[str, str | None] | None = None,
    clock: Clock = utc_now,
) -> ProviderContext:
    """``name``'s context; credentials default to what ``settings`` configures for it."""
    settings = settings or Settings(_env_file=None)  # type: ignore[call-arg]
    resolved = settings.provider(name).credentials if creds is None else creds
    return provider_context(
        name,
        lookup.load_source_class(name),
        cache=cache,
        settings=settings,
        creds=resolved,
        clock=clock,
    )
