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
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, cast

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry import source_provider
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import ms_since, parse_iso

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
            key="token",
            env_var="NOTESMCP_DROPBOX_TOKEN",
            label="OAuth refresh token",
            kind="secret",
            required=True,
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
            key="token",
            env_var="NOTESMCP_GDRIVE_TOKEN",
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


class BlobSource:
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
        # that would vanish under `python -O` (F13).
        token = cast(str, creds["token"])
        store = _DropboxStore(
            token=token,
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
        # for mypy (F13).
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

        # validate_required already rejected None — cast narrows for mypy (F13).
        token = cast(str, creds["token"])
        file_id = cast(str, creds["file_id"])
        store = _GoogleDriveStore(
            token=token,
            file_id=file_id,
            request_timeout=_DEFAULT_REQUEST_TIMEOUT,
        )
        return cls(cache=cache, store=store, name="gdrive")

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        async with track_sync(self.name, logger, retriable=(AdapterError, OSError)) as state:
            await self._ensure_open()
            data = await self._store.download()
            if data is not None:
                payload = _parse_payload(data)
                for raw in payload.get("items", []) or []:
                    await self._upsert_item(raw)
                    state.upserted += 1
        if state.result.outcome == "ok":
            self._last_sync_at = datetime.now(UTC)
        self._last_error = state.last_error
        return state.result

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_item_rows(source=self.name)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=len(rows),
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

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Blob storage doesn't push webhooks for individual document deltas.
        return WebhookResult(
            accepted=False,
            triggered_sync=False,
            changed_item_ids=[],
            detail=f"{self.name} source has no webhook",
        )

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._store.open()
        self._opened = True

    async def _upsert_item(self, raw: dict[str, Any]) -> None:
        external_id = str(raw["id"])
        existing = await self._cache.get_item_by_external(source=self.name, external_id=external_id)
        item_id = str(existing["id"]) if existing else str(new_item_id())
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            title=str(raw.get("title", "")),
            body=str(raw.get("body", "")),
            is_task=bool(raw.get("is_task", False)),
            done=bool(raw.get("done", False)),
            done_at=parse_iso(raw.get("done_at")),
            due_at=parse_iso(raw.get("due_at")),
            snoozed_until=parse_iso(raw.get("snoozed_until")),
            project_id=raw.get("project_id"),
            assigned_to_me=False,
            archived=bool(raw.get("archived", False)),
            created_at=parse_iso(raw.get("created_at")),
            updated_at=parse_iso(raw.get("updated_at")),
        )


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


# Thin per-backend wrappers so each blob backend registers with its own
# CREDENTIAL_SCHEMA and an async ``from_credentials`` classmethod, matching the
# SourceProvider conformance contract every other source satisfies. They are
# instance-thin: the heavy lifting stays on ``BlobSource``; constructing one
# returns a configured ``BlobSource`` rather than a subclass instance.
@source_provider(name=SourceName.DROPBOX.value, title="Dropbox")
class DropboxSource(BlobSource):
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = DROPBOX_CREDENTIAL_SCHEMA

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        return await BlobSource.from_credentials_dropbox(cache=cache, creds=creds)


@source_provider(name=SourceName.S3.value, title="Amazon S3")
class S3Source(BlobSource):
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = S3_CREDENTIAL_SCHEMA

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> BlobSource:
        return await BlobSource.from_credentials_s3(cache=cache, creds=creds)


@source_provider(name=SourceName.GDRIVE.value, title="Google Drive")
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
