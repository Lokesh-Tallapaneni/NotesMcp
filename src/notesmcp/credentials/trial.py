"""Build a transient source from supplied creds and run its health check.

The trial source is never registered with AggregatorService — this is purely
a connectivity probe used by /settings before persisting credentials.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, cast

from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import SourceName, is_local
from notesmcp.sources.azure import AzureSource
from notesmcp.sources.blob import BlobSource
from notesmcp.sources.github import GitHubSource
from notesmcp.sources.local import LocalSource
from notesmcp.sources.notion import NotionSource
from notesmcp.sources.todoist import TodoistSource

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import HealthCheck
    from notesmcp.cache.unified import UnifiedCache


# F7: declarative registry of trial-source factories. Each entry maps a
# source name (or the SourceName enum value) to an async factory that turns
# credentials into a live SourceProvider. Adding a backend = adding one
# entry to this dict; the dispatcher below stays untouched.
_TrialFactory = Callable[["UnifiedCache", dict[str, str | None]], Awaitable[SourceProvider]]


async def _local_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(SourceProvider, await LocalSource.from_credentials(cache=cache, creds=creds))


async def _github_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return await GitHubSource.from_credentials(cache=cache, creds=creds)


async def _notion_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return await NotionSource.from_credentials(cache=cache, creds=creds)


async def _azure_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(SourceProvider, await AzureSource.from_credentials(cache=cache, creds=creds))


async def _todoist_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(SourceProvider, await TodoistSource.from_credentials(cache=cache, creds=creds))


async def _dropbox_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(
        SourceProvider, await BlobSource.from_credentials_dropbox(cache=cache, creds=creds)
    )


async def _s3_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(SourceProvider, await BlobSource.from_credentials_s3(cache=cache, creds=creds))


async def _gdrive_factory(cache: UnifiedCache, creds: dict[str, str | None]) -> SourceProvider:
    return cast(SourceProvider, await BlobSource.from_credentials_gdrive(cache=cache, creds=creds))


_TRIAL_FACTORIES: Mapping[str, _TrialFactory] = {
    SourceName.LOCAL.value: _local_factory,
    SourceName.GITHUB.value: _github_factory,
    SourceName.NOTION.value: _notion_factory,
    SourceName.AZURE.value: _azure_factory,
    SourceName.TODOIST.value: _todoist_factory,
    SourceName.DROPBOX.value: _dropbox_factory,
    SourceName.S3.value: _s3_factory,
    SourceName.GDRIVE.value: _gdrive_factory,
}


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
    # F7: single table lookup instead of an 8-branch if/elif. The `is_local`
    # check stays because SourceName.LOCAL is the canonical form and callers
    # may pass either the enum value or a legacy alias.
    key = SourceName.LOCAL.value if is_local(name) else name
    factory = _TRIAL_FACTORIES.get(key)
    if factory is None:
        raise ConfigError(f"unknown source: {name!r}")
    return await factory(cache, creds)


__all__ = ["trial_health_check"]
