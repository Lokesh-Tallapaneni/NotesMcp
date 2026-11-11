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

import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.aggregator.provider import (
    Comment,
    HealthCheck,
    RemoteHit,
    SourceStatus,
    SyncResult,
    WebhookResult,
)
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id, new_project_id, new_tag_id
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import delta_seconds_to_wallclock, ms_since, parse_iso

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = SourceName.TODOIST.value
# Pull projects alongside items so the dashboard's projects panel populates and
# each task gets a project_id matching its Todoist project.
_RESOURCE_TYPES = ["items", "projects"]


class TodoistSource:
    name = SourceName.TODOIST.value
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
        # Defense-in-depth for read-modify-write label ops. The aggregator's
        # per-source lock covers calls via AggregatorService; this lock covers
        # any direct provider invocation (tests, webhook handlers, future
        # callers that bypass the aggregator).
        self._labels_lock = asyncio.Lock()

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
        items_cached = await self._cache.count_items(source=self.name)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=items_cached,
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

    async def add_comment(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Add a comment to the Todoist task."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        await self._ensure_open()
        resp = await self._client.request(
            "POST",
            "/api/v1/comments",
            json={"task_id": external_id, "content": body},
        )
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist comment failed: {resp.status_code}",
            )

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Set ``responsible_uid`` on the task. ``assignee`` is a Todoist user id
        (numeric string). ``None`` or empty clears it.

        Todoist only allows assignment within shared projects — POSTing a uid
        from a private project returns 4xx, which surfaces as AdapterError.
        """
        uid = (assignee or "").strip() or None
        await self._ensure_open()
        resp = await self._client.request(
            "POST",
            f"/api/v1/tasks/{external_id}",
            json={"responsible_uid": uid},
        )
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist assignee update failed: {resp.status_code}",
            )

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        """Todoist has no first-class status field beyond open/closed.

        Use ``mark_done`` / ``mark_undone`` for the binary state; use
        ``add_remote_label`` for workflow stages encoded as labels. The
        message rides through ``_remote_write``'s NotImplementedError →
        ReadOnlyError translation so callers see the hint.
        """
        raise NotImplementedError(
            "todoist has no native status — use mark_done / mark_undone or labels"
        )

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Append a label to the Todoist task (additive — preserves existing).

        Read-modify-write is serialized by ``_labels_lock`` so two concurrent
        adds on the same task can't interleave and lose a label. The first
        ``_ensure_open`` runs before lock acquisition for consistency with
        the other write methods on this provider.
        """
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        await self._ensure_open()
        async with self._labels_lock:
            labels = await self._read_task_labels(external_id)
            if name in labels:
                return
            labels.append(name)
            await self._write_task_labels(external_id, labels)

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a label from the Todoist task. No-op if absent."""
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        await self._ensure_open()
        async with self._labels_lock:
            labels = await self._read_task_labels(external_id)
            if name not in labels:
                return
            labels = [x for x in labels if x != name]
            await self._write_task_labels(external_id, labels)

    async def _read_task_labels(self, task_id: str) -> list[str]:
        resp = await self._client.request("GET", f"/api/v1/tasks/{task_id}")
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist task fetch failed: {resp.status_code}",
            )
        labels = resp.json().get("labels") or []
        return [str(x) for x in labels]

    async def _write_task_labels(self, task_id: str, labels: list[str]) -> None:
        resp = await self._client.request(
            "POST", f"/api/v1/tasks/{task_id}", json={"labels": labels}
        )
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist label update failed: {resp.status_code}",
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
            done=bool(task.get("checked") or task.get("completed_at")),
            project_id=project_id,
            assigned_to_me=assigned,
            created_at=parse_iso(task.get("added_at")),
            updated_at=parse_iso(task.get("updated_at")),
            raw_payload=json.dumps(meta) if meta else None,
        )
        await self._sync_task_labels(item_id, task.get("labels") or [])
        await apply_relations(
            self._cache, source=self.name, item_id=item_id, refs=_extract_relations(task)
        )

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """Task comments (``GET /api/v1/comments?task_id=``), oldest first."""
        await self._ensure_open()
        resp = await self._client.request(
            "GET", "/api/v1/comments", params={"task_id": external_id, "limit": limit}
        )
        if resp.status_code == 404:
            raise NotFoundError(f"todoist task not found: {external_id}")
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"comments failed: {resp.status_code}")
        return [
            Comment(
                author=str(c.get("posted_by_id") or c.get("user_id") or "unknown"),
                body=str(c.get("content") or ""),
                created_at=str(c.get("posted_at") or ""),
            )
            for c in resp.json().get("results", [])[:limit]
        ]

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live keyword search with the filter ``search: <words>`` (``GET /api/v1/tasks/filter``).

        Verified against the official Python SDK and Todoist's filter help: ``query`` carries the
        filter, results come back as ``{"results": [...], "next_cursor": ...}``, and completed
        tasks and comments are not searched by filters.
        """
        await self._ensure_open()
        resp = await self._client.request(
            "GET", "/api/v1/tasks/filter", params={"query": f"search: {text}", "limit": limit}
        )
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"task search failed: {resp.status_code}")
        return [
            RemoteHit(
                source=self.name,
                external_id=str(task["id"]),
                title=str(task.get("content") or ""),
                url=f"https://todoist.com/showTask?id={task['id']}",
            )
            for task in resp.json().get("results", [])[:limit]
        ]

    async def import_remote(self, external_id: str) -> str:
        """Fetch one task and store it like a synced one; returns its id."""
        await self._ensure_open()
        resp = await self._client.request("GET", f"/api/v1/tasks/{external_id}")
        if resp.status_code == 404:
            raise NotFoundError(f"todoist task not found: {external_id}")
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"fetch failed: {resp.status_code}")
        await self._upsert_task(resp.json(), None)
        row = await self._cache.get_item_by_external(source=self.name, external_id=external_id)
        assert row is not None
        return str(row["id"])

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
        rows = await self._cache.list_project_rows(source=self.name)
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


def _extract_relations(task: dict[str, Any]) -> RelationRefs:
    """Todoist only models hierarchy: ``parent_id`` points at the parent task."""
    parent_id = task.get("parent_id")
    if not isinstance(parent_id, str) or not parent_id:
        return RelationRefs()
    return RelationRefs(
        parent=ItemRef(
            external_id=parent_id,
            title=f"Todoist task {parent_id}",
            url=f"https://todoist.com/showTask?id={parent_id}",
        )
    )


def _assigned_to_identity(task: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    uid = task.get("responsible_uid")
    if not isinstance(uid, str):
        return False
    return uid == identity


__all__ = ["TodoistSource"]
