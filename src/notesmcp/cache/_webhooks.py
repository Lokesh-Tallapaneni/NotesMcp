"""Outbound webhooks: what each one wants, its cursor in the change log, and its delivery queue."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.cache._protocols import writes
from notesmcp.cache._record_events import LINKED_RECORD, read_erase_mark
from notesmcp.core.change_log import wants_records

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

# Failures in a row (counted across events) after which a webhook is turned off.
DISABLE_AFTER_FAILURES: Final[int] = 10
# Delivered attempts are kept this long; failed ones up to this many per webhook.
_SENT_KEPT: Final = timedelta(days=7)
_FAILED_KEPT: Final[int] = 100


@dataclass(frozen=True, slots=True)
class StoredWebhook:
    id: str
    url: str
    events: tuple[str, ...]
    project_id: str | None
    enabled: bool
    disabled_reason: str | None
    cursor: int
    consecutive_failures: int
    last_delivered_at: str | None
    created_at: str
    updated_at: str
    # Its joined conditions (core.conditions) and its cursor in the record event log.
    conditions: dict[str, Any] = field(default_factory=dict)
    record_cursor: int = 0


@dataclass(frozen=True, slots=True)
class StoredAttempt:
    id: int
    webhook_id: str
    delivery_id: str
    event: str
    payload: str
    attempt: int
    next_at: str
    status: str
    response_code: int | None
    response_excerpt: str | None
    duration_ms: int | None
    at: str | None


def _webhook(row: Any) -> StoredWebhook:
    return StoredWebhook(
        id=str(row["id"]),
        url=str(row["url"]),
        events=tuple(json.loads(row["events"])),
        project_id=row["project_id"],
        enabled=bool(row["enabled"]),
        disabled_reason=row["disabled_reason"],
        cursor=int(row["cursor"]),
        consecutive_failures=int(row["consecutive_failures"]),
        last_delivered_at=row["last_delivered_at"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        conditions=json.loads(row["conditions"]),
        record_cursor=int(row["record_cursor"]),
    )


_SELECT: Final[str] = (
    "SELECT w.*, r.conditions, r.record_cursor FROM webhooks w "
    "JOIN webhook_rules r ON r.webhook_id = w.id"
)


def _attempt(row: Any) -> StoredAttempt:
    return StoredAttempt(**{name: row[name] for name in StoredAttempt.__slots__})


_NARROWED: Final = "Not sent: this webhook was changed to send less while this waited."


def _narrows(
    before: StoredWebhook, events: list[str], project_id: str | None, conditions: dict[str, Any]
) -> bool:
    """Whether the new settings could refuse something the old ones chose."""
    return (
        not set(before.events) <= set(events)
        or project_id not in (None, before.project_id)
        or (bool(conditions) and conditions != before.conditions)
    )


class WebhooksMixin(CacheHost):
    """Webhooks and their attempts; sending and signing live in ``aggregator.outbound_webhooks``."""

    async def list_webhooks(self) -> list[StoredWebhook]:
        async with self._db.query(f"{_SELECT} ORDER BY w.created_at, w.id") as cur:
            return [_webhook(r) async for r in cur]

    async def has_enabled_webhook(self) -> bool:
        async with self._db.query("SELECT 1 FROM webhooks WHERE enabled = 1 LIMIT 1") as cur:
            return await cur.fetchone() is not None

    async def get_webhook(self, webhook_id: str) -> StoredWebhook | None:
        async with self._db.query(f"{_SELECT} WHERE w.id = ?", (webhook_id,)) as cur:
            row = await cur.fetchone()
        return _webhook(row) if row is not None else None

    @writes
    async def add_webhook(
        self,
        *,
        webhook_id: str,
        url: str,
        events: list[str],
        project_id: str | None,
        at: datetime,
        conditions: dict[str, Any] | None = None,
    ) -> StoredWebhook:
        """A new webhook starts at the end of both logs: it sends what happens from now on."""
        db = self._db
        await db.execute(
            "INSERT INTO webhooks (id, url, events, project_id, cursor, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(id), 0) FROM item_changes), ?, ?)",
            (webhook_id, url, json.dumps(events), project_id, at.isoformat(), at.isoformat()),
        )
        await db.execute(
            "INSERT INTO webhook_rules (webhook_id, conditions, record_cursor) "
            "VALUES (?, ?, (SELECT COALESCE(MAX(id), 0) FROM record_events))",
            (webhook_id, json.dumps(conditions or {})),
        )
        found = await self.get_webhook(webhook_id)
        assert found is not None
        return found

    @writes
    async def update_webhook(
        self,
        webhook_id: str,
        *,
        url: str,
        events: list[str],
        project_id: str | None,
        enabled: bool | None,
        at: datetime,
        conditions: dict[str, Any],
        seen: str,
    ) -> bool:
        """Replace its settings only while its ``updated_at`` is still ``seen``, the one they were
        worked out from: False when it changed (or is gone). ``enabled`` None leaves it on or off
        as it is now, failures since included. Turning a webhook on clears its failure count,
        makes its waiting retries due at ``at`` and resumes from its cursors. One that asks for
        record events for the first time gets those from now on. One narrowed drops the calls
        still waiting: they were chosen under what it no longer asks for."""
        db = self._db
        before = await self.get_webhook(webhook_id)
        if before is None or before.updated_at != seen:
            return False
        if enabled is None:
            enabled = before.enabled
        if wants_records(events) and not wants_records(before.events):
            await db.execute(
                "UPDATE webhook_rules SET record_cursor = "
                "(SELECT COALESCE(MAX(id), 0) FROM record_events) WHERE webhook_id = ?",
                (webhook_id,),
            )
        await db.execute(
            "UPDATE webhook_rules SET conditions = ? WHERE webhook_id = ?",
            (json.dumps(conditions), webhook_id),
        )
        if _narrows(before, events, project_id, conditions):
            await db.execute(
                "UPDATE webhook_attempts SET status = 'failed', payload = '{}', "
                "response_excerpt = ?, attempt = attempt + 1, at = ?, next_at = ? "
                "WHERE status = 'pending' AND webhook_id = ?",
                (_NARROWED, at.isoformat(), at.isoformat(), webhook_id),
            )
        if enabled:
            await db.execute(
                "UPDATE webhook_attempts SET next_at = ? WHERE status = 'pending' AND webhook_id = "
                "(SELECT id FROM webhooks WHERE id = ? AND enabled = 0)",
                (at.isoformat(), webhook_id),
            )
        await db.execute(
            "UPDATE webhooks SET url = ?, events = ?, project_id = ?, updated_at = ?, "
            "consecutive_failures = CASE WHEN ? = 1 AND enabled = 0 THEN 0 "
            "ELSE consecutive_failures END, "
            "disabled_reason = CASE WHEN ? = 1 THEN NULL ELSE disabled_reason END, enabled = ? "
            "WHERE id = ?",
            (url, json.dumps(events), project_id, at.isoformat(), int(enabled), int(enabled),
             int(enabled), webhook_id),
        )  # fmt: skip
        return True

    @writes
    async def delete_webhook(self, webhook_id: str) -> bool:
        changed = await self._db.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
        return changed > 0

    async def list_changes_after(self, after_id: int, *, limit: int) -> list[dict[str, Any]]:
        """Change-log rows after ``after_id``, oldest first, as a webhook reads them."""
        async with self._db.query(
            "SELECT id, item_id, op, actor_prefix, actor_label, by_agent, at, diff "
            "FROM item_changes WHERE id > ? ORDER BY id LIMIT ?",
            (after_id, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def count_changes_after(self, after_id: int) -> int:
        async with self._db.query(
            "SELECT COUNT(*) FROM item_changes WHERE id > ?", (after_id,)
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def add_webhook_attempts(
        self,
        webhook_id: str,
        *,
        read_from: int,
        read_to: int,
        attempts: list[tuple[str, str, str]],
        at: datetime,
        records: tuple[int, int] | None = None,
        revision: str = "",
        about: Mapping[str, str] | None = None,
        erase_mark: str = "",
    ) -> bool:
        """Queue ``(delivery_id, event, payload)`` rows and move the cursors, as one step;
        ``about`` names the record of each delivery that is about one.

        ``records`` is where this pass read the record log from and to (None: it did not). Only
        when both cursors are still where the pass read from; False when another run moved one
        first, so two runs never queue the same change twice. With ``revision`` (the
        ``updated_at`` the events were chosen under) also only while it is that and on: an edit
        meanwhile reads those changes again under its own events, project and conditions. And
        with ``records`` only while ``erase_mark`` stands: a field's values erased since the pass
        read them must not be sent or kept.
        """
        db = self._db
        now = await self.get_webhook(webhook_id)
        if now is None or now.cursor != read_from:
            return False
        if revision and (now.updated_at != revision or not now.enabled):
            return False
        if records is not None:
            if now.record_cursor != records[0] or await read_erase_mark(db) != erase_mark:
                return False
            await db.execute(
                "UPDATE webhook_rules SET record_cursor = ? WHERE webhook_id = ?",
                (records[1], webhook_id),
            )
        await db.execute("UPDATE webhooks SET cursor = ? WHERE id = ?", (read_to, webhook_id))
        last = await db.fetch_one("SELECT COALESCE(MAX(id), 0) FROM webhook_attempts")
        await db.executemany(
            "INSERT INTO webhook_attempts "
            "(webhook_id, delivery_id, event, payload, next_at, status) "
            "VALUES (?, ?, ?, ?, ?, 'pending')",
            [(webhook_id, d, e, p, at.isoformat()) for d, e, p in attempts],
        )
        await db.executemany(
            "INSERT INTO webhook_attempt_records (attempt_id, record_id) "
            f"SELECT id, {LINKED_RECORD} FROM webhook_attempts WHERE webhook_id = ? AND id > ? "
            "AND delivery_id = ?",
            [(record_id, record_id, record_id, webhook_id, int(last[0]) if last else 0, delivery_id)
             for delivery_id, record_id in (about or {}).items()],
        )  # fmt: skip
        return True

    async def get_webhook_to_send(self, attempt: StoredAttempt) -> StoredWebhook | None:
        """``attempt``'s webhook as it is now; None when the call may not go any more: it is not
        waiting as it was read, or its webhook is off or gone. One read, so that an edit which
        drops the call and changes the address is seen whole."""
        row = await self._db.fetch_one(
            f"{_SELECT} JOIN webhook_attempts a ON a.webhook_id = w.id "
            "WHERE a.id = ? AND a.status = 'pending' AND a.attempt = ? AND w.enabled = 1",
            (attempt.id, attempt.attempt),
        )
        return _webhook(row) if row is not None else None

    async def list_due_webhook_attempts(self, now: datetime, *, limit: int) -> list[StoredAttempt]:
        """Pending attempts whose time has come, of enabled webhooks, oldest first."""
        async with self._db.query(
            "SELECT a.* FROM webhook_attempts a JOIN webhooks w ON w.id = a.webhook_id "
            "WHERE a.status = 'pending' AND a.next_at <= ? AND w.enabled = 1 "
            "ORDER BY a.id LIMIT ?",
            (now.isoformat(), limit),
        ) as cur:
            return [_attempt(r) async for r in cur]

    async def list_webhook_attempts(self, webhook_id: str, *, limit: int) -> list[StoredAttempt]:
        """The newest attempts of one webhook, newest first: its call log."""
        async with self._db.query(
            "SELECT * FROM webhook_attempts WHERE webhook_id = ? ORDER BY id DESC LIMIT ?",
            (webhook_id, limit),
        ) as cur:
            return [_attempt(r) async for r in cur]

    @writes
    async def record_webhook_attempt(
        self,
        attempt: StoredAttempt,
        *,
        code: int | None,
        excerpt: str,
        duration_ms: int,
        at: datetime,
        retry_at: datetime | None,
        failure: str | None,
    ) -> bool:
        """Store one try's outcome (``failure`` None when it was delivered).

        Only over the attempt as it was read: a send that took long enough for another server
        (a handoff) to retry and record the same attempt is stale, and is dropped rather than
        put a newer success back to pending. Returns True when this failure was the one that
        turned the webhook off.
        """
        db = self._db
        status = "sent" if failure is None else ("pending" if retry_at is not None else "failed")
        stored = await db.execute(
            "UPDATE webhook_attempts SET attempt = attempt + 1, status = ?, response_code = ?, "
            "response_excerpt = ?, duration_ms = ?, at = ?, next_at = ? "
            "WHERE id = ? AND attempt = ?",
            (status, code, excerpt, duration_ms, at.isoformat(),
             (retry_at or at).isoformat(), attempt.id, attempt.attempt),
        )  # fmt: skip
        if not stored:
            return False
        if status != "pending":
            # One about a record deleted while it waited keeps its values no longer than this.
            await db.execute(
                "UPDATE webhook_attempts SET payload = '{}', response_excerpt = NULL "
                "WHERE id = ? AND EXISTS (SELECT 1 FROM webhook_attempt_records l "
                "WHERE l.attempt_id = webhook_attempts.id AND NOT EXISTS "
                "(SELECT 1 FROM records r WHERE r.id = l.record_id))",
                (attempt.id,),
            )
        if failure is None:
            await db.execute(
                "UPDATE webhooks SET consecutive_failures = 0, last_delivered_at = ? WHERE id = ?",
                (at.isoformat(), attempt.webhook_id),
            )
            return False
        async with db.query(
            "SELECT enabled, consecutive_failures FROM webhooks WHERE id = ?", (attempt.webhook_id,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return False
        failures = int(row["consecutive_failures"]) + 1
        turn_off = bool(row["enabled"]) and failures >= DISABLE_AFTER_FAILURES
        await db.execute(
            "UPDATE webhooks SET consecutive_failures = ?, "
            "enabled = CASE WHEN ? THEN 0 ELSE enabled END, "
            "disabled_reason = CASE WHEN ? THEN ? ELSE disabled_reason END WHERE id = ?",
            (failures, turn_off, turn_off, failure, attempt.webhook_id),
        )
        return turn_off

    @writes
    async def prune_webhook_attempts(self, now: datetime) -> None:
        """Drop delivered attempts after a week and failed ones beyond the last 100 per webhook."""
        db = self._db
        await db.execute(
            "DELETE FROM webhook_attempts WHERE status = 'sent' AND at < ?",
            ((now - _SENT_KEPT).isoformat(),),
        )
        await db.execute(
            "DELETE FROM webhook_attempts WHERE status = 'failed' AND id NOT IN ("
            "SELECT id FROM (SELECT id, ROW_NUMBER() OVER "
            "(PARTITION BY webhook_id ORDER BY id DESC) AS n FROM webhook_attempts "
            "WHERE status = 'failed') WHERE n <= ?)",
            (_FAILED_KEPT,),
        )


__all__ = ["DISABLE_AFTER_FAILURES", "StoredAttempt", "StoredWebhook", "WebhooksMixin"]
