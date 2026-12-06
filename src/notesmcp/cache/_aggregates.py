"""Exact counts, tallies and group-by summaries computed in SQL."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar
from zoneinfo import ZoneInfo

import aiosqlite

from notesmcp.cache._types import ItemTally, instant, utc_iso
from notesmcp.core.errors import ValidationError

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)


def _local_strftime(value: str | None, fmt: str, zone: str) -> str | None:
    """SQL ``local_strftime(ts, fmt, zone)``: ``ts`` formatted in IANA ``zone``.

    SQLite's own date functions only know UTC and fixed offsets, which puts items in the wrong
    day, week or month for any other zone (and on DST days). A malformed ``ts`` gives NULL, so one
    bad stored value cannot fail a whole summary.
    """
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        logger.debug("local_strftime_unparseable", extra={"value": value[:40]})
        return None
    aware = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(zone)).strftime(fmt)


async def register_time_functions(conn: aiosqlite.Connection) -> None:
    """Make ``local_strftime`` available to queries on ``conn``."""
    await conn.create_function("local_strftime", 3, _local_strftime, deterministic=True)


def _unicode_lower(value: str | None) -> str | None:
    """SQL ``ulower(text)``: lower-cased in every script (SQLite's ``lower`` is ASCII only)."""
    return None if value is None else value.lower()


async def register_text_functions(conn: aiosqlite.Connection) -> None:
    """Make ``ulower`` available to queries on ``conn``."""
    await conn.create_function("ulower", 1, _unicode_lower, deterministic=True)


class AggregatesMixin(CacheHost):
    """Exact counts, tallies and group-by summaries computed in SQL."""

    async def count_items(
        self,
        *,
        source: str | None = None,
        assigned_to_me: bool | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        include_archived: bool = True,
    ) -> int:
        """Exact ``COUNT(*)`` of real (non-placeholder) items; never loads rows."""
        conn = self._require_conn()
        wheres = ["is_placeholder = 0"]
        params: list[Any] = []
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if assigned_to_me is not None:
            wheres.append("assigned_to_me = ?")
            params.append(int(assigned_to_me))
        if is_task is not None:
            wheres.append("is_task = ?")
            params.append(int(is_task))
        if done is not None:
            wheres.append("done = ?")
            params.append(int(done))
        if not include_archived:
            wheres.append("archived = 0")
        async with conn.execute(
            "SELECT COUNT(*) AS n FROM items WHERE " + " AND ".join(wheres), params
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"]) if row else 0

    async def count_items_by_source(
        self,
        *,
        assigned_to_me: bool | None = None,
        done: bool | None = None,
        include_archived: bool = True,
    ) -> dict[str, int]:
        """``count_items`` for every source at once, in one grouped query."""
        conn = self._require_conn()
        wheres = ["is_placeholder = 0"]
        params: list[Any] = []
        if assigned_to_me is not None:
            wheres.append("assigned_to_me = ?")
            params.append(int(assigned_to_me))
        if done is not None:
            wheres.append("done = ?")
            params.append(int(done))
        if not include_archived:
            wheres.append("archived = 0")
        async with conn.execute(
            "SELECT source, COUNT(*) AS n FROM items WHERE "
            + " AND ".join(wheres)
            + " GROUP BY source",
            params,
        ) as cur:
            return {str(row["source"]): int(row["n"]) async for row in cur}

    async def assigned_external_ids(self, source: str) -> set[str]:
        """The ``external_id`` of every real item of ``source`` flagged assigned to me.

        Archived and snoozed items are included; only the ids are read, never the rows.
        """
        conn = self._require_conn()
        async with conn.execute(
            "SELECT external_id FROM items WHERE is_placeholder = 0 AND source = ? "
            "AND assigned_to_me = 1 AND external_id IS NOT NULL AND external_id != ''",
            (source,),
        ) as cur:
            return {str(row["external_id"]) async for row in cur}

    async def tally_by(
        self, column: str, *, source: str | None = None, include_archived: bool = False
    ) -> dict[str, ItemTally]:
        """Item counts grouped by ``source`` or ``project_id`` (NULL groups are omitted)."""
        if column not in {"source", "project_id"}:
            raise ValidationError(field="column", reason=f"cannot tally by {column!r}")
        conn = self._require_conn()
        wheres = ["is_placeholder = 0", f"{column} IS NOT NULL"]
        params: list[Any] = []
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if not include_archived:
            wheres.append("archived = 0")
        sql = (
            f"SELECT {column} AS grp, COUNT(*) AS total, "
            "SUM(CASE WHEN done = 0 THEN 1 ELSE 0 END) AS open_all, "
            "SUM(CASE WHEN is_task = 1 AND done = 0 THEN 1 ELSE 0 END) AS open_tasks, "
            "SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END) AS done "
            f"FROM items WHERE {' AND '.join(wheres)} GROUP BY {column}"
        )
        async with conn.execute(sql, params) as cur:
            return {
                str(r["grp"]): ItemTally(
                    total=int(r["total"]),
                    open_all=int(r["open_all"]),
                    open_tasks=int(r["open_tasks"]),
                    done=int(r["done"]),
                )
                async for r in cur
            }

    async def tag_counts(
        self, *, source: str | None = None, include_archived: bool = True
    ) -> dict[str, int]:
        """``{tag_id: item count}`` computed with GROUP BY over ``item_tags``."""
        conn = self._require_conn()
        wheres = ["i.is_placeholder = 0"]
        params: list[Any] = []
        if source is not None:
            wheres.append("i.source = ?")
            params.append(source)
        if not include_archived:
            wheres.append("i.archived = 0")
        # Pinned: a wider index covering these columns would be scanned instead, twice as slow.
        sql = (
            "SELECT it.tag_id AS tag_id, COUNT(*) AS n FROM item_tags it "
            "JOIN items i INDEXED BY idx_items_id_state ON i.id = it.item_id "
            f"WHERE {' AND '.join(wheres)} GROUP BY it.tag_id"
        )
        async with conn.execute(sql, params) as cur:
            return {str(r["tag_id"]): int(r["n"]) async for r in cur}

    async def daily_counts(
        self, column: str, *, since: datetime, zone: str, source: str | None = None
    ) -> dict[str, int]:
        """``{YYYY-MM-DD: count}`` of items with created_at or done_at on or after ``since``.

        Days are calendar days in IANA ``zone``.
        """
        if column not in {"created_at", "done_at"}:
            raise ValidationError(field="column", reason=f"cannot bucket by {column!r}")
        conn = self._require_conn()
        wheres = ["is_placeholder = 0", "archived = 0", f"{instant(column)} >= julianday(?)"]
        params: list[Any] = [zone, utc_iso(since)]
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        sql = (
            f"SELECT local_strftime({column}, '%Y-%m-%d', ?) AS day, COUNT(*) AS n FROM items "
            f"WHERE {' AND '.join(wheres)} GROUP BY day"
        )
        async with conn.execute(sql, params) as cur:
            return {str(r["day"]): int(r["n"]) async for r in cur}

    SUMMARY_DIMENSIONS: ClassVar[tuple[str, ...]] = (
        "source",
        "project",
        "status",
        "assignee",
        "tag",
        "due_week",
        "created_month",
        "done_week",
    )

    async def summarize(
        self,
        dimensions: list[str],
        *,
        day_start: datetime,
        zone: str,
        source: str | None = None,
        is_task: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Counts grouped by up to two dimensions, computed with one SQL ``GROUP BY``.

        Each row carries the group labels and ``count`` / ``open`` / ``done`` / ``overdue`` /
        ``waiting``. Items missing a value land in an explicit bucket (``No project``,
        ``Unassigned``, ``No due date``, ``No tag``, ``Not done``) instead of disappearing.
        ``day_start`` is the first instant of today: tasks due before it are overdue. Weeks and
        months are calendar weeks and months in IANA ``zone``.
        """
        if not 1 <= len(dimensions) <= 2:
            raise ValidationError(field="group_by", reason="group by one or two dimensions")
        if len(set(dimensions)) != len(dimensions):
            raise ValidationError(field="group_by", reason="dimensions must differ")
        unknown = [d for d in dimensions if d not in self.SUMMARY_DIMENSIONS]
        if unknown:
            raise ValidationError(field="group_by", reason=f"unknown dimension {unknown[0]!r}")
        today = utc_iso(day_start)
        blocked = (
            "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            "WHERE d.blocked_id = i.id AND b.done = 0 AND b.archived = 0)"
        )
        status = (
            "CASE WHEN i.done = 1 THEN 'done' WHEN i.due_at IS NOT NULL "
            f"AND {instant('i.due_at')} < julianday(?) "
            f"THEN 'overdue' WHEN {blocked} THEN 'waiting' ELSE 'open' END"
        )
        assignee = (
            "COALESCE(NULLIF(json_extract(i.raw_payload, '$.assignee.displayName'), ''), "
            "NULLIF(json_extract(i.raw_payload, '$.assignee.login'), ''), "
            "NULLIF(json_extract(i.raw_payload, '$.assignee.uniqueName'), ''), 'Unassigned')"
        )
        exprs = {
            "source": "i.source",
            "project": "COALESCE(p.name, 'No project')",
            "status": status,
            "assignee": assignee,
            "tag": "COALESCE(tg.name, 'No tag')",
            "due_week": "COALESCE(local_strftime(i.due_at, '%G-W%V', ?), 'No due date')",
            "created_month": "local_strftime(i.created_at, '%Y-%m', ?)",
            "done_week": "COALESCE(local_strftime(i.done_at, '%G-W%V', ?), 'Not done')",
        }
        joins = ["LEFT JOIN projects p ON p.id = i.project_id"]
        if "tag" in dimensions:
            joins.append(
                "LEFT JOIN item_tags it ON it.item_id = i.id LEFT JOIN tags tg ON tg.id = it.tag_id"
            )
        label_params = [
            today if dim == "status" else zone
            for dim in dimensions
            if dim in {"status", "due_week", "created_month", "done_week"}
        ]
        labels = [f"{exprs[dim]} AS g{n}" for n, dim in enumerate(dimensions)]
        params: list[Any] = []
        wheres = ["i.is_placeholder = 0", "i.archived = 0"]
        if source is not None:
            wheres.append("i.source = ?")
            params.append(source)
        if is_task is not None:
            wheres.append("i.is_task = ?")
            params.append(int(is_task))
        group = ", ".join(f"g{n}" for n in range(len(dimensions)))
        sql = (
            f"SELECT {', '.join(labels)}, COUNT(DISTINCT i.id) AS count, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 THEN i.id END) AS open, "
            "COUNT(DISTINCT CASE WHEN i.done = 1 THEN i.id END) AS done, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 AND i.due_at IS NOT NULL "
            f"AND {instant('i.due_at')} < julianday(?) THEN i.id END) AS overdue, "
            f"COUNT(DISTINCT CASE WHEN i.done = 0 AND {blocked} THEN i.id END) AS waiting "
            f"FROM items i {' '.join(joins)} WHERE {' AND '.join(wheres)} "
            f"GROUP BY {group} ORDER BY count DESC, {group}"
        )
        conn = self._require_conn()
        # Placeholders appear in this order: group labels, overdue column, WHERE clause.
        async with conn.execute(sql, [*label_params, today, *params]) as cur:
            rows = [dict(r) async for r in cur]
        return [
            {
                "group": [str(r[f"g{n}"]) for n in range(len(dimensions))],
                "count": int(r["count"]),
                "open": int(r["open"]),
                "done": int(r["done"]),
                "overdue": int(r["overdue"]),
                "waiting": int(r["waiting"]),
            }
            for r in rows
        ]
