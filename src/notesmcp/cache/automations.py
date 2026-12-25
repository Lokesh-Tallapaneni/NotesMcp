"""Automations, their channels and their runs, as their own repository: ``cache.automations``.

A channel is where a message goes (a person's URL, headers and body templates; its secrets are
credentials). An automation reads the change log after its cursor and queues a run per matching
event; a run is both the delivery queue and the automation's history. Matching, rendering and
sending live in ``services.automations`` and ``services.automation_delivery``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.cache._host import CacheRepository
from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

# Failures in a row (across automations) after which a channel is turned off.
DISABLE_AFTER_FAILURES: Final[int] = 10
# Sent runs are kept this long; failed ones up to this many per automation.
_SENT_KEPT: Final = timedelta(days=7)
_FAILED_KEPT: Final[int] = 100


@dataclass(frozen=True, slots=True)
class StoredChannel:
    id: str
    name: str
    preset: str
    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str
    sign: bool
    secret_names: tuple[str, ...]
    enabled: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    created_at: str
    updated_at: str
    generation: int = 0


@dataclass(frozen=True, slots=True)
class StoredAutomation:
    id: str
    name: str
    enabled: bool
    events: tuple[str, ...]
    conditions: dict[str, Any]
    message: str
    channel_id: str
    per_minute: int
    cursor: int
    created_by: str
    updated_by: str
    created_at: str
    updated_at: str
    disabled_reason: str | None = None


@dataclass(frozen=True, slots=True)
class StoredRun:
    id: int
    automation_id: str
    channel_id: str
    delivery_id: str
    event: str
    item_id: str | None
    request: str
    attempt: int
    next_at: str
    status: str
    response_code: int | None
    response_excerpt: str | None
    failure: str | None
    duration_ms: int | None
    queued_at: str
    at: str | None


@dataclass(frozen=True, slots=True)
class NewRun:
    """A run to queue: its event, the item it is about and the rendered request (as JSON)."""

    delivery_id: str
    event: str
    item_id: str | None
    request: str
    # When it may first be sent (default: now); a fold waits for the end of its minute.
    next_at: datetime | None = None


def _channel(row: Any) -> StoredChannel:
    return StoredChannel(
        id=str(row["id"]),
        name=str(row["name"]),
        preset=str(row["preset"]),
        method=str(row["method"]),
        url=str(row["url"]),
        headers=dict(json.loads(row["headers"])),
        content_type=str(row["content_type"]),
        body=str(row["body"]),
        sign=bool(row["sign"]),
        secret_names=tuple(json.loads(row["secret_names"])),
        enabled=bool(row["enabled"]),
        disabled_reason=row["disabled_reason"],
        consecutive_failures=int(row["consecutive_failures"]),
        last_delivered_at=row["last_delivered_at"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        generation=int(row["generation"]),
    )


def _automation(row: Any) -> StoredAutomation:
    return StoredAutomation(
        id=str(row["id"]),
        name=str(row["name"]),
        enabled=bool(row["enabled"]),
        events=tuple(json.loads(row["events"])),
        conditions=dict(json.loads(row["conditions"])),
        message=str(row["message"]),
        channel_id=str(row["channel_id"]),
        per_minute=int(row["per_minute"]),
        cursor=int(row["cursor"]),
        created_by=str(row["created_by"]),
        updated_by=str(row["updated_by"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        disabled_reason=row["disabled_reason"],
    )


def _run(row: Any) -> StoredRun:
    return StoredRun(**{name: row[name] for name in StoredRun.__slots__})


class AutomationStore(CacheRepository):
    """Every automation query; reached as ``cache.automations``."""

    def __init__(self, *, database: Database) -> None:
        super().__init__(database=database)

    # Channels -------------------------------------------------------------------------------

    async def list_channels(self) -> list[StoredChannel]:
        async with self._db.query("SELECT * FROM automation_channels ORDER BY name, id") as cur:
            return [_channel(r) async for r in cur]

    async def get_channel(self, channel_id: str) -> StoredChannel | None:
        async with self._db.query(
            "SELECT * FROM automation_channels WHERE id = ?", (channel_id,)
        ) as cur:
            row = await cur.fetchone()
        return _channel(row) if row is not None else None

    @writes
    async def save_channel(self, channel: StoredChannel) -> None:
        """Insert ``channel`` or replace it, keeping its health; a replace bumps its generation
        (its secrets are saved in the same block), so earlier runs are not sent to it."""
        await self._db.execute(
            "INSERT INTO automation_channels (id, name, preset, method, url, headers, "
            "content_type, body, sign, secret_names, enabled, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET name = excluded.name, preset = excluded.preset, "
            "method = excluded.method, url = excluded.url, headers = excluded.headers, "
            "content_type = excluded.content_type, body = excluded.body, sign = excluded.sign, "
            "secret_names = excluded.secret_names, updated_at = excluded.updated_at, "
            "generation = automation_channels.generation + 1",
            (channel.id, channel.name, channel.preset, channel.method, channel.url,
             json.dumps(channel.headers), channel.content_type, channel.body, int(channel.sign),
             json.dumps(list(channel.secret_names)), int(channel.enabled), channel.created_at,
             channel.updated_at),
        )  # fmt: skip

    @writes
    async def set_channel_enabled(self, channel_id: str, enabled: bool, *, at: datetime) -> None:
        """Turning a channel back on clears its failures and makes its waiting runs due now."""
        db = self._db
        if enabled:
            await db.execute(
                "UPDATE automation_runs SET next_at = ? WHERE status = 'pending' AND channel_id = "
                "(SELECT id FROM automation_channels WHERE id = ? AND enabled = 0)",
                (at.isoformat(), channel_id),
            )
        await db.execute(
            "UPDATE automation_channels SET enabled = ?, updated_at = ?, "
            "consecutive_failures = CASE WHEN ? = 1 THEN 0 ELSE consecutive_failures END, "
            "disabled_reason = CASE WHEN ? = 1 THEN NULL ELSE disabled_reason END WHERE id = ?",
            (int(enabled), at.isoformat(), int(enabled), int(enabled), channel_id),
        )

    @writes
    async def delete_channel(self, channel_id: str) -> bool:
        """The channel, the automations that send to it and their runs."""
        return await self._db.execute(
            "DELETE FROM automation_channels WHERE id = ?", (channel_id,)
        ) > 0  # fmt: skip

    # Automations ----------------------------------------------------------------------------

    async def list_automations(self) -> list[StoredAutomation]:
        async with self._db.query("SELECT * FROM automations ORDER BY name, id") as cur:
            return [_automation(r) async for r in cur]

    async def get_automation(self, automation_id: str) -> StoredAutomation | None:
        async with self._db.query(
            "SELECT * FROM automations WHERE id = ?", (automation_id,)
        ) as cur:
            row = await cur.fetchone()
        return _automation(row) if row is not None else None

    async def has_enabled_automation(self) -> bool:
        async with self._db.query(
            "SELECT 1 FROM automations a JOIN automation_channels c ON c.id = a.channel_id "
            "WHERE a.enabled = 1 AND c.enabled = 1 LIMIT 1"
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def save_automation(
        self, automation: StoredAutomation, *, only_draft: bool = False
    ) -> bool:
        """Insert ``automation`` or replace its settings. One turned on here (or created on) starts
        at the end of the change log: it sends what happens from now, never a backlog. With
        ``only_draft`` an existing one is replaced only while it is off (an agent's save, checked
        in the same statement that writes it); False when it was not."""
        return await self._db.execute(
            "INSERT INTO automations (id, name, enabled, events, conditions, message, channel_id, "
            "per_minute, cursor, created_by, updated_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(id), 0) FROM item_changes), "
            "?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET name = excluded.name, events = excluded.events, "
            "conditions = excluded.conditions, message = excluded.message, "
            "channel_id = excluded.channel_id, per_minute = excluded.per_minute, "
            "updated_by = excluded.updated_by, updated_at = excluded.updated_at, "
            "cursor = CASE WHEN excluded.enabled = 1 AND automations.enabled = 0 "
            "THEN excluded.cursor ELSE automations.cursor END, enabled = excluded.enabled, "
            "disabled_reason = CASE WHEN excluded.enabled = 1 THEN NULL "
            "ELSE automations.disabled_reason END "
            "WHERE ? = 0 OR automations.enabled = 0",
            (automation.id, automation.name, int(automation.enabled),
             json.dumps(list(automation.events)), json.dumps(automation.conditions),
             automation.message, automation.channel_id, automation.per_minute,
             automation.created_by, automation.updated_by, automation.created_at,
             automation.updated_at, int(only_draft)),
        ) > 0  # fmt: skip

    @writes
    async def set_automation_enabled(
        self, automation_id: str, enabled: bool, *, seen: str | None, by: str, at: str
    ) -> bool:
        """Turn one on (from the end of the log; its reason is cleared) or off. With ``seen``, only
        while its ``updated_at`` is still that: a person turns on what they reviewed, not a draft
        changed since. False when it changed (or is gone)."""
        return await self._db.execute(
            "UPDATE automations SET enabled = ?, updated_by = ?, updated_at = ?, "
            "cursor = CASE WHEN ? = 1 AND enabled = 0 "
            "THEN (SELECT COALESCE(MAX(id), 0) FROM item_changes) ELSE cursor END, "
            "disabled_reason = CASE WHEN ? = 1 THEN NULL ELSE disabled_reason END "
            "WHERE id = ? AND (? = '' OR updated_at = ?)",  # '' not NULL: Postgres types it
            (int(enabled), by, at, int(enabled), int(enabled), automation_id, seen or "", seen),
        ) > 0  # fmt: skip

    @writes
    async def mark_automation_failed(self, automation_id: str, reason: str, *, at: str) -> None:
        """Turn an automation off because it cannot run, saying why (Settings shows it)."""
        await self._db.execute(
            "UPDATE automations SET enabled = 0, disabled_reason = ?, updated_at = ? "
            "WHERE id = ? AND enabled = 1",
            (reason[:500], at, automation_id),
        )

    @writes
    async def delete_automation(self, automation_id: str, *, only_draft: bool = False) -> bool:
        """Remove it and its history; with ``only_draft`` only a draft that is off and never ran
        (its history is not erased by someone who may not read it)."""
        return await self._db.execute(
            "DELETE FROM automations WHERE id = ? AND (? = 0 OR (enabled = 0 AND NOT EXISTS ("
            "SELECT 1 FROM automation_runs r WHERE r.automation_id = automations.id)))",
            (automation_id, int(only_draft)),
        ) > 0  # fmt: skip

    # Runs -----------------------------------------------------------------------------------

    @writes
    async def add_automation_runs(
        self,
        automation_id: str,
        channel_id: str,
        *,
        read_from: int,
        read_to: int,
        runs: list[NewRun],
        at: datetime,
        grow: tuple[int, str] | None = None,
    ) -> bool:
        """Queue ``runs`` (and give the open fold run ``grow[0]`` the request ``grow[1]``) and move
        the cursor as one step, only while the cursor is still ``read_from``: two passes never
        queue the same change twice."""
        db = self._db
        moved = await db.execute(
            "UPDATE automations SET cursor = ? WHERE id = ? AND cursor = ? AND enabled = 1",
            (read_to, automation_id, read_from),
        )
        if moved == 0:
            return False
        if grow is not None:
            await db.execute(
                "UPDATE automation_runs SET request = ? WHERE id = ? AND status = 'pending' "
                "AND attempt = 0",
                (grow[1], grow[0]),
            )
        await db.executemany(
            "INSERT INTO automation_runs (automation_id, channel_id, delivery_id, event, item_id, "
            "request, next_at, status, queued_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
            [(automation_id, channel_id, r.delivery_id, r.event, r.item_id, r.request,
              (r.next_at or at).isoformat(), at.isoformat()) for r in runs],
        )  # fmt: skip
        return True

    async def get_latest_fold(self, automation_id: str, since: datetime) -> StoredRun | None:
        async with self._db.query(
            "SELECT * FROM automation_runs WHERE automation_id = ? AND event = 'folded' "
            "AND queued_at >= ? ORDER BY id DESC LIMIT 1",
            (automation_id, since.isoformat()),
        ) as cur:
            return _run(row) if (row := await cur.fetchone()) is not None else None

    async def count_runs_since(self, automation_id: str, since: datetime) -> int:
        """Runs queued for ``automation_id`` since ``since``: its burst so far."""
        async with self._db.query(
            "SELECT COUNT(*) FROM automation_runs WHERE automation_id = ? AND queued_at >= ?",
            (automation_id, since.isoformat()),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def list_due_runs(self, now: datetime, *, limit: int) -> list[StoredRun]:
        """Pending runs whose time has come, of enabled automations and channels, oldest first.
        A run waits while an earlier one of its automation waits for a retry, so one
        automation's messages arrive in the order their events happened."""
        async with self._db.query(
            "SELECT r.* FROM automation_runs r "
            "JOIN automations a ON a.id = r.automation_id "
            "JOIN automation_channels c ON c.id = r.channel_id "
            "WHERE r.status = 'pending' AND r.next_at <= ? AND a.enabled = 1 AND c.enabled = 1 "
            "AND NOT EXISTS (SELECT 1 FROM automation_runs e WHERE e.automation_id = "
            "r.automation_id AND e.status = 'pending' AND e.id < r.id AND e.next_at > ?) "
            "ORDER BY r.id LIMIT ?",
            (now.isoformat(), now.isoformat(), limit),
        ) as cur:
            return [_run(r) async for r in cur]

    async def get_run(self, run_id: int) -> StoredRun | None:
        async with self._db.query("SELECT * FROM automation_runs WHERE id = ?", (run_id,)) as cur:
            return _run(row) if (row := await cur.fetchone()) is not None else None

    async def list_runs(self, automation_id: str, *, limit: int) -> list[StoredRun]:
        """The newest runs of one automation, newest first: its history."""
        async with self._db.query(
            "SELECT * FROM automation_runs WHERE automation_id = ? ORDER BY id DESC LIMIT ?",
            (automation_id, limit),
        ) as cur:
            return [_run(r) async for r in cur]

    @writes
    async def record_run(
        self,
        run: StoredRun,
        *,
        code: int | None,
        excerpt: str,
        duration_ms: int,
        at: datetime,
        retry_at: datetime | None,
        failure: str | None,
        channel_failed: bool = True,
    ) -> bool:
        """Store one try's outcome over the run as it was read (a stale one is dropped). Returns
        True when this failure turned the channel off. ``channel_failed`` False is a failure of
        the automation itself (its template, a removed secret): the channel is not counted."""
        db = self._db
        status = "sent" if failure is None else ("pending" if retry_at is not None else "failed")
        stored = await db.execute(
            "UPDATE automation_runs SET attempt = attempt + 1, status = ?, response_code = ?, "
            "response_excerpt = ?, failure = ?, duration_ms = ?, at = ?, next_at = ? "
            "WHERE id = ? AND attempt = ?",
            (status, code, excerpt, failure, duration_ms, at.isoformat(),
             (retry_at or at).isoformat(), run.id, run.attempt),
        )  # fmt: skip
        if not stored or (failure is not None and not channel_failed):
            return False
        if failure is None:
            await db.execute(
                "UPDATE automation_channels SET consecutive_failures = 0, last_delivered_at = ? "
                "WHERE id = ?",
                (at.isoformat(), run.channel_id),
            )
            return False
        async with db.query(
            "SELECT enabled, consecutive_failures FROM automation_channels WHERE id = ?",
            (run.channel_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return False
        failures = int(row["consecutive_failures"]) + 1
        turn_off = bool(row["enabled"]) and failures >= DISABLE_AFTER_FAILURES
        await db.execute(
            "UPDATE automation_channels SET consecutive_failures = ?, "
            "enabled = CASE WHEN ? THEN 0 ELSE enabled END, "
            "disabled_reason = CASE WHEN ? THEN ? ELSE disabled_reason END WHERE id = ?",
            (failures, turn_off, turn_off, failure, run.channel_id),
        )
        return turn_off

    @writes
    async def prune_automation_runs(self, now: datetime) -> None:
        """Drop sent runs after a week and failed ones beyond the last 100 per automation."""
        db = self._db
        await db.execute(
            "DELETE FROM automation_runs WHERE status = 'sent' AND at < ?",
            ((now - _SENT_KEPT).isoformat(),),
        )
        await db.execute(
            "DELETE FROM automation_runs WHERE status = 'failed' AND id NOT IN ("
            "SELECT id FROM (SELECT id, ROW_NUMBER() OVER "
            "(PARTITION BY automation_id ORDER BY id DESC) AS n FROM automation_runs "
            "WHERE status = 'failed') AS kept WHERE n <= ?)",
            (_FAILED_KEPT,),
        )


__all__ = [
    "DISABLE_AFTER_FAILURES",
    "AutomationStore",
    "NewRun",
    "StoredAutomation",
    "StoredChannel",
    "StoredRun",
]
