"""Automations, their channels and their runs, as their own repository: ``cache.automations``.

A channel is where a message goes (a person's URL, headers and body templates; its secrets are
credentials). An automation reads the change log after its cursor and queues a run per matching
event; a run is both the delivery queue and the automation's history. Matching, rendering and
sending live in ``services.automations`` and ``services.automation_delivery``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from notesmcp.cache._automation_agent_steps import (
    TURNED_OFF,
    save_agent_action,
    skip_unstarted,
)
from notesmcp.cache._automation_rows import (
    AgentAction,
    NewRun,
    StoredAutomation,
    StoredChannel,
    StoredRun,
)
from notesmcp.cache._automation_rows import automation_row as _automation
from notesmcp.cache._automation_rows import channel_row as _channel
from notesmcp.cache._automation_rows import run_row as _run
from notesmcp.cache._host import CacheRepository
from notesmcp.cache._protocols import writes
from notesmcp.cache._record_events import LINKED_RECORD, read_erase_mark
from notesmcp.core.change_log import wants_records

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

# Failures in a row (across automations) after which a channel is turned off.
DISABLE_AFTER_FAILURES: Final[int] = 10
# Sent runs are kept this long; failed ones up to this many per automation.
_SENT_KEPT: Final = timedelta(days=7)
_FAILED_KEPT: Final[int] = 100
_SELECT: Final[str] = (
    "SELECT a.*, r.cursor AS record_cursor, "
    "g.agent_id, g.agent_name, g.start_mode, g.chat_mode, g.per_hour FROM automations a "
    "JOIN automation_record_cursors r ON r.automation_id = a.id "
    "LEFT JOIN automation_agents g ON g.automation_id = a.id"
)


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
    async def save_channel(self, channel: StoredChannel, *, read: int = -1, bump: bool) -> bool:
        """Add ``channel`` (``read`` -1) or replace it only while its generation is still ``read``,
        the one its editor loaded: a concurrent edit is never half undone, and one deleted meanwhile
        is not brought back. ``bump`` (its request or secrets changed, saved in the same block)
        moves its generation, so runs queued earlier are not sent to it. False when it changed."""
        values = (channel.name, channel.preset, channel.method, channel.url,
                  json.dumps(channel.headers), channel.content_type, channel.body,
                  int(channel.sign), json.dumps(list(channel.secret_names)))  # fmt: skip
        if read < 0:
            return await self._db.execute(
                "INSERT INTO automation_channels (name, preset, method, url, headers, "
                "content_type, body, sign, secret_names, id, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, channel.id, int(channel.enabled), channel.created_at, channel.updated_at),
            ) > 0  # fmt: skip
        return await self._db.execute(
            "UPDATE automation_channels SET name = ?, preset = ?, method = ?, url = ?, "
            "headers = ?, content_type = ?, body = ?, sign = ?, secret_names = ?, updated_at = ?, "
            "generation = generation + ? WHERE id = ? AND generation = ?",
            (*values, channel.updated_at, int(bump), channel.id, read),
        ) > 0  # fmt: skip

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
        async with self._db.query(f"{_SELECT} ORDER BY a.name, a.id") as cur:
            return [_automation(r) async for r in cur]

    async def get_automation(self, automation_id: str) -> StoredAutomation | None:
        async with self._db.query(f"{_SELECT} WHERE a.id = ?", (automation_id,)) as cur:
            row = await cur.fetchone()
        return _automation(row) if row is not None else None

    async def has_enabled_automation(self) -> bool:
        async with self._db.query(
            "SELECT 1 FROM automations a LEFT JOIN automation_channels c ON c.id = a.channel_id "
            "WHERE a.enabled = 1 AND (a.channel_id IS NULL OR c.enabled = 1) LIMIT 1"
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def save_automation(
        self, automation: StoredAutomation, *, only_draft: bool = False
    ) -> bool:
        """Insert ``automation`` or replace its settings. One turned on here (or created on) starts
        at the end of both logs: it sends what happens from now, never a backlog. With
        ``only_draft`` an existing one is replaced only while it is off (an agent's save, checked
        in the same statement that writes it); False when it was not."""
        before = await self.get_automation(automation.id)
        saved = await self._db.execute(
            "INSERT INTO automations (id, name, enabled, events, conditions, message, channel_id, "
            "per_minute, cursor, created_by, updated_by, created_at, updated_at, ever_enabled) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(id), 0) FROM item_changes), "
            "?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET name = excluded.name, events = excluded.events, "
            "conditions = excluded.conditions, message = excluded.message, "
            "channel_id = excluded.channel_id, per_minute = excluded.per_minute, "
            "updated_by = excluded.updated_by, updated_at = excluded.updated_at, "
            "cursor = CASE WHEN excluded.enabled = 1 AND automations.enabled = 0 "
            "THEN excluded.cursor ELSE automations.cursor END, enabled = excluded.enabled, "
            "disabled_reason = CASE WHEN excluded.enabled = 1 THEN NULL "
            "ELSE automations.disabled_reason END, "
            "ever_enabled = CASE WHEN excluded.enabled = 1 THEN 1 "
            "ELSE automations.ever_enabled END "
            "WHERE ? = 0 OR automations.enabled = 0",
            (automation.id, automation.name, int(automation.enabled),
             json.dumps(list(automation.events)), json.dumps(automation.conditions),
             automation.message, automation.channel_id, automation.per_minute,
             automation.created_by, automation.updated_by, automation.created_at,
             automation.updated_at, int(automation.enabled), int(only_draft)),
        )  # fmt: skip
        if saved:
            await save_agent_action(self._db, automation, before)
        turned_on = automation.enabled and not (before and before.enabled)
        first_records = wants_records(automation.events) and not (
            before and wants_records(before.events)
        )
        if saved and (before is None or turned_on or first_records):
            await self._start_records(automation.id)
        return saved > 0

    async def _start_records(self, automation_id: str) -> None:
        """Put the automation's record cursor at the end of the record event log."""
        await self._db.execute(
            "INSERT INTO automation_record_cursors (automation_id, cursor) "
            "VALUES (?, (SELECT COALESCE(MAX(id), 0) FROM record_events)) "
            "ON CONFLICT (automation_id) DO UPDATE SET cursor = excluded.cursor",
            (automation_id,),
        )

    @writes
    async def set_automation_enabled(
        self, automation_id: str, enabled: bool, *, seen: str | None, by: str, at: str
    ) -> bool:
        """Turn one on (from the end of both logs; its reason is cleared) or off. With ``seen``,
        only while its ``updated_at`` is still that: a person turns on what they reviewed, not a
        draft changed since. False when it changed (or is gone)."""
        before = await self.get_automation(automation_id)
        changed = await self._db.execute(
            "UPDATE automations SET enabled = ?, updated_by = ?, updated_at = ?, "
            "cursor = CASE WHEN ? = 1 AND enabled = 0 "
            "THEN (SELECT COALESCE(MAX(id), 0) FROM item_changes) ELSE cursor END, "
            "disabled_reason = CASE WHEN ? = 1 THEN NULL ELSE disabled_reason END, "
            "ever_enabled = CASE WHEN ? = 1 THEN 1 ELSE ever_enabled END "
            "WHERE id = ? AND (? = '' OR updated_at = ?)",  # '' not NULL: Postgres types it
            (int(enabled), by, at, int(enabled), int(enabled), int(enabled), automation_id,
             seen or "", seen),
        )  # fmt: skip
        if changed and enabled and before is not None and not before.enabled:
            await self._start_records(automation_id)
        if changed and not enabled:
            await skip_unstarted(self._db, automation_id, TURNED_OFF, at=at)
        return changed > 0

    @writes
    async def mark_automation_failed(
        self, automation_id: str, reason: str, *, at: str, revision: str
    ) -> None:
        """Turn an automation off because it cannot run, saying why (Settings shows it); only the
        ``revision`` that failed, never an edit made since."""
        failed = await self._db.execute(
            "UPDATE automations SET enabled = 0, disabled_reason = ?, updated_at = ? "
            "WHERE id = ? AND enabled = 1 AND updated_at = ?",
            (reason[:500], at, automation_id, revision),
        )
        if failed:
            await skip_unstarted(self._db, automation_id, TURNED_OFF, at=at)

    @writes
    async def delete_automation(self, automation_id: str, *, only_draft: bool = False) -> bool:
        """Remove it and its history; with ``only_draft`` only a draft never turned on (its history,
        pruned or not, is not erased by someone who may not read it)."""
        return await self._db.execute(
            "DELETE FROM automations WHERE id = ? "
            "AND (? = 0 OR (enabled = 0 AND ever_enabled = 0))",
            (automation_id, int(only_draft)),
        ) > 0  # fmt: skip

    # Runs -----------------------------------------------------------------------------------

    @writes
    async def add_automation_runs(
        self,
        automation_id: str,
        channel_id: str | None,
        *,
        read_from: int,
        read_to: int,
        runs: list[NewRun],
        at: datetime,
        grow: tuple[int, str] | None = None,
        revision: str = "",
        records: tuple[int, int] | None = None,
        erase_mark: str = "",
    ) -> bool:
        """Queue ``runs`` (and give the open fold run ``grow[0]`` the request ``grow[1]``) and move
        the cursors as one step, only while both are still where this pass read from (two passes
        never queue a change twice) and the automation is still the ``revision`` (its
        ``updated_at``) that matched them: an edit meanwhile reads those changes again as itself.
        ``records`` is where the pass read the record log from and to (None: it did not); with it,
        ``erase_mark`` must still stand, as in ``add_webhook_attempts``."""
        db = self._db
        now = await self.get_automation(automation_id)
        if now is None or not now.enabled or now.cursor != read_from:
            return False
        if (revision and now.updated_at != revision) or (
            records is not None and now.record_cursor != records[0]
        ):
            return False
        if records is not None and await read_erase_mark(db) != erase_mark:
            return False
        await db.execute("UPDATE automations SET cursor = ? WHERE id = ?", (read_to, automation_id))
        if records is not None:
            await db.execute(
                "UPDATE automation_record_cursors SET cursor = ? WHERE automation_id = ?",
                (records[1], automation_id),
            )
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
        await db.executemany(
            "INSERT INTO automation_run_records (run_id, record_id) "
            f"SELECT id, {LINKED_RECORD} FROM automation_runs "
            "WHERE automation_id = ? AND delivery_id = ?",
            [
                (r.record_id, r.record_id, r.record_id, automation_id, r.delivery_id)
                for r in runs
                if r.record_id
            ],
        )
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

    async def is_run_to_send(self, run: StoredRun) -> bool:
        """Whether ``run`` may still go: it is waiting as it was read (a purge may have removed
        it with its item, an edit dropped it, another pass sent it) and its automation and
        channel are on."""
        row = await self._db.fetch_one(
            "SELECT 1 FROM automation_runs r JOIN automations a ON a.id = r.automation_id "
            "JOIN automation_channels c ON c.id = r.channel_id "
            "WHERE r.id = ? AND r.status = 'pending' AND r.attempt = ? "
            "AND a.enabled = 1 AND c.enabled = 1",
            (run.id, run.attempt),
        )
        return row is not None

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
        if stored and status != "pending":
            # A run about a record deleted while it waited keeps its values no longer than this.
            await db.execute(
                "UPDATE automation_runs SET request = '{}', response_excerpt = NULL, "
                "failure = NULL WHERE id = ? AND EXISTS (SELECT 1 FROM automation_run_records l "
                "WHERE l.run_id = automation_runs.id AND NOT EXISTS "
                "(SELECT 1 FROM records r WHERE r.id = l.record_id))",
                (run.id,),
            )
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
    "AgentAction",
    "AutomationStore",
    "NewRun",
    "StoredAutomation",
    "StoredChannel",
    "StoredRun",
]
