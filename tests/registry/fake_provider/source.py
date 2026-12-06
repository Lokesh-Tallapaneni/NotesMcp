"""The fake Acme source: sync, status, health, two write verbs and a signed webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.providers.item_meta import ItemMeta, Person
from notesmcp.providers.kit import is_assigned_to_me, remove_deleted_upstream, resolve_or_mint
from notesmcp.providers.sync import track_sync
from notesmcp.providers.timestamps import ms_since
from tests.registry.fake_provider.client import BASE_URL, AcmeClient
from tests.registry.fake_provider.spec import ACME_SPEC, NAME

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "x-acme-signature"


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class AcmeSource(BaseSource):
    name = NAME
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = ACME_SPEC.credentials

    def __init__(self, *, cache: UnifiedCache, token: str, user: str) -> None:
        self._cache = cache
        self._user = user
        self._client = AcmeClient(token=token)
        self._opened = False

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None], settings: Settings
    ) -> AcmeSource:
        cls.CREDENTIAL_SCHEMA.validate_required(creds)
        return cls(cache=cache, token=creds["token"] or "", user=creds["user"] or "")

    @property
    def identity(self) -> str:
        return self._user

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        async with track_sync(self.name, logger) as state:
            await self._ensure_open()
            tasks = await self._client.list_tasks()
            for task in tasks:
                await self._upsert(task, identity or self._user)
                state.upserted += 1
            state.deleted += await remove_deleted_upstream(
                self._cache, source=self.name, present_external_ids=(str(t["id"]) for t in tasks)
            )
        if state.last_error is None:
            self._last_sync_at = datetime.now(UTC)
        self._last_error = state.last_error
        return state.result

    async def _upsert(self, task: dict[str, Any], identity: str) -> None:
        external_id = str(task["id"])
        item_id = await resolve_or_mint(self._cache, source=self.name, external_id=external_id)
        assignee = task.get("assignee")
        meta = ItemMeta(
            assignee=Person(display_name=assignee, unique_name=assignee) if assignee else None,
            state=task.get("state"),
            item_type=task.get("type"),
        )
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            external_url=f"{BASE_URL}/tasks/{external_id}",
            title=str(task.get("title") or ""),
            body=str(task.get("body") or ""),
            is_task=True,
            done=bool(task.get("done")),
            assigned_to_me=is_assigned_to_me(identity, [assignee]),
            raw_payload=json.dumps(meta.payload()),
        )

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=await self._cache.count_items(source=self.name),
            ratelimit_remaining=self._client.ratelimit_remaining,
            ratelimit_resets_at=self._client.ratelimit_reset_wallclock,
            last_error=self._last_error,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {"user": self._user}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(healthy=False, latency_ms=ms_since(t0), exc_class=type(e).__name__)
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        await self._ensure_open()
        await self._client.post(f"/v1/tasks/{external_id}/close")

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        await self._ensure_open()
        await self._client.post(f"/v1/tasks/{external_id}/reopen")

    async def handle_webhook(
        self, *, headers: Mapping[str, str], body: bytes, secret: str | None
    ) -> WebhookResult:
        received = {k.lower(): v for k, v in headers.items()}.get(SIGNATURE_HEADER, "")
        if not secret or not hmac.compare_digest(received.encode(), sign(secret, body).encode()):
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail="signature verification failed",
            )
        task_id = json.loads(body).get("task_id")
        return WebhookResult(
            accepted=True,
            triggered_sync=True,
            changed_item_ids=[str(task_id)] if task_id else [],
            detail="task changed",
        )

    async def close(self) -> None:
        await self._client.close()

    async def _ensure_open(self) -> None:
        if not self._opened:
            await self._client.open()
            self._opened = True
