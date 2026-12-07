"""Idempotency keys for retried writes and the webhook delivery ids already accepted."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import IdempotencyRecord
from notesmcp.core.errors import ConflictError

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class IdempotencyMixin(CacheHost):
    """SQL for ``idempotency_keys`` and ``webhook_deliveries``."""

    async def get_idempotency_record(
        self, *, kind: str, key: str, not_before: datetime
    ) -> IdempotencyRecord | None:
        """The record for ``key`` of this ``kind``, unless created before ``not_before``."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT k.target_id, k.request_hash, r.response FROM idempotency_keys k "
            "LEFT JOIN idempotent_responses r ON r.kind = k.kind AND r.key = k.key "
            "WHERE k.kind = ? AND k.key = ? AND k.created_at >= ?",
            (kind, key, not_before.isoformat()),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        request_hash = row["request_hash"]
        return IdempotencyRecord(
            target_id=str(row["target_id"]),
            request_hash=str(request_hash) if request_hash is not None else None,
            response=row["response"],
        )

    @writes
    async def record_idempotency_key(
        self,
        *,
        kind: str,
        key: str,
        target_id: str,
        request_hash: str,
        now: datetime,
        live_after: datetime,
        response: str | None = None,
    ) -> None:
        """Remember ``key`` -> ``target_id`` (and the answer, when replayed as stored).

        Only an expired record (created before ``live_after``) is replaced: a live one belongs to
        an earlier create, so recording over it is a ``ConflictError``. Expired keys are never
        returned; the ``purge_idempotency_keys`` job deletes them.
        """
        conn = self._require_conn()
        cur = await conn.execute(
            "INSERT INTO idempotency_keys (kind, key, target_id, request_hash, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(kind, key) DO UPDATE SET "
            "target_id = excluded.target_id, request_hash = excluded.request_hash, "
            "created_at = excluded.created_at WHERE idempotency_keys.created_at < ?",
            (kind, key, target_id, request_hash, now.isoformat(), live_after.isoformat()),
        )
        if cur.rowcount == 0:
            raise ConflictError(
                f"idempotency_key {key!r} already belongs to another {kind} request; "
                f"send a new key to create another {kind}"
            )
        await conn.execute(
            "DELETE FROM idempotent_responses WHERE kind = ? AND key = ?", (kind, key)
        )
        if response is not None:
            await conn.execute(
                "INSERT INTO idempotent_responses (kind, key, response) VALUES (?, ?, ?)",
                (kind, key, response),
            )

    async def has_webhook_delivery(
        self, *, source: str, delivery_id: str, not_before: datetime
    ) -> bool:
        """Whether ``source`` already delivered ``delivery_id`` at or after ``not_before``."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT 1 FROM webhook_deliveries "
            "WHERE source = ? AND delivery_id = ? AND seen_at >= ?",
            (source, delivery_id, not_before.isoformat()),
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def record_webhook_delivery(
        self, *, source: str, delivery_id: str, now: datetime, expire_before: datetime
    ) -> None:
        """Remember an accepted delivery id and drop the ones older than ``expire_before``."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM webhook_deliveries WHERE seen_at < ?", (expire_before.isoformat(),)
        )
        await conn.execute(
            "INSERT INTO webhook_deliveries (source, delivery_id, seen_at) VALUES (?, ?, ?) "
            "ON CONFLICT(source, delivery_id) DO UPDATE SET seen_at = excluded.seen_at",
            (source, delivery_id, now.isoformat()),
        )

    @writes
    async def purge_idempotency_keys(self, *, before: datetime) -> int:
        """Delete keys created before ``before``; returns how many."""
        conn = self._require_conn()
        cur = await conn.execute(
            "DELETE FROM idempotency_keys WHERE created_at < ?", (before.isoformat(),)
        )
        await conn.execute(
            "DELETE FROM idempotent_responses WHERE NOT EXISTS (SELECT 1 FROM idempotency_keys k "
            "WHERE k.kind = idempotent_responses.kind AND k.key = idempotent_responses.key)"
        )
        return cur.rowcount
