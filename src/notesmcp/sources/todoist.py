"""TodoistSource — SourceProvider wrapping the Sync API v1 client.

Reuses the legacy `_TodoistClient` for auth, rate-limit accounting, and the
POST `/api/v1/sync` endpoint, then maps each item → `UnifiedCache.upsert_item`.
Bypasses the legacy `_Cache` (which targets the now-deprecated `td_items`
schema) and writes straight to the unified `items` table.

Identity matching uses the Todoist `responsible_uid` against
`settings.todoist_user_id`. On personal / non-shared projects Todoist returns
`responsible_uid: null`, which is treated as "not assigned" rather than an
error. A full sync (`sync_token="*"`) is issued every time — the SourceProvider
contract treats `since` as advisory and the legacy `_Cache` was where
incremental sync state lived; the unified flow re-syncs in full per call.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.core.ids import new_item_id
from notesmcp.credentials.errors import CredentialValidationError
from notesmcp.credentials.schema import CredentialField, CredentialSchema

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = "todoist"
_RESOURCE_TYPES = ["items"]


class TodoistSource:
    name = "todoist"
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="todoist",
        title="Todoist",
        fields=(
            CredentialField("token", "NOTESMCP_TODOIST_TOKEN", "API token", "secret", True),
            CredentialField(
                "user_id",
                "NOTESMCP_TODOIST_USER_ID",
                "Your Todoist user ID",
                "text",
                True,
            ),
        ),
    )

    def __init__(self, *, cache: UnifiedCache, settings: Settings) -> None:
        self._cache = cache
        self._settings = settings
        self._user_id = settings.todoist_user_id or ""
        self._client = _TodoistClient(
            token=settings.todoist_token or "",
            request_timeout=settings.todoist_request_timeout,
        )
        self._opened = False
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> TodoistSource:
        for f in cls.CREDENTIAL_SCHEMA.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source="todoist",
                    field=f.key,
                )
        from notesmcp.config import Settings

        settings = Settings(
            todoist_token=creds["token"],
            todoist_user_id=creds["user_id"],
        )
        return cls(cache=cache, settings=settings)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        t0 = datetime.now(UTC)
        upserted = 0
        try:
            await self._ensure_open()
            resp = await self._client.sync(sync_token="*", resource_types=_RESOURCE_TYPES)
            for task in resp.get("items", []) or []:
                if task.get("is_deleted"):
                    continue
                await self._upsert_task(task, identity)
                upserted += 1
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            self._last_error = f"{type(e).__name__}: {e}"
            logger.exception("todoist sync failed")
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
            ratelimit_remaining=self._client.ratelimit_remaining,
            ratelimit_resets_at=_parse_reset(self._client.ratelimit_resets_at),
            last_error=self._last_error,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": self.name,
            "identity": {"user_id": self._user_id},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(
                healthy=False,
                latency_ms=_ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=_ms_since(t0), exc_class=None)

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Close (complete) the Todoist task."""
        await self._ensure_open()
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}/close")
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist task close failed: {resp.status_code}",
            )

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        """Reopen the Todoist task."""
        await self._ensure_open()
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}/reopen")
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist task reopen failed: {resp.status_code}",
            )

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        # Todoist task `content` is title-only; `description` is the body but the
        # mapping flow already syncs description → body, so editing the body
        # back to Todoist isn't symmetric with our current model. Out of scope.
        raise NotImplementedError

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Update the Todoist task's due_datetime (None to clear).

        Clearing uses the documented null-clear semantics rather than the
        natural-language `"no date"` parse — robust against NLP regressions.
        """
        await self._ensure_open()
        payload: dict[str, Any]
        if due_at is not None:
            payload = {"due_datetime": due_at.isoformat()}
        else:
            payload = {"due_date": None, "due_datetime": None, "due_string": None}
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}", json=payload)
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist task update failed: {resp.status_code}",
            )

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Todoist signs webhooks with HMAC-SHA256 in `X-Todoist-Hmac-SHA256`
        # (base64). When implementing, follow GitHubSource.handle_webhook:
        # verify the signature against `secret`, gate on `event_name`, then
        # return changed_item_ids matching the task id written into
        # `external_id` by TodoistSource sync.
        raise NotImplementedError("todoist webhooks not implemented yet")

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    # Internal helpers ---------------------------------------------------

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._client.open()
        self._opened = True

    async def _upsert_task(self, task: dict[str, Any], identity: str | None) -> None:
        external_id = str(task["id"])
        existing = await self._find_existing_id(external_id)
        item_id = existing or str(new_item_id())
        assigned = _assigned_to_identity(task, identity)
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            external_url=f"https://todoist.com/showTask?id={external_id}",
            title=str(task.get("content") or ""),
            body=str(task.get("description") or ""),
            is_task=True,
            done=bool(task.get("checked")),
            assigned_to_me=assigned,
            created_at=_parse_iso(task.get("added_at")),
            updated_at=_parse_iso(task.get("updated_at")),
        )

    async def _find_existing_id(self, external_id: str) -> str | None:
        rows = await self._cache.find_items_raw(source=self.name)
        for row in rows:
            if row["external_id"] == external_id:
                return str(row["id"])
        return None


def _assigned_to_identity(task: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    uid = task.get("responsible_uid")
    if not isinstance(uid, str):
        return False
    return uid == identity


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_reset(value: str | None) -> datetime | None:
    # Todoist's X-RateLimit-Reset is delta-seconds. Surface as a wallclock.
    if not value:
        return None
    try:
        secs = int(value)
    except ValueError:
        return None
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + secs, tz=UTC)


def _ms_since(t0: datetime) -> int:
    return int((datetime.now(UTC) - t0).total_seconds() * 1000)


__all__ = ["TodoistSource"]
