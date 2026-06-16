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
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from notesmcp.core.ids import new_item_id
from notesmcp.credentials.errors import CredentialValidationError
from notesmcp.credentials.schema import CredentialField, CredentialSchema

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
        CredentialField("token", "NOTESMCP_DROPBOX_TOKEN", "OAuth refresh token", "secret", True),
        CredentialField(
            "path",
            "NOTESMCP_DROPBOX_PATH",
            "File path",
            "text",
            False,
            help_text="Defaults to /notesmcp.json",
        ),
    ),
)

S3_CREDENTIAL_SCHEMA = CredentialSchema(
    source="s3",
    title="Amazon S3",
    fields=(
        CredentialField("bucket", "NOTESMCP_S3_BUCKET", "Bucket name", "text", True),
        CredentialField("region", "NOTESMCP_S3_REGION", "Region", "text", True),
        CredentialField(
            "access_key_id", "NOTESMCP_S3_ACCESS_KEY_ID", "Access key ID", "secret", True
        ),
        CredentialField(
            "secret_access_key",
            "NOTESMCP_S3_SECRET_ACCESS_KEY",
            "Secret access key",
            "secret",
            True,
        ),
        CredentialField("key", "NOTESMCP_S3_KEY", "Object key (path)", "text", False),
    ),
)

GDRIVE_CREDENTIAL_SCHEMA = CredentialSchema(
    source="gdrive",
    title="Google Drive",
    fields=(
        CredentialField("token", "NOTESMCP_GDRIVE_TOKEN", "OAuth refresh token", "secret", True),
        CredentialField("file_id", "NOTESMCP_GDRIVE_FILE_ID", "File ID", "text", True),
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
        cls._require(DROPBOX_CREDENTIAL_SCHEMA, creds)
        from notesmcp.adapters.blob.dropbox_store import _DropboxStore

        token = creds["token"]
        assert token is not None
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
        cls._require(S3_CREDENTIAL_SCHEMA, creds)
        from notesmcp.adapters.blob.s3_store import _S3Store

        bucket = creds["bucket"]
        region = creds["region"]
        access_key_id = creds["access_key_id"]
        secret_access_key = creds["secret_access_key"]
        assert bucket and region and access_key_id and secret_access_key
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
        cls._require(GDRIVE_CREDENTIAL_SCHEMA, creds)
        from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore

        token = creds["token"]
        file_id = creds["file_id"]
        assert token and file_id
        store = _GoogleDriveStore(
            token=token,
            file_id=file_id,
            request_timeout=_DEFAULT_REQUEST_TIMEOUT,
        )
        return cls(cache=cache, store=store, name="gdrive")

    @staticmethod
    def _require(schema: CredentialSchema, creds: dict[str, str | None]) -> None:
        for f in schema.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source=schema.source,
                    field=f.key,
                )

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        t0 = datetime.now(UTC)
        upserted = 0
        try:
            await self._ensure_open()
            data = await self._store.download()
            if data is None:
                self._last_sync_at = datetime.now(UTC)
                self._last_error = None
                return SyncResult(
                    items_upserted=0,
                    items_deleted=0,
                    duration_ms=_ms_since(t0),
                    outcome="ok",
                )
            payload = _parse_payload(data)
            for raw in payload.get("items", []) or []:
                await self._upsert_item(raw)
                upserted += 1
        except (AdapterError, OSError) as e:
            self._last_error = f"{type(e).__name__}: {e}"
            logger.exception("blob sync failed")
            return SyncResult(
                items_upserted=upserted,
                items_deleted=0,
                duration_ms=_ms_since(t0),
                outcome="failed",
                error=self._last_error,
            )
        self._last_sync_at = datetime.now(UTC)
        self._last_error = None
        return SyncResult(
            items_upserted=upserted,
            items_deleted=0,
            duration_ms=_ms_since(t0),
            outcome="ok",
        )

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_items_raw(source=self.name)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=len(rows),
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=self._last_error,
            next_retry_after=None,
        )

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
                latency_ms=_ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=_ms_since(t0), exc_class=None)

    # Blob storage isn't a work-item system; no write-through is supported.
    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        raise NotImplementedError

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        raise NotImplementedError

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        raise NotImplementedError

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        raise NotImplementedError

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
        existing = await self._find_existing_id(external_id)
        item_id = existing or str(new_item_id())
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            title=str(raw.get("title", "")),
            body=str(raw.get("body", "")),
            is_task=bool(raw.get("is_task", False)),
            done=bool(raw.get("done", False)),
            done_at=_parse_iso(raw.get("done_at")),
            due_at=_parse_iso(raw.get("due_at")),
            snoozed_until=_parse_iso(raw.get("snoozed_until")),
            project_id=raw.get("project_id"),
            assigned_to_me=False,
            archived=bool(raw.get("archived", False)),
            created_at=_parse_iso(raw.get("created_at")),
            updated_at=_parse_iso(raw.get("updated_at")),
        )

    async def _find_existing_id(self, external_id: str) -> str | None:
        rows = await self._cache.find_items_raw(
            source=self.name, include_archived=True, include_snoozed=True
        )
        for row in rows:
            if row["external_id"] == external_id:
                return str(row["id"])
        return None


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


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _ms_since(t0: datetime) -> int:
    return int((datetime.now(UTC) - t0).total_seconds() * 1000)


__all__ = [
    "DROPBOX_CREDENTIAL_SCHEMA",
    "GDRIVE_CREDENTIAL_SCHEMA",
    "S3_CREDENTIAL_SCHEMA",
    "BlobSource",
]
