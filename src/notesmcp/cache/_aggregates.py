"""Exact counts, tallies and group-by summaries computed in SQL."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from notesmcp.cache._types import (
    SYNCED_ASSIGNEE_SQL,
    ItemTally,
    ProjectTaskFigures,
    fence_sql,
    instant,
    search_filters_sql,
    utc_iso,
    visible_items_sql,
)
from notesmcp.core.errors import ValidationError
from notesmcp.core.fence import Fence
from notesmcp.core.models import SUMMARY_DAY_COLUMNS, SUMMARY_DIMENSIONS, ItemQuery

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
        async with self._db.query(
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
              SUM(CASE WHEN o.due_at IS NOT NULL THEN 1 ELSE 0 END) AS dated,
              SUM(CASE WHEN o.due_at IS NOT NULL AND {instant("o.due_at")} < julianday(?)
                THEN 1 ELSE 0 END) AS overdue,
              s.source, n.id AS next_id, n.title AS next_title, n.due_at AS next_due
            FROM open o
            JOIN by_source s ON s.project_id = o.project_id AND s.rank = 1
            LEFT JOIN next n ON n.project_id = o.project_id AND n.rank = 1
            GROUP BY o.project_id, s.source, n.id, n.title, n.due_at
            """,
            (*fence_params, utc_iso(overdue_before)),
        ) as cur:
            return [dict(r) async for r in cur]

    async def get_project_task_figures(
        self, project_id: str, *, overdue_before: datetime, week_ends: Sequence[datetime]
    ) -> ProjectTaskFigures:
        """Every count the project page shows, in one read over the tasks its lists show
        (snoozed tasks count; archived tasks and an archived project's do not). Waiting is open,
        blocked and not overdue: an overdue task that also waits on a blocker is overdue."""
        overdue, overdue_params = search_filters_sql(ItemQuery(overdue_before=overdue_before))
        blocked, _ = search_filters_sql(ItemQuery(blocked=True))
        visible, visible_params = visible_items_sql(include_snoozed=True, fence=self._fence)
        where = " AND ".join(["is_placeholder = 0", *visible, "project_id = ?", "is_task = 1"])
        where_params = [*visible_params, project_id]
        sums = [
            f"(SELECT due_at FROM items WHERE {where} AND {overdue[0]} "
            f"ORDER BY {instant('due_at')}, id LIMIT 1) AS oldest_due",
            "COUNT(*) AS total",
            "COALESCE(SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END), 0) AS done",
            f"COALESCE(SUM(CASE WHEN {overdue[0]} THEN 1 ELSE 0 END), 0) AS overdue",
            f"COALESCE(SUM(CASE WHEN {overdue[0]} THEN 0 "
            f"WHEN done = 0 AND {blocked[0]} THEN 1 ELSE 0 END), 0) AS waiting",
        ]
        params: list[Any] = [*where_params, *overdue_params, *overdue_params, *overdue_params]
        for n, end in enumerate(week_ends):
            sums.append(f"COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS c{n}")
            sums.append(
                f"COALESCE(SUM(CASE WHEN done = 1 AND done_at >= ? THEN 1 ELSE 0 END), 0) AS d{n}"
            )
            params.extend([utc_iso(end), utc_iso(end)])
        params.extend(where_params)
        async with self._db.query(
            f"SELECT {', '.join(sums)} FROM items WHERE {where}", params
        ) as cur:
            row = await cur.fetchone()
        if row is None:  # an aggregate without GROUP BY always answers one row
            raise RuntimeError("project task figures returned no row")
        weeks = range(len(week_ends))
        return ProjectTaskFigures(
            total=int(row["total"]),
            done=int(row["done"]),
            overdue=int(row["overdue"]),
            waiting=int(row["waiting"]),
            oldest_due=row["oldest_due"],
            created_after=tuple(int(row[f"c{n}"]) for n in weeks),
            done_after=tuple(int(row[f"d{n}"]) for n in weeks),
        )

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
        db = self._db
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
        async with db.query(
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
        db = self._db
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
        async with db.query(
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
        db = self._db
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
        async with db.query(sql, params) as cur:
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
        self,
        *,
        source: str | None = None,
        include_archived: bool = True,
        tag_ids: Sequence[str] | None = None,
    ) -> dict[str, int]:
        """``{tag_id: item count}`` computed with GROUP BY over ``item_tags``; ``tag_ids``
        counts only those tags (a tag write answers its own count without counting all)."""
        db = self._db
        wheres = ["i.is_placeholder = 0"]
        params: list[Any] = []
        if tag_ids is not None:
            if not tag_ids:
                return {}
            wheres.append(f"it.tag_id IN ({', '.join('?' for _ in tag_ids)})")
            params.extend(tag_ids)
        if source is not None:
            wheres.append("i.source = ?")
            params.append(source)
        if not include_archived:
            wheres.append("i.archived = 0")
        _add_fence(wheres, params, self._fence, "i.project_id")
        # Pinned: a wider index covering these columns would be scanned instead, twice as slow.
        sql = (
            "SELECT it.tag_id AS tag_id, COUNT(*) AS n FROM item_tags it "
            f"JOIN items i {db.index_hint('idx_items_id_state')} ON i.id = it.item_id "
            f"WHERE {' AND '.join(wheres)} GROUP BY it.tag_id"
        )
        async with db.query(sql, params) as cur:
            return {str(r["tag_id"]): int(r["n"]) async for r in cur}

    async def count_by_day(
        self, column: str, *, since: datetime, zone: str, source: str | None = None
    ) -> dict[str, int]:
        """``{YYYY-MM-DD: count}`` of items with created_at or done_at on or after ``since``.

        Days are calendar days in IANA ``zone``. Both columns are stored as UTC text, so the
        bound is compared as text and the range is read through an index.
        """
        if column not in {"created_at", "done_at"}:
            raise ValidationError(field="column", reason=f"cannot bucket by {column!r}")
        db = self._db
        wheres = ["is_placeholder = 0", "archived = 0", f"{column} >= ?"]
        params: list[Any] = [zone, utc_iso(since)]
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        _add_fence(wheres, params, self._fence, "project_id")
        sql = (
            f"SELECT local_strftime({column}, '%Y-%m-%d', ?) AS day, COUNT(*) AS n FROM items "
            f"WHERE {' AND '.join(wheres)} GROUP BY day"
        )
        async with db.query(sql, params) as cur:
            return {str(r["day"]): int(r["n"]) async for r in cur}

    SUMMARY_DIMENSIONS: ClassVar[tuple[str, ...]] = SUMMARY_DIMENSIONS

    async def count_grouped(
        self,
        dimensions: Sequence[str],
        *,
        day_start: datetime,
        zone: str,
        source: str | None = None,
        is_task: bool | None = None,
        since: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Counts grouped by up to two dimensions, computed with one SQL ``GROUP BY``.

        Each row carries the group labels, their ``keys`` and ``count`` / ``open`` / ``done`` /
        ``overdue`` / ``waiting``. A project is grouped by its id (two projects may share a name)
        and keyed by it, ``''`` for none; a due week is keyed ``YYYY-Www`` or ``none``; every
        other key is its label. Items missing a value land in an explicit bucket (``No project``,
        ``Unassigned``, ``No due date``, ``No tag``, ``Not done``) instead of disappearing.
        ``day_start`` is the first instant of today: tasks due before it are overdue. Weeks and
        months are calendar weeks and months in IANA ``zone``. Only what the lists show is
        counted (no archived items, nothing in an archived project, nothing snoozed), and a note
        has the status ``note``, never a task status. ``waiting`` leaves overdue tasks to
        ``overdue``, as the status and the Tasks tabs do. A day (``created_day``, ``done_day``)
        is keyed ``YYYY-MM-DD``; ``since`` keeps only items whose grouped day starts at or after
        it, and needs a day dimension.
        """
        if not 1 <= len(dimensions) <= 2:
            raise ValidationError(field="group_by", reason="group by one or two dimensions")
        if len(set(dimensions)) != len(dimensions):
            raise ValidationError(field="group_by", reason="dimensions must differ")
        unknown = [d for d in dimensions if d not in self.SUMMARY_DIMENSIONS]
        if unknown:
            raise ValidationError(field="group_by", reason=f"unknown dimension {unknown[0]!r}")
        day_columns = [SUMMARY_DAY_COLUMNS[d] for d in dimensions if d in SUMMARY_DAY_COLUMNS]
        if since is not None and not day_columns:
            raise ValidationError(
                field="days", reason="needs a created_day or done_day dimension in group_by"
            )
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
            "created_day": "local_strftime(i.created_at, '%Y-%m-%d', :zone)",
            "done_week": "COALESCE(local_strftime(i.done_at, '%G-W%V', :zone), 'Not done')",
            "done_day": "COALESCE(local_strftime(i.done_at, '%Y-%m-%d', :zone), 'Not done')",
        }
        # What a label stands for, where the label alone is ambiguous or worded for people.
        keys = {
            "project": "COALESCE(p.id, '')",
            "due_week": "COALESCE(local_strftime(i.due_at, '%G-W%V', :zone), 'none')",
        }
        joins = ["LEFT JOIN projects p ON p.id = i.project_id"]
        if "tag" in dimensions:
            joins.append(
                "LEFT JOIN item_tags it ON it.item_id = i.id LEFT JOIN tags tg ON tg.id = it.tag_id"
            )
        labels = [
            f"{exprs[dim]} AS g{n}, {keys.get(dim, exprs[dim])} AS k{n}"
            for n, dim in enumerate(dimensions)
        ]
        params: dict[str, Any] = {"today": today, "zone": zone}
        # What the lists show: no archived items, nothing in an archived project, nothing snoozed.
        visible, shown_params = visible_items_sql("i.", fence=self._fence)
        # Its ``?`` values come in order across the clauses (the fence's ids, then now), so they
        # are numbered once over the whole list.
        numbered = iter(range(len(shown_params)))
        visible = [re.sub(r"\?", lambda _: f":visible{next(numbered)}", c) for c in visible]
        params.update({f"visible{n}": value for n, value in enumerate(shown_params)})
        wheres = ["i.is_placeholder = 0", *visible]
        if source is not None:
            wheres.append("i.source = :source")
            params["source"] = source
        if is_task is not None:
            wheres.append("i.is_task = :is_task")
            params["is_task"] = int(is_task)
        if since is not None:
            wheres.extend(f"{instant('i.' + c)} >= julianday(:since)" for c in day_columns)
            params["since"] = utc_iso(since)
        group = ", ".join(f"k{n}, g{n}" for n in range(len(dimensions)))
        by_label = ", ".join(f"g{n}, k{n}" for n in range(len(dimensions)))
        sql = (
            f"SELECT {', '.join(labels)}, COUNT(DISTINCT i.id) AS count, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 THEN i.id END) AS open, "
            "COUNT(DISTINCT CASE WHEN i.done = 1 THEN i.id END) AS done, "
            f"COUNT(DISTINCT CASE WHEN i.done = 0 AND {overdue} THEN i.id END) AS overdue, "
            "COUNT(DISTINCT CASE WHEN i.done = 0 AND i.is_task = 1 "
            f"AND NOT COALESCE({overdue}, FALSE) AND {blocked} "
            "THEN i.id END) "
            "AS waiting "
            f"FROM items i {' '.join(joins)} WHERE {' AND '.join(wheres)} "
            f"GROUP BY {group} ORDER BY count DESC, {by_label}"
        )
        db = self._db
        async with db.query(sql, params) as cur:
            rows = [dict(r) async for r in cur]
        return [
            {
                "group": [str(r[f"g{n}"]) for n in range(len(dimensions))],
                "keys": [str(r[f"k{n}"]) for n in range(len(dimensions))],
                "count": int(r["count"]),
                "open": int(r["open"]),
                "done": int(r["done"]),
                "overdue": int(r["overdue"]),
                "waiting": int(r["waiting"]),
            }
            for r in rows
        ]
