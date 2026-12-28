"""The record event log automations and webhooks read, beside each record's own History.

A row outlives its record and is never dropped by a busy record's cap. Reads give the record's
values as they are now, or for a deleted record the ones it was deleted with, which the hourly
pruning erases once every reader has passed them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fence_sql, utc_iso
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.storage.contract import Database
else:
    CacheHost = object

_KEPT: Final = timedelta(days=90)
# Queued calls name their record, or once it is deleted its type: an edit that erases one of the
# type's fields must still find them. A link like this matches no record.
DELETED_OF_TYPE: Final = "type:"
# What a new link holds, from the record's id given three times.
LINKED_RECORD: Final = (
    "COALESCE((SELECT id FROM records WHERE id = ?), "
    f"(SELECT '{DELETED_OF_TYPE}' || type_id FROM record_events WHERE record_id = ? LIMIT 1), ?)"
)
# The SQL twin of core.change_log.wants_records, over the stored JSON list.
_WANTS_RECORDS: Final[str] = "events LIKE '%\"record.%'"
# A webhook (on or off: it resumes) or an enabled automation that has not read this row yet.
_UNREAD: Final[str] = (
    "(EXISTS (SELECT 1 FROM webhooks w JOIN webhook_rules wr ON wr.webhook_id = w.id "
    f"WHERE wr.record_cursor < record_events.id AND w.{_WANTS_RECORDS}) "
    "OR EXISTS (SELECT 1 FROM automations a JOIN automation_record_cursors ac "
    "ON ac.automation_id = a.id WHERE a.enabled = 1 AND ac.cursor < record_events.id "
    f"AND a.{_WANTS_RECORDS}))"
)
_READ: Final[str] = (
    "SELECT e.id, e.record_id, e.type_id, e.project_id, e.op, e.actor, e.actor_kind, "
    "e.diff_json, e.at, COALESCE(r.data_json, d.data_json) AS data_json, r.archived "
    "FROM record_events e LEFT JOIN records r ON r.id = e.record_id "
    "LEFT JOIN record_events d ON d.record_id = e.record_id AND d.op = 'delete'"
)


# The app_settings row that changes whenever a type edit erases a field's values.
_ERASED: Final[str] = "record_values_erased"


async def read_erase_mark(db: Database) -> str:
    """What it was when a pass read its events: another value since means a call that pass wrote
    may hold erased values."""
    row = await db.fetch_one("SELECT value FROM app_settings WHERE key = ?", (_ERASED,))
    return str(row[0]) if row else ""


async def move_erase_mark(db: Database) -> None:
    await db.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (_ERASED, new_ulid(), datetime.now(UTC).isoformat()),
    )


def _event_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    for name in ("diff", "data"):
        raw = data.pop(f"{name}_json")
        data[name] = None if raw is None else json.loads(raw)
    data["archived"] = None if data["archived"] is None else bool(data["archived"])
    return data


# For a preview or a backtest: a deleted record shows no values, even while a reader that has
# still to send them keeps them.
_RECENT: Final[str] = (
    "SELECT e.id, e.record_id, e.type_id, e.project_id, e.op, e.actor, e.actor_kind, "
    "CASE WHEN r.id IS NULL THEN NULL ELSE e.diff_json END AS diff_json, e.at, r.data_json, "
    "r.archived FROM record_events e LEFT JOIN records r ON r.id = e.record_id"
)


class RecordEventsMixin(CacheHost):
    """SQL for ``record_events``."""

    async def get_erase_mark(self) -> str:
        """Read before a pass reads the log, and handed back when it queues what it wrote."""
        return await read_erase_mark(self._db)

    async def list_record_events_after(self, after_id: int, *, limit: int) -> list[dict[str, Any]]:
        """Rows after ``after_id``, oldest first, as a webhook or an automation reads them."""
        fence, params = fence_sql(self._fence, "e.project_id")
        where = " AND ".join(["e.id > ?", *fence])
        sql = f"{_READ} WHERE {where} ORDER BY e.id LIMIT ?"
        async with self._db.query(sql, (after_id, *params, limit)) as cur:
            return [_event_row(r) async for r in cur]

    async def list_record_events(
        self, *, since: datetime, limit: int, before_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Rows at or after ``since``, newest first, below ``before_id`` when given, as a preview
        or a backtest shows them: without a deleted record's values."""
        fence, fence_params = fence_sql(self._fence, "e.project_id")
        clauses, params = ["e.at >= ?", *fence], [utc_iso(since), *fence_params]
        if before_id is not None:
            clauses.append("e.id < ?")
            params.append(before_id)
        sql = f"{_RECENT} WHERE {' AND '.join(clauses)} ORDER BY e.id DESC LIMIT ?"
        async with self._db.query(sql, (*params, limit)) as cur:
            return [_event_row(r) async for r in cur]

    async def get_log_ends(self) -> tuple[int, int]:
        """The last id of the item change log and of this one, as one statement sees them: the
        moment a reader of both reads up to."""
        row = await self._db.fetch_one(
            "SELECT (SELECT COALESCE(MAX(id), 0) FROM item_changes), "
            "(SELECT COALESCE(MAX(id), 0) FROM record_events)"
        )
        return (int(row[0]), int(row[1])) if row else (0, 0)

    async def list_event_values_of_type(
        self, type_id: str, *, after_id: int, limit: int
    ) -> list[dict[str, Any]]:
        """The rows of a type that hold values, in log order: ``id``, ``diff`` and ``data``."""
        fence, params = fence_sql(self._fence, "project_id")
        where = " AND ".join(["type_id = ?", "id > ?", *fence])
        sql = (
            f"SELECT id, diff_json, data_json, NULL AS archived FROM record_events WHERE {where} "
            "AND (diff_json IS NOT NULL OR data_json IS NOT NULL) ORDER BY id LIMIT ?"
        )
        async with self._db.query(sql, (type_id, after_id, *params, limit)) as cur:
            return [_event_row(r) async for r in cur]

    async def list_history_values_of_type(
        self, type_id: str, *, after_id: int, limit: int
    ) -> list[dict[str, Any]]:
        """The same for the History of the type's records, which holds no ``data``."""
        fence, params = fence_sql(self._fence, "r.project_id")
        where = " AND ".join(["r.type_id = ?", "c.id > ?", "c.diff_json IS NOT NULL", *fence])
        sql = (
            "SELECT c.id, c.diff_json, NULL AS data_json, NULL AS archived FROM record_changes c "
            f"JOIN records r ON r.id = c.record_id WHERE {where} ORDER BY c.id LIMIT ?"
        )
        async with self._db.query(sql, (type_id, after_id, *params, limit)) as cur:
            return [_event_row(r) async for r in cur]

    @writes
    async def update_history_values(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Store History rows' ``diff`` after a type edit."""
        await self._db.executemany(
            "UPDATE record_changes SET diff_json = ? WHERE id = ?",
            [(json.dumps(r["diff"]), r["id"]) for r in rows],
        )

    @writes
    async def update_event_values(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Store rows' ``diff`` and ``data`` after a type edit; values erased meanwhile (their
        record was deleted and every reader is done) stay erased."""
        await self._db.executemany(
            "UPDATE record_events SET "
            "diff_json = CASE WHEN diff_json IS NULL THEN NULL ELSE ? END, "
            "data_json = CASE WHEN data_json IS NULL THEN NULL ELSE ? END WHERE id = ?",
            [(*(None if r[k] is None else json.dumps(r[k]) for k in ("diff", "data")), r["id"])
             for r in rows],
        )  # fmt: skip

    async def count_record_events_after(self, after_id: int) -> int:
        fence, params = fence_sql(self._fence, "project_id")
        where = " AND ".join(["id > ?", *fence])
        sql = f"SELECT COUNT(*) FROM record_events WHERE {where}"
        async with self._db.query(sql, (after_id, *params)) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def add_record_deletion(self, record_id: str, *, actor: str, actor_kind: str) -> None:
        """Log that a record is about to be deleted for good, with its last values."""
        await self._db.execute(
            "INSERT INTO record_events (record_id, type_id, project_id, op, actor, actor_kind, "
            "data_json, at) SELECT id, type_id, project_id, 'delete', ?, ?, data_json, ? "
            "FROM records WHERE id = ?",
            (actor, actor_kind, datetime.now(UTC).isoformat(), record_id),
        )

    @writes
    async def clear_deleted_record_events(self, record_id: str | None = None) -> None:
        """Erase the values of deleted records (or of one) from the rows every reader has read;
        that something happened to them stays until the rows are pruned."""
        only, params = (" AND record_id = ?", (record_id,)) if record_id else ("", ())
        await self._db.execute(
            "UPDATE record_events SET diff_json = NULL, data_json = NULL "
            "WHERE (diff_json IS NOT NULL OR data_json IS NOT NULL) AND NOT EXISTS "
            "(SELECT 1 FROM records r WHERE r.id = record_events.record_id) "
            f"AND NOT {_UNREAD}{only}",
            params,
        )

    @writes
    async def prune_record_events(self, now: datetime | None = None) -> None:
        """Drop rows older than 90 days that every reader has read, and erase the values of
        deleted records once read."""
        cutoff = (now or datetime.now(UTC)) - _KEPT
        await self._db.execute(
            f"DELETE FROM record_events WHERE at < ? AND NOT {_UNREAD}", (utc_iso(cutoff),)
        )
        await self.clear_deleted_record_events()


__all__ = ["RecordEventsMixin"]
