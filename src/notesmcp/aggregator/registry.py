"""Source registry — name → factory → SourceProvider.

Each factory resolves credentials via the CredentialStore (env-wins) and
constructs the source through its `from_credentials*` classmethod. Adding
a new source is a one-line edit to _FACTORIES.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, cast

from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.resolver import resolve_all

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore


SourceFactory = Callable[
    ["UnifiedCache", "Settings", "CredentialStore"],
    Awaitable[SourceProvider],
]


async def _build_local(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.local import LocalSource

    return await LocalSource.from_credentials(cache=cache, creds={})


async def _build_github(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.github import GitHubSource

    creds = await resolve_all(GitHubSource.CREDENTIAL_SCHEMA.fields, source="github", store=store)
    return await GitHubSource.from_credentials(cache=cache, creds=creds)


async def _build_notion(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.notion import NotionSource

    creds = await resolve_all(NotionSource.CREDENTIAL_SCHEMA.fields, source="notion", store=store)
    return await NotionSource.from_credentials(cache=cache, creds=creds)


async def _build_azure(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.azure import AzureSource

    creds = await resolve_all(AzureSource.CREDENTIAL_SCHEMA.fields, source="azure", store=store)
    return await AzureSource.from_credentials(cache=cache, creds=creds)


async def _build_todoist(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.todoist import TodoistSource

    creds = await resolve_all(TodoistSource.CREDENTIAL_SCHEMA.fields, source="todoist", store=store)
    return await TodoistSource.from_credentials(cache=cache, creds=creds)


async def _build_dropbox(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.blob import DROPBOX_CREDENTIAL_SCHEMA, BlobSource

    creds = await resolve_all(DROPBOX_CREDENTIAL_SCHEMA.fields, source="dropbox", store=store)
    # BlobSource keeps three module-level schemas (one per blob backend), so it does not
    # expose a single class-level CREDENTIAL_SCHEMA. The registry picks the right schema.
    return cast(SourceProvider, await BlobSource.from_credentials_dropbox(cache=cache, creds=creds))


async def _build_s3(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.blob import S3_CREDENTIAL_SCHEMA, BlobSource

    creds = await resolve_all(S3_CREDENTIAL_SCHEMA.fields, source="s3", store=store)
    return cast(SourceProvider, await BlobSource.from_credentials_s3(cache=cache, creds=creds))


async def _build_gdrive(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.blob import GDRIVE_CREDENTIAL_SCHEMA, BlobSource

    creds = await resolve_all(GDRIVE_CREDENTIAL_SCHEMA.fields, source="gdrive", store=store)
    return cast(SourceProvider, await BlobSource.from_credentials_gdrive(cache=cache, creds=creds))


_FACTORIES: dict[str, SourceFactory] = {
    "local": _build_local,
    "github": _build_github,
    "notion": _build_notion,
    "azure": _build_azure,
    "todoist": _build_todoist,
    "dropbox": _build_dropbox,
    "s3": _build_s3,
    "gdrive": _build_gdrive,
}


async def build_sources(
    *,
    names: list[str],
    cache: UnifiedCache,
    settings: Settings,
    credential_store: CredentialStore,
) -> dict[str, SourceProvider]:
    out: dict[str, SourceProvider] = {}
    for name in names:
        if name not in _FACTORIES:
            raise ConfigError(f"unknown source: {name!r}; known: {sorted(_FACTORIES)}")
        out[name] = await _FACTORIES[name](cache, settings, credential_store)
    return out


__all__ = ["SourceFactory", "build_sources"]
