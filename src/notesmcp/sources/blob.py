"""BlobSource — pulls a dataset JSON from a Dropbox/S3/GoogleDrive blob and
upserts items into UnifiedCache.

Unlike the other remote sources, blob is single-user personal storage: there
is no remote multi-user assignment model, so `assigned_to_me` is always False
and `identity` is unused. The blob payload is the same canonical schema the
legacy BlobAdapter writes (`{"version": 1, "items": [...], ...}`).

Bypasses the legacy `_Cache` and writes straight to the unified `items` table,
matching the pattern used by NotionSource / TodoistSource / AzureSource.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, cast

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.sources._helpers import remove_deleted_upstream, resolve_or_mint
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import ms_since, parse_iso
from notesmcp.sources.base import BaseSource

if TYPE_CHECKING:
    from notesmcp.adapters.blob._store import _BlobStore
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = "blob"
_DOC_VERSION = 1
_DEFAULT_REQUEST_TIMEOUT = 30.0

DROPBOX_CREDENTIAL_SCHEMA = CredentialSchema(
    source="dropbox",
    title="Dropbox",
    fields=(
        CredentialField(
            key="app_key",
            env_var="NOTESMCP_DROPBOX_APP_KEY",
            label="App key",
            kind="text",
            required=True,
        ),
        CredentialField(
            key="app_secret",
            env_var="NOTESMCP_DROPBOX_APP_SECRET",
            label="App secret",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="refresh_token",
            env_var="NOTESMCP_DROPBOX_REFRESH_TOKEN",
            label="OAuth refresh token",
            kind="secret",
            required=True,
            help_text="From the offline OAuth flow (token_access_type=offline) of your app",
        ),
        CredentialField(
            key="path",
            env_var="NOTESMCP_DROPBOX_PATH",
            label="File path",
            kind="text",
            required=False,
            help_text="Defaults to /notesmcp.json",
        ),
    ),
)

S3_CREDENTIAL_SCHEMA = CredentialSchema(
    source="s3",
    title="Amazon S3",
    fields=(
        CredentialField(
            key="bucket",
            env_var="NOTESMCP_S3_BUCKET",
            label="Bucket name",
            kind="text",
            required=True,
        ),
        CredentialField(
            key="region",
            env_var="NOTESMCP_S3_REGION",
            label="Region",
            kind="text",
            required=True,
        ),
        CredentialField(
            key="access_key_id",
            env_var="NOTESMCP_S3_ACCESS_KEY_ID",
            label="Access key ID",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="secret_access_key",
            env_var="NOTESMCP_S3_SECRET_ACCESS_KEY",
            label="Secret access key",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="key",
            env_var="NOTESMCP_S3_KEY",
            label="Object key (path)",
            kind="text",
            required=False,
        ),
    ),
)

GDRIVE_CREDENTIAL_SCHEMA = CredentialSchema(
    source="gdrive",
    title="Google Drive",
    fields=(
        CredentialField(
            key="client_id",
            env_var="NOTESMCP_GDRIVE_CLIENT_ID",
            label="OAuth client ID",
            kind="text",
            required=True,
        ),
        CredentialField(
            key="client_secret",
            env_var="NOTESMCP_GDRIVE_CLIENT_SECRET",
            label="OAuth client secret",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="refresh_token",
            env_var="NOTESMCP_GDRIVE_REFRESH_TOKEN",
            label="OAuth refresh token",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="file_id",
            env_var="NOTESMCP_GDRIVE_FILE_ID",
            label="File ID",
            kind="text",
            required=True,
        ),
    ),
)


class BlobSource(BaseSource):
    is_remote = True

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        settings: Settings | None = None,
        store: _BlobStore,
        name: str = "blob",
    ) -> None:
        self.name = name
        self._cache = cache
        self._settings = settings
        self._store = store
        self._opened = False
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None

    @classmethod
    async def from_credentials_dropbox(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        DROPBOX_CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.adapters.blob.dropbox_store import _DropboxStore

        # validate_required raised CredentialValidationError above if any
        # required field was None — cast narrows for mypy without an assert
        # that would vanish under `python -O`.
        store = _DropboxStore(
            app_key=cast(str, creds["app_key"]),
            app_secret=cast(str, creds["app_secret"]),
            refresh_token=cast(str, creds["refresh_token"]),
            path=creds.get("path") or "/notesmcp.json",
            request_timeout=_DEFAULT_REQUEST_TIMEOUT,
        )
        return cls(cache=cache, store=store, name="dropbox")

    @classmethod
    async def from_credentials_s3(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        S3_CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.adapters.blob.s3_store import _S3Store

        # validate_required already rejected None for these — cast narrows
        # for mypy.
        bucket = cast(str, creds["bucket"])
        region = cast(str, creds["region"])
        access_key_id = cast(str, creds["access_key_id"])
        secret_access_key = cast(str, creds["secret_access_key"])
        store = _S3Store(
            bucket=bucket,
            key=creds.get("key") or "notesmcp.json",
            region=region,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            request_timeout=_DEFAULT_REQUEST_TIMEOUT,
        )
        return cls(cache=cache, store=store, name="s3")

    @classmethod
    async def from_credentials_gdrive(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        GDRIVE_CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore

        # validate_required already rejected None — cast narrows for mypy.
        store = _GoogleDriveStore(
            client_id=cast(str, creds["client_id"]),
            client_secret=cast(str, creds["client_secret"]),
            refresh_token=cast(str, creds["refresh_token"]),
            file_id=cast(str, creds["file_id"]),
            request_timeout=_DEFAULT_REQUEST_TIMEOUT,
        )
        return cls(cache=cache, store=store, name="gdrive")

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        async with track_sync(
            self.name, logger, retriable=(AdapterError, ConfigError, OSError)
        ) as state:
            await self._ensure_open()
            data = await self._store.download()
            if data is not None:
                # Every item is checked before the first write, so a bad file changes nothing.
                rows = _parse_items(_parse_payload(data))
                for row in rows:
                    await self._upsert_item(row)
                    state.upserted += 1
                # The file holds every item, so one that is gone from it was deleted.
                state.deleted += await remove_deleted_upstream(
                    self._cache,
                    source=self.name,
                    present_external_ids=(row["external_id"] for row in rows),
                )
        if state.result.outcome == "ok":
            self._last_sync_at = datetime.now(UTC)
        self._last_error = state.last_error
        return state.result

    async def sync_status(self) -> SourceStatus:
        items_cached = await self._cache.count_items(source=self.name)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=items_cached,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=self._last_error,
            next_retry_after=None,
        )

    @property
    def identity(self) -> str:
        return ""

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": self.name,
            "identity": {
                "store": self._store.name,
                **dict(self._store.identity),
            },
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
            await self._store.download()
        except Exception as e:
            return HealthCheck(
                healthy=False,
                latency_ms=ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    # Blob storage isn't a work-item system; no write-through is supported.
    # mark_done / mark_undone / set_body / set_due are intentionally absent;
    # the aggregator's getattr-based dispatch surfaces ReadOnlyError.

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._store.open()
        self._opened = True

    async def _upsert_item(self, row: dict[str, Any]) -> None:
        item_id = await resolve_or_mint(
            self._cache, source=self.name, external_id=row["external_id"]
        )
        await self._cache.upsert_item(id=item_id, source=self.name, assigned_to_me=False, **row)


def _parse_payload(data: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise AdapterError(backend=_BACKEND, message=f"corrupt blob document: {e}") from e
    if not isinstance(obj, dict):
        raise AdapterError(backend=_BACKEND, message="blob document is not a JSON object")
    version = obj.get("version")
    if version != _DOC_VERSION:
        raise AdapterError(
            backend=_BACKEND,
            message=f"unsupported blob document version: {version!r}",
        )
    return obj


_TIME_FIELDS = ("done_at", "due_at", "snoozed_until", "created_at", "updated_at")
_FLAG_FIELDS = ("is_task", "done", "archived")


def _parse_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate every listed item into ``upsert_item`` fields; any bad item fails them all."""
    listed = payload.get("items", [])
    if listed is None:
        return []
    if not isinstance(listed, list):
        raise AdapterError(backend=_BACKEND, message="blob document items is not a list")
    return [_parse_item(i, raw) for i, raw in enumerate(listed)]


def _parse_item(index: int, raw: Any) -> dict[str, Any]:
    def bad(reason: str) -> AdapterError:
        return AdapterError(backend=_BACKEND, message=f"malformed blob item #{index}: {reason}")

    if not isinstance(raw, dict):
        raise bad("not an object")
    external_id = raw.get("id")
    if isinstance(external_id, bool) or not isinstance(external_id, str | int) or external_id == "":
        raise bad("missing id")
    row: dict[str, Any] = {"external_id": str(external_id)}
    for key in ("title", "body"):
        value = raw.get(key, "")
        if not isinstance(value, str):
            raise bad(f"{key} is not a string")
        row[key] = value
    for key in _FLAG_FIELDS:
        flag = raw.get(key, False)
        if flag not in (True, False, 0, 1):
            raise bad(f"{key} is not a boolean")
        row[key] = bool(flag)
    for key in _TIME_FIELDS:
        value = raw.get(key)
        if value is not None and not isinstance(value, str):
            raise bad(f"{key} is not a timestamp")
        try:
            row[key] = parse_iso(value)
        except ValueError as e:
            raise bad(f"{key} is not a timestamp") from e
    project_id = raw.get("project_id")
    if project_id is not None and not isinstance(project_id, str):
        raise bad("project_id is not a string")
    row["project_id"] = project_id
    return row


# Thin per-backend wrappers so each blob backend registers with its own
# CREDENTIAL_SCHEMA and an async ``from_credentials`` classmethod, matching the
# SourceProvider conformance contract every other source satisfies. They are
# instance-thin: the heavy lifting stays on ``BlobSource``; constructing one
# returns a configured ``BlobSource`` rather than a subclass instance.
class DropboxSource(BlobSource):
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = DROPBOX_CREDENTIAL_SCHEMA

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        return await BlobSource.from_credentials_dropbox(cache=cache, creds=creds)


class S3Source(BlobSource):
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = S3_CREDENTIAL_SCHEMA

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        return await BlobSource.from_credentials_s3(cache=cache, creds=creds)


class GDriveSource(BlobSource):
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = GDRIVE_CREDENTIAL_SCHEMA

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        return await BlobSource.from_credentials_gdrive(cache=cache, creds=creds)


__all__ = [
    "DROPBOX_CREDENTIAL_SCHEMA",
    "GDRIVE_CREDENTIAL_SCHEMA",
    "S3_CREDENTIAL_SCHEMA",
    "BlobSource",
    "DropboxSource",
    "GDriveSource",
    "S3Source",
]
