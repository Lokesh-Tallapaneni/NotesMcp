"""The one filtered, ordered, paged read over the items table."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

import aiosqlite

from notesmcp.cache._types import fold_function, instant, search_filters_sql, utc_iso
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy

Projection = Literal["row", "summary", "title", "count", "count_by_project"]
# "summary" is every column but body and raw_payload: list read models never show them, and
# loading thousands of bodies is most of a list's cost.
# A local item's free-text assignee lives beside it (item_assignees); one primary-key lookup a row.
LOCAL_ASSIGNEE = (
    "(SELECT assignee FROM item_assignees a WHERE a.item_id = items.id) AS local_assignee"
)
SUMMARY_COLUMNS = (
    "id, source, external_id, external_url, title, is_task, done, done_at, due_at, "
    "snoozed_until, project_id, assigned_to_me, archived, created_at, updated_at, "
    "parent_item_id, is_placeholder, " + LOCAL_ASSIGNEE
)
_PROJECTIONS: dict[Projection, str] = {
    "row": "*, " + LOCAL_ASSIGNEE,
    "summary": SUMMARY_COLUMNS,
    "title": "title",
    "count": "COUNT(*) AS n",
    "count_by_project": "project_id AS grp, COUNT(*) AS n",
}
_COUNTS: frozenset[Projection] = frozenset({"count", "count_by_project"})


MIN_MENTION_LENGTH = 4
# Word runs as the search index's tokenizer sees them (no quotes, so safe inside an FTS phrase).
_WORD = re.compile(r"[^\W_]+", flags=re.UNICODE)


class ItemRowsMixin:
    """``find_item_rows``: every item list in the app goes through this one query."""

    if TYPE_CHECKING:

        def _require_conn(self) -> aiosqlite.Connection: ...

    async def find_item_rows(
        self,
        *,
        source: str | None = None,
        assigned_to_me: bool | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        due_before: datetime | None = None,
        due_after: datetime | None = None,
        include_snoozed: bool = False,
        include_archived: bool = False,
        project_id: str | None = None,
        tag_ids: frozenset[str] | None = None,
        no_project: bool = False,
        snoozed_between: tuple[datetime, datetime] | None = None,
        has_due: bool | None = None,
        archived_only: bool = False,
        pinned: bool | None = None,
        after: tuple[str, str] | None = None,
        created_after: datetime | None = None,
        done_after: datetime | None = None,
        updated_before: datetime | None = None,
        ready_only: bool = False,
        project_name: str | None = None,
        tags: tuple[str, ...] = (),
        blocked: bool = False,
        assignee: str | None = None,
        mine_name: str | None = None,
        item_type: str | None = None,
        state: str | None = None,
        overdue_before: datetime | None = None,
        due_from: datetime | None = None,
        due_until: datetime | None = None,
        no_due: bool = False,
        snoozed_after: datetime | None = None,
        text_match: str | None = None,
        order_by: OrderBy = "updated",
        order: Order = "desc",
        limit: int = 100,
        offset: int = 0,
        projection: Projection = "row",
    ) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql: list[str] = [f"SELECT {_PROJECTIONS[projection]} FROM items"]
        params: list[Any] = []
        wheres: list[str] = ["is_placeholder = 0"]
        if source is not None:
            wheres.append("source = ?")
            params.append(source)
        if assigned_to_me is not None:
            wheres.append("assigned_to_me = ?")
            params.append(int(assigned_to_me))
        if pinned is not None:
            wheres.append(f"id {'' if pinned else 'NOT '}IN (SELECT item_id FROM pinned_items)")
        if archived_only:
            wheres.append("archived = 1")
        elif not include_archived:
            wheres.append("archived = 0")
            wheres.append(
                "(project_id IS NULL OR project_id NOT IN "
                "(SELECT id FROM projects WHERE archived = 1))"
            )
        if not include_snoozed:
            wheres.append(f"(snoozed_until IS NULL OR {instant('snoozed_until')} <= julianday(?))")
            params.append(utc_iso(datetime.now(UTC)))
        if project_id is not None:
            wheres.append("project_id = ?")
            params.append(project_id)
        if no_project:
            wheres.append("project_id IS NULL")
        if snoozed_between is not None:
            wheres.append(
                f"{instant('snoozed_until')} >= julianday(?) "
                f"AND {instant('snoozed_until')} < julianday(?)"
            )
            params.extend(utc_iso(t) for t in snoozed_between)
        if created_after is not None:
            wheres.append("created_at >= ?")
            params.append(utc_iso(created_after))
        if done_after is not None:
            wheres.append("done_at >= ?")
            params.append(utc_iso(done_after))
        if updated_before is not None:
            wheres.append("updated_at < ?")
            params.append(utc_iso(updated_before))
        if is_task is not None:
            wheres.append("is_task = ?")
            params.append(int(is_task))
        if done is not None:
            wheres.append("done = ?")
            params.append(int(done))
        if due_before is not None:
            wheres.append(f"{instant('due_at')} < julianday(?)")
            params.append(utc_iso(due_before))
        if due_after is not None:
            wheres.append(f"{instant('due_at')} >= julianday(?)")
            params.append(utc_iso(due_after))
        if has_due is not None:
            wheres.append("due_at IS NOT NULL" if has_due else "due_at IS NULL")
        if tag_ids:
            placeholders = ",".join("?" * len(tag_ids))
            wheres.append(
                f"id IN (SELECT item_id FROM item_tags WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(tag_ids))
            params.append(len(tag_ids))
        if ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                "WHERE d.blocked_id = items.id AND b.done = 0 AND b.archived = 0)"
            )
        named = ItemQuery(
            project_name=project_name,
            tags=tags,
            blocked=blocked,
            assignee=assignee,
            mine_name=mine_name,
            item_type=item_type,
            state=state,
            overdue_before=overdue_before,
            due_from=due_from,
            due_until=due_until,
            no_due=no_due,
            snoozed_after=snoozed_after,
        )
        if text_match:
            # The Tasks search: part of the title, a tag, the project name or a local assignee.
            # "!" escapes LIKE's own wildcards, so "50%" or "a_b" match literally.
            escaped = text_match.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
            like = f"%{escaped}%"
            # ASCII text keeps the indexed lower(); other scripts need the Unicode-aware ulower().
            fold = fold_function(text_match)
            # Tags, projects and assignees are matched once (IN lists), not per item row.
            wheres.append(
                f"({fold}(title) LIKE ? ESCAPE '!' "
                f"OR project_id IN (SELECT id FROM projects WHERE {fold}(name) LIKE ? ESCAPE '!') "
                "OR id IN (SELECT it.item_id FROM item_tags it WHERE it.tag_id IN "
                f"(SELECT id FROM tags WHERE {fold}(name) LIKE ? ESCAPE '!')) "
                "OR id IN (SELECT item_id FROM item_assignees "
                f"WHERE {fold}(assignee) LIKE ? ESCAPE '!'))"
            )
            params.extend([like] * 4)
        named_clauses, named_params = search_filters_sql(named)
        wheres.extend(named_clauses)
        params.extend(named_params)
        # due_at keeps the client's offset, so it sorts by instant (no due first, as 0);
        # other columns stay bare so their index serves the sort.
        column = ORDER_BY_COLUMN[order_by]
        sort_expr, cursor_expr = column, "?"
        if column == "due_at":
            sort_expr, cursor_expr = (
                f"COALESCE({instant(column)}, 0)",
                f"COALESCE({instant('?')}, 0)",
            )
        direction = ORDER_DIRECTION[order]
        if after is not None:
            # Keyset paging: continue strictly after the last row seen, in sort order.
            comparison = ">" if order == "asc" else "<"
            wheres.append(f"({sort_expr}, id) {comparison} ({cursor_expr}, ?)")
            params.extend(after)
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        if projection == "count_by_project":
            sql.append("GROUP BY project_id")
        if projection not in _COUNTS:
            # id is the tie-breaker: a stable total order, so a cursor never skips or repeats rows.
            sql.append(f"ORDER BY {sort_expr} {direction}, id {direction}")
            sql.append("LIMIT ? OFFSET ?")
            params.extend([limit, offset])
        async with conn.execute(" ".join(sql), params) as cur:
            return [dict(row) async for row in cur]

    async def find_unlinked_mentions(
        self, item_id: str, title: str, *, limit: int = 10
    ) -> list[dict[str, Any]]:
        """Other open items whose text names ``title`` but has no ``[[title]]`` link to it.

        The full-text index narrows the candidates to bodies holding the title's words as a
        phrase; the exact text check then runs on those few rows instead of on every body.
        """
        wanted = title.strip().lower()
        words = _WORD.findall(wanted)
        if len(wanted) < MIN_MENTION_LENGTH or not words:
            return []
        phrase = 'body : "' + " ".join(words) + '"'
        conn = self._require_conn()
        async with conn.execute(
            "SELECT i.id, i.title, i.is_task FROM items_search s JOIN items i ON i.rowid = s.rowid "
            "WHERE items_search MATCH ? AND i.archived = 0 AND i.id != ? "
            "AND instr(lower(i.body), ?) > 0 AND instr(lower(i.body), '[[' || ?) = 0 "
            "ORDER BY i.updated_at DESC LIMIT ?",
            (phrase, item_id, wanted, wanted, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def count_item_rows(self, **filters: Any) -> int:
        """How many rows ``find_item_rows(**filters)`` matches, counted in SQL without paging."""
        rows = await self.find_item_rows(projection="count", **filters)
        return int(rows[0]["n"])

    async def count_item_rows_by_project(self, **filters: Any) -> dict[str | None, int]:
        """``count_item_rows`` per project id (None: no project), in one grouped query."""
        rows = await self.find_item_rows(projection="count_by_project", **filters)
        return {None if r["grp"] is None else str(r["grp"]): int(r["n"]) for r in rows}

    async def list_item_titles(self, *, limit: int) -> list[str]:
        """Titles of the most recently updated visible items, without loading whole rows."""
        rows = await self.find_item_rows(projection="title", limit=limit)
        return [str(r["title"]) for r in rows]

    async def is_self_or_ancestor(self, *, candidate_id: str, item_id: str) -> bool:
        """Whether ``candidate_id`` is ``item_id`` or one of its parents, in one query."""
        conn = self._require_conn()
        # UNION (not UNION ALL) ends the walk on a cycle already in the data.
        async with conn.execute(
            "WITH RECURSIVE chain(id) AS ("
            " SELECT ? UNION"
            " SELECT i.parent_item_id FROM items i JOIN chain c ON i.id = c.id"
            " WHERE i.parent_item_id IS NOT NULL"
            ") SELECT 1 FROM chain WHERE id = ? LIMIT 1",
            (item_id, candidate_id),
        ) as cur:
            return await cur.fetchone() is not None
