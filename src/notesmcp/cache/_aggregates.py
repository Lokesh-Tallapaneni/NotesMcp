"""Exact counts, tallies and group-by summaries computed in SQL."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar
from zoneinfo import ZoneInfo

import aiosqlite

from notesmcp.cache._types import (
    SYNCED_ASSIGNEE_SQL,
    ItemTally,
    fence_sql,
    instant,
    utc_iso,
    visible_items_sql,
)
from notesmcp.core.errors import ValidationError
from notesmcp.core.fence import Fence

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)


def _add_visible(wheres: list[str], params: list[Any], fence: Fence | None) -> None:
    """Narrow a count to what the lists show: no archived, archived-project or snoozed items."""
    clauses, values = visible_items_sql(fence=fence)
    wheres.extend(clauses)
    params.extend(values)


def _add_fence(wheres: list[str], params: list[Any], fence: Fence | None, column: str) -> None:
    """Narrow a count to a fenced key's projects (a no-op without a fence)."""
    clauses, values = fence_sql(fence, column)
    wheres.extend(clauses)
    params.extend(values)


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

    async def list_open_task_figures(self, *, overdue_before: datetime) -> list[dict[str, Any]]:
        """Open-task figures per project in one grouped read, for the Projects page.

        Each row: ``project_id``, ``open``, ``overdue`` (due before ``overdue_before``),
        ``dated``, the next task due (``next_id``, ``next_title``, ``next_due``) and the
        ``source`` most of its open tasks come from (a tie goes to the first task in due order,
        undated first).
        Snoozed tasks count; archived tasks and archived projects do not.
        """
        clauses, fence_params = fence_sql(self._fence, "project_id")
        fence = "".join(f" AND {c}" for c in clauses)
        async with self._require_conn().execute(
            f"""
            WITH open AS (
              SELECT id, title, due_at, source, project_id,
                ROW_NUMBER() OVER (
                  PARTITION BY project_id ORDER BY COALESCE({instant("due_at")}, 0), id
                ) AS pos
              FROM items
              WHERE is_placeholder = 0 AND archived = 0 AND is_task = 1 AND done = 0
                AND project_id IS NOT NULL
                AND project_id NOT IN (SELECT id FROM projects WHERE archived = 1){fence}
            ),
            by_source AS (
              SELECT project_id, source, ROW_NUMBER() OVER (
                PARTITION BY project_id ORDER BY COUNT(*) DESC, MIN(pos)
              ) AS rank
              FROM open GROUP BY project_id, source
            ),
            next AS (
              SELECT project_id, id, title, due_at, ROW_NUMBER() OVER (
                PARTITION BY project_id ORDER BY {instant("due_at")}, id
              ) AS rank
              FROM open WHERE due_at IS NOT NULL
            )
            SELECT o.project_id, COUNT(*) AS open,
              SUM(o.due_at IS NOT NULL) AS dated,
              SUM(o.due_at IS NOT NULL AND {instant("o.due_at")} < julianday(?)) AS overdue,
              s.source, n.id AS next_id, n.title AS next_title, n.due_at AS next_due
            FROM open o
            JOIN by_source s ON s.project_id = o.project_id AND s.rank = 1
            LEFT JOIN next n ON n.project_id = o.project_id AND n.rank = 1
            GROUP BY o.project_id
            """,
            (*fence_params, utc_iso(overdue_before)),
        ) as cur:
            return [dict(r) async for r in cur]

    async def count_items(
        self,
        *,
        source: str | None = None,
        assigned_to_me: bool | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        include_archived: bool = True,
        visible_only: bool = False,
    ) -> int:
        """Exact ``COUNT(*)`` of real (non-placeholder) items; never loads rows.

        ``visible_only`` counts what the lists show (:func:`visible_items_sql`).
        """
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
        if visible_only:
            _add_visible(wheres, params, self._fence)
        else:
            _add_fence(wheres, params, self._fence, "project_id")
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
        _add_fence(wheres, params, self._fence, "project_id")
        async with conn.execute(
            "SELECT source, COUNT(*) AS n FROM items WHERE "
            + " AND ".join(wheres)
            + " GROUP BY source",
            params,
        ) as cur:
            return {str(row["source"]): int(row["n"]) async for row in cur}

    async def count_by(
        self,
        column: str,
        *,
        source: str | None = None,
        include_archived: bool = False,
        visible_only: bool = False,
    ) -> dict[str, ItemTally]:
        """Item counts grouped by ``source`` or ``project_id`` (NULL groups are omitted).

        ``visible_only`` counts what the lists show (:func:`visible_items_sql`).
        """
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
        if visible_only:
            _add_visible(wheres, params, self._fence)
        else:
            _add_fence(wheres, params, self._fence, "project_id")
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

    async def count_items_per_tag(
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
        _add_fence(wheres, params, self._fence, "i.project_id")
        # Pinned: a wider index covering these columns would be scanned instead, twice as slow.
        sql = (
            "SELECT it.tag_id AS tag_id, COUNT(*) AS n FROM item_tags it "
            "JOIN items i INDEXED BY idx_items_id_state ON i.id = it.item_id "
            f"WHERE {' AND '.join(wheres)} GROUP BY it.tag_id"
        )
        async with conn.execute(sql, params) as cur:
            return {str(r["tag_id"]): int(r["n"]) async for r in cur}

    async def count_by_day(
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
        _add_fence(wheres, params, self._fence, "project_id")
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

    async def count_grouped(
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
        months are calendar weeks and months in IANA ``zone``. Only what the lists show is
        counted (no archived items, nothing in an archived project, nothing snoozed), and a note
        has the status ``note``, never a task status. ``waiting`` leaves overdue tasks to
        ``overdue``, as the status and the Tasks tabs do.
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
        overdue = (
            f"i.is_task = 1 AND i.due_at IS NOT NULL AND {instant('i.due_at')} < julianday(:today)"
        )
        status = (
            "CASE WHEN i.is_task = 0 THEN 'note' WHEN i.done = 1 THEN 'done' "
            f"WHEN {overdue} THEN 'overdue' WHEN {blocked} THEN 'waiting' ELSE 'open' END"
        )
        # A local item's own assignee first, as row_assignee reads it.
        assignee = (
            "COALESCE((SELECT a.assignee FROM item_assignees a WHERE a.item_id = i.id), "
            f"{SYNCED_ASSIGNEE_SQL.format(p='i.')}, 'Unassigned')"
        )
        exprs = {
            "source": "i.source",
            "project": "COALESCE(p.name, 'No project')",
            "status": status,
            "assignee": assignee,
            "tag": "COALESCE(tg.name, 'No tag')",
            "due_week": "COALESCE(local_strftime(i.due_at, '%G-W%V', :zone), 'No due date')",
            "created_month": "local_strftime(i.created_at, '%Y-%m', :zone)",
            "done_week": "COALESCE(local_strftime(i.done_at, '%G-W%V', :zone), 'Not done')",
        }
        joins = ["LEFT JOIN projects p ON p.id = i.project_id"]
        if "tag" in dimensions:
            joins.append(
                "LEFT JOIN item_tags it ON it.item_id = i.id LEFT JOIN tags tg ON tg.id = it.tag_id"
            )
        labels = [f"{exprs[dim]} AS g{n}" for n, dim in enumerate(dimensions)]
        params: dict[str, Any] = {"today": today, "zone": zone}
        # What the lists show: no archived items, nothing in an archived project, nothing snoozed.
        visible, shown_params = visible_items_sql("i.", fence=self._fence)
        for n, value in enumerate(shown_params):
            visible = [clause.replace("?", f":visible{n}", 1) for clause in visible]
            params[f"visible{n}"] = value
        wheres = ["i.is_placeholder = 0", *visible]
        if source is not None:
            wheres.append("i.source = :source")
            params["source"] = source
        if is_task is not None:
            wheres.append("i.is_task = :is_task")
            params["is_task"] = int(is_task)
        group = ", ".join(f"g{n}" for n in range(len(dimensions)))
        sql = (
            f"SELECT {', '.join(labels)}, COUNT(DISTINCT i.id) AS count, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 THEN i.id END) AS open, "
            "COUNT(DISTINCT CASE WHEN i.done = 1 THEN i.id END) AS done, "
            f"COUNT(DISTINCT CASE WHEN i.done = 0 AND {overdue} THEN i.id END) AS overdue, "
            f"COUNT(DISTINCT CASE WHEN i.done = 0 AND i.is_task = 1 AND COALESCE({overdue}, 0) = 0 "
            f"AND {blocked} "
            "THEN i.id END) "
            "AS waiting "
            f"FROM items i {' '.join(joins)} WHERE {' AND '.join(wheres)} "
            f"GROUP BY {group} ORDER BY count DESC, {group}"
        )
        conn = self._require_conn()
        async with conn.execute(sql, params) as cur:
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
