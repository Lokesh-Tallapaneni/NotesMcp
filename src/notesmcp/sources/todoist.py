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

import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.core.ids import new_item_id, new_project_id, new_tag_id
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry import source_provider
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import delta_seconds_to_wallclock, ms_since, parse_iso

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = "todoist"
# Pull projects alongside items so the dashboard's projects panel populates and
# each task gets a project_id matching its Todoist project.
_RESOURCE_TYPES = ["items", "projects"]


@source_provider(name="todoist", title="Todoist")
class TodoistSource:
    name = "todoist"
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="todoist",
        title="Todoist",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_TODOIST_TOKEN",
                label="API token",
                kind="secret",
                required=True,
            ),
            CredentialField(
                key="user_id",
                env_var="NOTESMCP_TODOIST_USER_ID",
                label="Your Todoist user ID",
                kind="text",
                required=True,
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
        # Map Todoist project id → internal project id, refreshed every sync.
        self._project_id_map: dict[str, str] = {}

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> TodoistSource:
        cls.CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.config import Settings

        settings = Settings(
            todoist_token=creds["token"],
            todoist_user_id=creds["user_id"],
        )
        return cls(cache=cache, settings=settings)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        async with track_sync(self.name, logger) as state:
            await self._ensure_open()
            resp = await self._client.sync(sync_token="*", resource_types=_RESOURCE_TYPES)
            # Projects first: tasks reference projects by id, so the mapping
            # has to exist before any _upsert_task runs.
            await self._sync_projects(resp.get("projects", []) or [])
            for task in resp.get("items", []) or []:
                if task.get("is_deleted"):
                    continue
                await self._upsert_task(task, identity)
                state.upserted += 1
        if state.result.outcome == "ok":
            self._last_sync_at = datetime.now(UTC)
        self._last_error = state.last_error
        return state.result

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_items_raw(source=self.name)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=len(rows),
            ratelimit_remaining=self._client.ratelimit_remaining,
            ratelimit_resets_at=delta_seconds_to_wallclock(self._client.ratelimit_resets_at),
            last_error=self._last_error,
            next_retry_after=None,
        )

    @property
    def identity(self) -> str:
        return self._user_id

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
                latency_ms=ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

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
        existing = await self._cache.get_item_by_external(source=self.name, external_id=external_id)
        item_id = str(existing["id"]) if existing else str(new_item_id())
        assigned = _assigned_to_identity(task, identity)
        td_project_id = task.get("project_id")
        project_id = self._project_id_map.get(str(td_project_id)) if td_project_id else None
        meta = _extract_task_metadata(task)
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            external_url=f"https://todoist.com/showTask?id={external_id}",
            title=str(task.get("content") or ""),
            body=str(task.get("description") or ""),
            is_task=True,
            done=bool(task.get("checked")),
            project_id=project_id,
            assigned_to_me=assigned,
            created_at=parse_iso(task.get("added_at")),
            updated_at=parse_iso(task.get("updated_at")),
            raw_payload=json.dumps(meta) if meta else None,
        )
        await self._sync_task_labels(item_id, task.get("labels") or [])

    async def _sync_task_labels(self, item_id: str, labels: list[Any]) -> None:
        """Upsert each Todoist label as a tag and link it to the item."""
        for raw in labels:
            if not isinstance(raw, str):
                continue
            name = raw.strip()
            if not name:
                continue
            existing = await self._cache.get_tag_by_name(name)
            tag_id = str(existing["id"]) if existing else str(new_tag_id())
            await self._cache.upsert_tag(id=tag_id, name=name)
            await self._cache.add_item_tag(item_id=item_id, tag_id=tag_id)

    async def _sync_projects(self, projects: list[dict[str, Any]]) -> None:
        """Upsert each Todoist project and record the id mapping for task sync.

        Reads existing rows once per sync to recycle internal ids, then upserts
        every non-deleted project. ``self._project_id_map`` is rebuilt fresh so
        a project deleted upstream stops resolving on the next sync.
        """
        rows = await self._cache.list_projects_raw(source=self.name)
        by_external = {str(r["external_id"]): str(r["id"]) for r in rows}
        fresh: dict[str, str] = {}
        for p in projects:
            if p.get("is_deleted"):
                continue
            td_id = str(p.get("id") or "")
            if not td_id:
                continue
            internal = by_external.get(td_id) or str(new_project_id())
            await self._cache.upsert_project(
                id=internal,
                source=self.name,
                external_id=td_id,
                name=str(p.get("name") or td_id),
                archived=bool(p.get("is_archived")),
            )
            fresh[td_id] = internal
        self._project_id_map = fresh


def _extract_task_metadata(task: dict[str, Any]) -> dict[str, Any]:
    """Pull display-worthy Todoist fields into a JSON-able metadata dict.

    Todoist priorities run inverted (4=highest, 1=lowest in the upstream API)
    but the UI label uses P1=most urgent. Translate at extraction so the
    template can render ``P{priority}`` consistently with Azure.
    """
    meta: dict[str, Any] = {}
    raw_pri = task.get("priority")
    if isinstance(raw_pri, int) and 1 <= raw_pri <= 4:
        # 4 → P1, 3 → P2, 2 → P3, 1 → P4
        meta["priority"] = 5 - raw_pri
    section_id = task.get("section_id")
    if isinstance(section_id, str):
        meta["section_id"] = section_id
    parent_id = task.get("parent_id")
    if isinstance(parent_id, str):
        meta["parent_task_id"] = parent_id
    due = task.get("due")
    if isinstance(due, dict) and due.get("string"):
        meta["due_string"] = due["string"]
    return meta


def _assigned_to_identity(task: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    uid = task.get("responsible_uid")
    if not isinstance(uid, str):
        return False
    return uid == identity


__all__ = ["TodoistSource"]
