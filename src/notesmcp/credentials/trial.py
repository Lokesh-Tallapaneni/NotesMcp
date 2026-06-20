"""Build a transient source from supplied creds and run its health check.

The trial source is never registered with AggregatorService — this is purely
a connectivity probe used by /settings before persisting credentials.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from notesmcp.aggregator.provider import is_local
from notesmcp.core.errors import ConfigError

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import HealthCheck, SourceProvider
    from notesmcp.cache.unified import UnifiedCache


async def trial_health_check(
    name: str,
    creds: dict[str, str | None],
    *,
    cache: UnifiedCache,
) -> HealthCheck:
    src = await _build_trial_source(name, creds, cache=cache)
    return await src.health_check()


async def _build_trial_source(
    name: str, creds: dict[str, str | None], *, cache: UnifiedCache
) -> SourceProvider:
    # SourceProvider Protocol advertises write methods (mark_done / set_body /
    # …) but enforcement is at runtime via getattr; concrete sources omit ops
    # they don't support. `cast` bridges the structural gap for static analysis.
    if is_local(name):
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.local import LocalSource

        return cast(SourceProvider, await LocalSource.from_credentials(cache=cache, creds=creds))
    if name == "github":
        from notesmcp.sources.github import GitHubSource

        return await GitHubSource.from_credentials(cache=cache, creds=creds)
    if name == "notion":
        from notesmcp.sources.notion import NotionSource

        return await NotionSource.from_credentials(cache=cache, creds=creds)
    if name == "azure":
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.azure import AzureSource

        return cast(SourceProvider, await AzureSource.from_credentials(cache=cache, creds=creds))
    if name == "todoist":
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.todoist import TodoistSource

        return cast(SourceProvider, await TodoistSource.from_credentials(cache=cache, creds=creds))
    if name == "dropbox":
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.blob import BlobSource

        return cast(
            SourceProvider, await BlobSource.from_credentials_dropbox(cache=cache, creds=creds)
        )
    if name == "s3":
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.blob import BlobSource

        return cast(SourceProvider, await BlobSource.from_credentials_s3(cache=cache, creds=creds))
    if name == "gdrive":
        from notesmcp.aggregator.provider import SourceProvider
        from notesmcp.sources.blob import BlobSource

        return cast(
            SourceProvider, await BlobSource.from_credentials_gdrive(cache=cache, creds=creds)
        )
    raise ConfigError(f"unknown source: {name!r}")


__all__ = ["trial_health_check"]
