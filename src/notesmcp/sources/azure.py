"""AzureSource — single org/project SourceProvider writing into UnifiedCache.

Wraps the legacy `_AzureClient` for its PAT auth, WIQL query, batch work-item
fetch, and rate-limit accounting, then maps each work item → unified
`items` row. Bypasses the legacy `_Cache` (modelled for `az_items`) and writes
straight to the unified table.

Identity matching uses `System.AssignedTo.uniqueName` against `settings.azure_upn`
case-insensitively — Azure's UPN comparison is canonically case-insensitive.
Done state is detected dynamically from the Task work-item-type's "Completed"
category, falling back to the legacy hardcoded set when the probe fails.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters.azure.client import _AzureClient
from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.core.ids import new_item_id
from notesmcp.credentials.errors import CredentialValidationError
from notesmcp.credentials.schema import CredentialField, CredentialSchema

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = "azure"
_DEFAULT_DONE_STATES = frozenset({"Closed", "Done", "Resolved", "Completed"})


class AzureSource:
    name = "azure"
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="azure",
        title="Azure DevOps",
        fields=(
            CredentialField("org", "NOTESMCP_AZURE_ORG", "Azure DevOps org", "text", True),
            CredentialField("project", "NOTESMCP_AZURE_PROJECT", "Project name", "text", True),
            CredentialField(
                "token",
                "NOTESMCP_AZURE_TOKEN",
                "Personal Access Token",
                "secret",
                True,
            ),
            CredentialField(
                "upn",
                "NOTESMCP_AZURE_UPN",
                "Your UPN (user@org)",
                "text",
                True,
                help_text="Used to filter work items assigned to you.",
            ),
        ),
    )

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> AzureSource:
        for f in cls.CREDENTIAL_SCHEMA.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source="azure",
                    field=f.key,
                )
        from notesmcp.config import Settings

        settings = Settings()
        settings.azure_org = creds["org"]
        settings.azure_project = creds["project"]
        settings.azure_token = creds["token"]
        settings.azure_upn = creds["upn"]
        return cls(cache=cache, settings=settings)

    def __init__(self, *, cache: UnifiedCache, settings: Settings) -> None:
        self._cache = cache
        self._settings = settings
        self._org = settings.azure_org or ""
        self._project = settings.azure_project or ""
        self._client = _AzureClient(
            org=self._org,
            project=self._project,
            token=settings.azure_token or "",
            request_timeout=settings.azure_request_timeout,
        )
        self._opened = False
        self._done_states: frozenset[str] = _DEFAULT_DONE_STATES
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        t0 = datetime.now(UTC)
        upserted = 0
        try:
            await self._ensure_open()
            query = self._build_wiql(since)
            ids = await self._client.wiql(query)
            if ids:
                items = await self._client.get_work_items(ids)
                for wi in items:
                    await self._upsert_workitem(wi, identity)
                    upserted += 1
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            self._last_error = f"{type(e).__name__}: {e}"
            duration_ms = _ms_since(t0)
            logger.exception("azure sync failed")
            return SyncResult(
                items_upserted=upserted,
                items_deleted=0,
                duration_ms=duration_ms,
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
            "identity": {"org": self._org, "project": self._project},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
            resp = await self._client.get("/wit/fields")
            if resp.status_code >= 400:
                return HealthCheck(
                    healthy=False,
                    latency_ms=_ms_since(t0),
                    exc_class=f"HTTP{resp.status_code}",
                )
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(
                healthy=False,
                latency_ms=_ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=_ms_since(t0), exc_class=None)

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Set System.State to a Completed state (default: 'Closed')."""
        await self._patch_workitem(
            external_id,
            [{"op": "add", "path": "/fields/System.State", "value": "Closed"}],
        )

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        # Azure DevOps has no symmetric reopen — each project defines its own
        # "active" state and re-opening rules. Out of scope for v1.
        raise NotImplementedError

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        # System.Description is HTML; round-tripping plain text safely is out of scope.
        raise NotImplementedError

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Set Microsoft.VSTS.Scheduling.DueDate (None to clear)."""
        op = "add" if due_at is not None else "remove"
        patch: dict[str, Any] = {
            "op": op,
            "path": "/fields/Microsoft.VSTS.Scheduling.DueDate",
        }
        if due_at is not None:
            patch["value"] = due_at.isoformat()
        await self._patch_workitem(external_id, [patch])

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Azure DevOps webhooks ("service hooks") POST a typed payload per
        # subscription. When implementing, follow GitHubSource.handle_webhook:
        # verify the basic-auth secret on the subscription, gate on
        # `eventType`, then return changed_item_ids matching the work-item id
        # written into `external_id` by AzureSource sync.
        raise NotImplementedError("azure webhooks not implemented yet")

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    async def _patch_workitem(self, external_id: str, ops: list[dict[str, Any]]) -> None:
        await self._ensure_open()
        resp = await self._client.patch_json_patch(f"/wit/workitems/{external_id}", ops=ops)
        if resp.status_code >= 400:
            raise AdapterError(
                backend=_BACKEND,
                message=f"azure work item update failed: {resp.status_code}",
            )

    # Internal helpers ---------------------------------------------------

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._client.open()
        self._opened = True
        await self._load_done_states()

    async def _load_done_states(self) -> None:
        try:
            resp = await self._client.get("/wit/workitemtypes/Task/states")
        except (AdapterError, httpx.HTTPError):
            return
        if resp.status_code != 200:
            return
        states = resp.json().get("value", [])
        done = {s["name"] for s in states if s.get("category") == "Completed"}
        if done:
            self._done_states = frozenset(done)

    def _build_wiql(self, since: datetime | None) -> str:
        # Mirrors the legacy adapter's query so behavior stays consistent.
        query = "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project"
        if since is not None:
            query += f" AND [System.ChangedDate] >= '{since.isoformat()}'"
        query += " ORDER BY [System.ChangedDate] ASC"
        return query

    async def _upsert_workitem(self, wi: dict[str, Any], identity: str | None) -> None:
        az_id = int(wi["id"])
        external_id = str(az_id)
        existing = await self._find_existing_id(external_id)
        item_id = existing or str(new_item_id())
        fields = wi.get("fields", {}) or {}
        state = str(fields.get("System.State") or "")
        done = state in self._done_states
        assigned = _assigned_to_identity(fields, identity)
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            external_url=str(wi.get("url") or ""),
            title=str(fields.get("System.Title") or ""),
            body=str(fields.get("System.Description") or ""),
            is_task=True,
            done=done,
            assigned_to_me=assigned,
            created_at=_parse_iso(fields.get("System.CreatedDate")),
            updated_at=_parse_iso(fields.get("System.ChangedDate")),
        )

    async def _find_existing_id(self, external_id: str) -> str | None:
        rows = await self._cache.find_items_raw(source=self.name)
        for row in rows:
            if row["external_id"] == external_id:
                return str(row["id"])
        return None


def _assigned_to_identity(fields: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    assigned = fields.get("System.AssignedTo")
    if not isinstance(assigned, dict):
        return False
    unique = assigned.get("uniqueName")
    if not isinstance(unique, str):
        return False
    return unique.casefold() == identity.casefold()


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_reset(value: str | None) -> datetime | None:
    # Azure DevOps surfaces X-RateLimit-Reset as a delta-seconds value
    # (see _AzureClient._record_rate_limit). Convert to an absolute wallclock
    # so SourceStatus.ratelimit_resets_at carries a meaningful datetime.
    if not value:
        return None
    try:
        secs = int(value)
    except ValueError:
        return None
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + secs, tz=UTC)


def _ms_since(t0: datetime) -> int:
    return int((datetime.now(UTC) - t0).total_seconds() * 1000)


__all__ = ["AzureSource"]
