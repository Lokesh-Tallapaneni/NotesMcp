"""Source registry — name → factory → SourceProvider.

Each factory resolves credentials via the CredentialStore (env-wins) and
constructs the source through its `from_credentials*` classmethod. Sources
whose required credentials are missing register as UnconfiguredSource stubs
so the UI can render a "needs configuration" card; the real instance is
swapped in by rebuild_source() once credentials land.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, cast

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.resolver import is_source_configured, resolve_all
from notesmcp.credentials.schema import CredentialSchema

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore


SourceFactory = Callable[
    ["UnifiedCache", "Settings", "CredentialStore"],
    Awaitable[SourceProvider],
]

_RealFactory = Callable[[dict[str, str | None]], Awaitable[SourceProvider]]


async def _build_configured_or_stub(
    name: str,
    schema: CredentialSchema,
    real_factory: _RealFactory,
    *,
    store: CredentialStore,
) -> SourceProvider:
    if not await is_source_configured(schema, source=name, store=store):
        return UnconfiguredSource(name=name, schema=schema)
    creds = await resolve_all(schema.fields, source=name, store=store)
    return await real_factory(creds)


async def _build_local(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.local import LocalSource

    return await LocalSource.from_credentials(cache=cache, creds={})


async def _build_github(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.github import GitHubSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return await GitHubSource.from_credentials(cache=cache, creds=creds)

    return await _build_configured_or_stub(
        "github", GitHubSource.CREDENTIAL_SCHEMA, make, store=store
    )


async def _build_notion(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.notion import NotionSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return await NotionSource.from_credentials(cache=cache, creds=creds)

    return await _build_configured_or_stub(
        "notion", NotionSource.CREDENTIAL_SCHEMA, make, store=store
    )


async def _build_azure(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.azure import AzureSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return await AzureSource.from_credentials(cache=cache, creds=creds)

    return await _build_configured_or_stub(
        "azure", AzureSource.CREDENTIAL_SCHEMA, make, store=store
    )


async def _build_todoist(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.todoist import TodoistSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return await TodoistSource.from_credentials(cache=cache, creds=creds)

    return await _build_configured_or_stub(
        "todoist", TodoistSource.CREDENTIAL_SCHEMA, make, store=store
    )


async def _build_dropbox(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    # BlobSource keeps three module-level schemas (one per blob backend), so it does not
    # expose a single class-level CREDENTIAL_SCHEMA. The registry picks the right schema.
    from notesmcp.sources.blob import DROPBOX_CREDENTIAL_SCHEMA, BlobSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return cast(
            SourceProvider, await BlobSource.from_credentials_dropbox(cache=cache, creds=creds)
        )

    return await _build_configured_or_stub("dropbox", DROPBOX_CREDENTIAL_SCHEMA, make, store=store)


async def _build_s3(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.blob import S3_CREDENTIAL_SCHEMA, BlobSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return cast(SourceProvider, await BlobSource.from_credentials_s3(cache=cache, creds=creds))

    return await _build_configured_or_stub("s3", S3_CREDENTIAL_SCHEMA, make, store=store)


async def _build_gdrive(
    cache: UnifiedCache, settings: Settings, store: CredentialStore
) -> SourceProvider:
    from notesmcp.sources.blob import GDRIVE_CREDENTIAL_SCHEMA, BlobSource

    async def make(creds: dict[str, str | None]) -> SourceProvider:
        return cast(
            SourceProvider, await BlobSource.from_credentials_gdrive(cache=cache, creds=creds)
        )

    return await _build_configured_or_stub("gdrive", GDRIVE_CREDENTIAL_SCHEMA, make, store=store)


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
