"""BlobSource — pulls a dataset JSON from a Dropbox/S3/GoogleDrive blob and
upserts items into UnifiedCache.

Unlike the other remote sources, blob is single-user personal storage: there
is no remote multi-user assignment model, so `assigned_to_me` is always False
and `identity` is unused. The blob payload is the same canonical schema the
legacy BlobAdapter writes (`{"version": 1, "items": [...], "projects": [...],
"tags": [...], "dependencies": [...]}`); items keep their projects, tags and blockers.

Bypasses the legacy `_Cache` and writes straight to the unified `items` table,
matching the pattern used by NotionSource / TodoistSource / AzureSource.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, cast

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.core.ids import new_project_id
from notesmcp.core.limits import MAX_BLOB_BYTES
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.sources._helpers import remove_deleted_upstream, resolve_or_mint, sync_tags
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
            data = await self._download_checked()
            if data is not None:
                # The whole file is checked before the first write, so a bad file changes nothing.
                doc = _parse_document(_parse_payload(data))
                project_ids = await self._sync_projects(doc.projects)
                item_ids: dict[str, str] = {}
                for row in doc.items:
                    file_project = row["project_id"]
                    row = {**row, "project_id": project_ids[file_project] if file_project else None}
                    item_ids[row["external_id"]] = await self._upsert_item(row)
                    state.upserted += 1
                for external_id, item_id in item_ids.items():
                    await sync_tags(self._cache, item_id, doc.tag_names[external_id])
                    await self._cache.replace_origin_dependencies(
                        item_id=item_id,
                        blocker_ids=frozenset(
                            item_ids[b] for b in doc.blockers.get(external_id, ())
                        ),
                        blocked_ids=None,
                        origin=self.name,
                    )
                # The file holds every item, so one that is gone from it was deleted.
                state.deleted += await remove_deleted_upstream(
                    self._cache, source=self.name, present_external_ids=item_ids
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
            await self._download_checked()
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

    async def _download_checked(self) -> bytes | None:
        """Download the document, refusing one over the size limit before it is parsed."""
        data = await self._store.download()
        if data is not None and len(data) > MAX_BLOB_BYTES:
            raise AdapterError(
                backend=self.name,
                message=(
                    f"cannot sync: the document is {len(data) / 1_048_576:.1f} MiB, over the "
                    f"{MAX_BLOB_BYTES // 1_048_576} MiB limit. Blob sources hold the whole vault "
                    "in memory and rewrite it on every change, so they are for small-vault use "
                    "only; move larger data to GitHub, Notion, Azure DevOps or Todoist."
                ),
            )
        return data

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._store.open()
        self._opened = True

    async def _upsert_item(self, row: dict[str, Any]) -> str:
        item_id = await resolve_or_mint(
            self._cache, source=self.name, external_id=row["external_id"]
        )
        await self._cache.upsert_item(id=item_id, source=self.name, assigned_to_me=False, **row)
        return item_id

    async def _sync_projects(self, projects: list[dict[str, Any]]) -> dict[str, str]:
        """Upsert the file's projects; returns {file project id: local project id}."""
        existing = await self._cache.list_project_rows(source=self.name)
        by_external = {str(r["external_id"]): str(r["id"]) for r in existing}
        local = {
            p["external_id"]: by_external.get(p["external_id"]) or str(new_project_id())
            for p in projects
        }
        for p in projects:
            parent = p["parent_id"]
            await self._cache.upsert_project(
                id=local[p["external_id"]],
                source=self.name,
                external_id=p["external_id"],
                name=p["name"],
                parent_id=local[parent] if parent else None,
                archived=p["archived"],
                created_at=p["created_at"],
                updated_at=p["updated_at"],
            )
        return local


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


@dataclass(slots=True, frozen=True)
class _Document:
    """A checked blob file; every reference in it points at something the file holds."""

    items: list[dict[str, Any]]
    projects: list[dict[str, Any]]
    tag_names: dict[str, list[str]]
    blockers: dict[str, set[str]]


def _bad(what: str, reason: str) -> AdapterError:
    return AdapterError(backend=_BACKEND, message=f"malformed blob {what}: {reason}")


def _parse_document(payload: dict[str, Any]) -> _Document:
    """Validate the file's items, projects, tags and dependencies; any bad entry fails them all."""
    projects = [_parse_project(i, raw) for i, raw in enumerate(_listed(payload, "projects"))]
    project_parents = {p["external_id"]: p["parent_id"] for p in projects}
    for p in projects:
        _check_project_ancestry(p["external_id"], project_parents)
    tags = dict(_parse_tag(i, raw) for i, raw in enumerate(_listed(payload, "tags")))
    items: list[dict[str, Any]] = []
    tag_names: dict[str, list[str]] = {}
    for i, raw in enumerate(_listed(payload, "items")):
        what = f"item #{i}"
        row = _parse_item(i, raw)
        if row["project_id"] is not None and row["project_id"] not in project_parents:
            raise _bad(what, f"unknown project {row['project_id']!r}")
        tag_ids = _string_list(raw.get("tag_ids"), what, "tag_ids")
        unknown = [tag_id for tag_id in tag_ids if tag_id not in tags]
        if unknown:
            raise _bad(what, f"unknown tag {unknown[0]!r}")
        tag_names[row["external_id"]] = [tags[tag_id] for tag_id in tag_ids]
        items.append(row)
    blockers: dict[str, set[str]] = {}
    for i, raw in enumerate(_listed(payload, "dependencies")):
        if not isinstance(raw, dict):
            raise _bad(f"dependency #{i}", "not an object")
        blocker, blocked = raw.get("blocker_id"), raw.get("blocked_id")
        if not isinstance(blocker, str) or not isinstance(blocked, str):
            raise _bad(f"dependency #{i}", "blocker_id and blocked_id must be strings")
        if blocker not in tag_names or blocked not in tag_names:
            raise _bad(f"dependency #{i}", "does not name two items of the file")
        blockers.setdefault(blocked, set()).add(blocker)
    return _Document(items=items, projects=projects, tag_names=tag_names, blockers=blockers)


def _listed(payload: dict[str, Any], key: str) -> list[Any]:
    listed = payload.get(key, [])
    if listed is None:
        return []
    if not isinstance(listed, list):
        raise AdapterError(backend=_BACKEND, message=f"blob document {key} is not a list")
    return listed


def _string_list(value: Any, what: str, key: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _bad(what, f"{key} is not a list of strings")
    return value


def _parse_id(raw: dict[str, Any], what: str) -> str:
    value = raw.get("id")
    if isinstance(value, bool) or not isinstance(value, str | int) or value == "":
        raise _bad(what, "missing id")
    return str(value)


def _parse_flag(raw: dict[str, Any], key: str, what: str) -> bool:
    flag = raw.get(key, False)
    if flag not in (True, False, 0, 1):
        raise _bad(what, f"{key} is not a boolean")
    return bool(flag)


def _parse_time(raw: dict[str, Any], key: str, what: str) -> datetime | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise _bad(what, f"{key} is not a timestamp")
    try:
        return parse_iso(value)
    except ValueError as e:
        raise _bad(what, f"{key} is not a timestamp") from e


def _parse_project(index: int, raw: Any) -> dict[str, Any]:
    what = f"project #{index}"
    if not isinstance(raw, dict):
        raise _bad(what, "not an object")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _bad(what, "name is missing")
    parent_id = raw.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        raise _bad(what, "parent_id is not a string")
    return {
        "external_id": _parse_id(raw, what),
        "name": name,
        "parent_id": parent_id,
        "archived": _parse_flag(raw, "archived", what),
        "created_at": _parse_time(raw, "created_at", what),
        "updated_at": _parse_time(raw, "updated_at", what),
    }


def _check_project_ancestry(project_id: str, parents: dict[str, str | None]) -> None:
    """Every parent must be a project of the file, and no project may sit under itself."""
    seen = {project_id}
    parent = parents[project_id]
    while parent is not None:
        if parent not in parents:
            raise _bad(f"project {project_id!r}", f"unknown parent {parent!r}")
        if parent in seen:
            raise _bad(f"project {project_id!r}", "its parents form a cycle")
        seen.add(parent)
        parent = parents[parent]


def _parse_tag(index: int, raw: Any) -> tuple[str, str]:
    what = f"tag #{index}"
    if not isinstance(raw, dict):
        raise _bad(what, "not an object")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _bad(what, "name is missing")
    return _parse_id(raw, what), name


def _parse_item(index: int, raw: Any) -> dict[str, Any]:
    what = f"item #{index}"
    if not isinstance(raw, dict):
        raise _bad(what, "not an object")
    row: dict[str, Any] = {"external_id": _parse_id(raw, what)}
    for key in ("title", "body"):
        value = raw.get(key, "")
        if not isinstance(value, str):
            raise _bad(what, f"{key} is not a string")
        row[key] = value
    for key in _FLAG_FIELDS:
        row[key] = _parse_flag(raw, key, what)
    for key in _TIME_FIELDS:
        row[key] = _parse_time(raw, key, what)
    project_id = raw.get("project_id")
    if project_id is not None and not isinstance(project_id, str):
        raise _bad(what, "project_id is not a string")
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
