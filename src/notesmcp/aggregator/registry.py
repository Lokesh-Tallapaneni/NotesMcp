"""Source registry — name → factory → SourceProvider.

Each source's factory takes (cache, settings) and returns an instance
implementing SourceProvider. Adding a new source is a one-line edit to
_FACTORIES.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.errors import ConfigError

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings


SourceFactory = Callable[["UnifiedCache", "Settings"], Awaitable[SourceProvider]]


async def _build_local(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.local import LocalSource

    return LocalSource(cache=cache)


async def _build_github(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.github import GitHubSource

    return GitHubSource(cache=cache, settings=settings)


async def _build_notion(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.notion import NotionSource

    return NotionSource(cache=cache, settings=settings)


async def _build_azure(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.azure import AzureSource

    return AzureSource(cache=cache, settings=settings)


async def _build_todoist(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.todoist import TodoistSource

    return TodoistSource(cache=cache, settings=settings)


async def _build_blob(cache: UnifiedCache, settings: Settings) -> SourceProvider:
    from notesmcp.sources.blob import BlobSource

    store = _build_blob_store(settings)
    return BlobSource(cache=cache, settings=settings, store=store)


def _build_blob_store(settings: Settings):  # type: ignore[no-untyped-def]
    """Pick the configured Dropbox/S3/GDrive store from settings."""
    from notesmcp.adapters.blob._store import _BlobStore
    from notesmcp.adapters.blob.dropbox_store import _DropboxStore
    from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore
    from notesmcp.adapters.blob.s3_store import _S3Store

    backend = settings.storage_backend
    store: _BlobStore
    if backend == "dropbox":
        if not settings.dropbox_token:
            raise ValueError(
                "source=blob with storage_backend=dropbox requires NOTESMCP_DROPBOX_TOKEN"
            )
        store = _DropboxStore(
            token=settings.dropbox_token,
            path=settings.dropbox_path,
            request_timeout=settings.blob_request_timeout,
        )
    elif backend == "s3":
        missing = [
            n
            for n, v in (
                ("NOTESMCP_S3_BUCKET", settings.s3_bucket),
                ("NOTESMCP_S3_REGION", settings.s3_region),
                ("NOTESMCP_S3_ACCESS_KEY_ID", settings.s3_access_key_id),
                ("NOTESMCP_S3_SECRET_ACCESS_KEY", settings.s3_secret_access_key),
            )
            if not v
        ]
        if missing:
            raise ValueError(f"source=blob with storage_backend=s3 requires {', '.join(missing)}")
        assert settings.s3_bucket and settings.s3_region
        assert settings.s3_access_key_id and settings.s3_secret_access_key
        store = _S3Store(
            bucket=settings.s3_bucket,
            key=settings.s3_key,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            request_timeout=settings.blob_request_timeout,
        )
    elif backend == "gdrive":
        if not (settings.gdrive_token and settings.gdrive_file_id):
            raise ValueError(
                "source=blob with storage_backend=gdrive requires "
                "NOTESMCP_GDRIVE_TOKEN and NOTESMCP_GDRIVE_FILE_ID"
            )
        store = _GoogleDriveStore(
            token=settings.gdrive_token,
            file_id=settings.gdrive_file_id,
            request_timeout=settings.blob_request_timeout,
        )
    else:
        raise ValueError(
            f"source=blob requires storage_backend in {{dropbox, s3, gdrive}}, got {backend!r}"
        )
    return store


_FACTORIES: dict[str, SourceFactory] = {
    "local": _build_local,
    "github": _build_github,
    "notion": _build_notion,
    "azure": _build_azure,
    "todoist": _build_todoist,
    "blob": _build_blob,
}


async def build_sources(
    *, names: list[str], cache: UnifiedCache, settings: Settings
) -> dict[str, SourceProvider]:
    out: dict[str, SourceProvider] = {}
    for name in names:
        if name not in _FACTORIES:
            raise ConfigError(f"unknown source: {name!r}; known: {sorted(_FACTORIES)}")
        out[name] = await _FACTORIES[name](cache, settings)
    return out


__all__ = ["SourceFactory", "build_sources"]
