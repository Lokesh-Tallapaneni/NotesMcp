"""Item rows: the one insert-or-update, and the one filtered, ordered, paged read."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import (
    SYNCED_ASSIGNEE_SQL,
    contains_pattern,
    fold_function,
    instant,
    search_filters_sql,
    utc_iso,
    visible_items_sql,
)
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery, Order, OrderBy

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

Projection = Literal["row", "summary", "title", "count", "count_by_project"]
# "summary" is every column but body and raw_payload: list read models never show them, and
# loading thousands of bodies is most of a list's cost.
# A local item's free-text assignee lives beside it (item_assignees); one primary-key lookup a row.
LOCAL_ASSIGNEE = (
    "(SELECT assignee FROM item_assignees a WHERE a.item_id = items.id) AS local_assignee"
)
ASSIGNEES = LOCAL_ASSIGNEE + ", " + SYNCED_ASSIGNEE_SQL.format(p="items.") + " AS synced_assignee"
SUMMARY_COLUMNS = (
    "id, source, external_id, external_url, title, is_task, done, done_at, due_at, "
    "snoozed_until, project_id, assigned_to_me, archived, created_at, updated_at, "
    "parent_item_id, is_placeholder, " + ASSIGNEES
)
_PROJECTIONS: dict[Projection, str] = {
    "row": "*, " + ASSIGNEES,
    "summary": SUMMARY_COLUMNS,
    "title": "title",
    "count": "COUNT(*) AS n",
    "count_by_project": "project_id AS grp, COUNT(*) AS n",
}
_COUNTS: frozenset[Projection] = frozenset({"count", "count_by_project"})


MIN_MENTION_LENGTH = 4
# Word runs as the search index's tokenizer sees them (no quotes, so safe inside an FTS phrase).
_WORD = re.compile(r"[^\W_]+", flags=re.UNICODE)


_UPSERT_ITEM = """
INSERT INTO items (
  id, source, external_id, external_url, title, body,
  is_task, done, done_at, due_at, snoozed_until,
  project_id, assigned_to_me, archived,
  created_at, updated_at, raw_payload
) VALUES (
  ?, ?, ?, ?, ?, ?,
  ?, ?, ?, ?, ?,
  ?, ?, ?,
  ?, ?, ?
)
ON CONFLICT(source, external_id) DO UPDATE SET
  external_url   = excluded.external_url,
  title          = excluded.title,
  body           = excluded.body,
  is_task        = excluded.is_task,
  done           = excluded.done,
  done_at        = excluded.done_at,
  due_at         = excluded.due_at,
  snoozed_until  = excluded.snoozed_until,
  project_id     = excluded.project_id,
  assigned_to_me = excluded.assigned_to_me,
  archived       = excluded.archived,
  updated_at     = excluded.updated_at,
  raw_payload    = excluded.raw_payload,
  is_placeholder = 0
-- An unchanged re-sync writes nothing: a write re-indexes search and moves the graph.
WHERE items.is_placeholder <> 0
   OR items.external_url IS NOT excluded.external_url
   OR items.title IS NOT excluded.title
   OR items.body IS NOT excluded.body
   OR items.is_task IS NOT excluded.is_task
   OR items.done IS NOT excluded.done
   OR items.done_at IS NOT excluded.done_at
   OR items.due_at IS NOT excluded.due_at
   OR items.snoozed_until IS NOT excluded.snoozed_until
   OR items.project_id IS NOT excluded.project_id
   OR items.assigned_to_me IS NOT excluded.assigned_to_me
   OR items.archived IS NOT excluded.archived
   OR items.updated_at IS NOT excluded.updated_at
   OR items.raw_payload IS NOT excluded.raw_payload
"""
_ITEM_BY_KEY = "SELECT * FROM items WHERE source = ? AND external_id = ? LIMIT 1"


@dataclass(slots=True, frozen=True)
class ItemUpsert:
    """One item upsert: the id it is stored as, whether it was rewritten, its row before and after.

    ``before`` is None for an item new to the cache; ``after`` is None unless an existing row
    was rewritten.
    """

    item_id: str
    written: bool
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class ItemRowsMixin(CacheHost):
    """``find_item_rows``: every item list in the app goes through this one query."""

    @writes
    async def upsert_item(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        title: str,
        body: str = "",
        external_url: str | None = None,
        is_task: bool = False,
        done: bool = False,
        done_at: datetime | None = None,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
        project_id: str | None = None,
        assigned_to_me: bool = False,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        raw_payload: str | None = None,
    ) -> str:
        """Insert or update the row for ``(source, external_id)``; returns the id it is stored as.

        A row already stored for that pair keeps its id, so the returned id can differ from ``id``.
        """
        stored = await self.upsert_item_tracking(
            id=id,
            source=source,
            external_id=external_id,
            title=title,
            body=body,
            external_url=external_url,
            is_task=is_task,
            done=done,
            done_at=done_at,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=project_id,
            assigned_to_me=assigned_to_me,
            archived=archived,
            created_at=created_at,
            updated_at=updated_at,
            raw_payload=raw_payload,
        )
        return stored.item_id

    @writes
    async def touch_item(self, item_id: str, at: datetime) -> None:
        """Move an item's version (``updated_at``) after a change kept beside its row."""
        conn = self._require_conn()
        await conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (utc_iso(at), item_id))

    @writes
    async def upsert_item_tracking(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        title: str,
        body: str = "",
        external_url: str | None = None,
        is_task: bool = False,
        done: bool = False,
        done_at: datetime | None = None,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
        project_id: str | None = None,
        assigned_to_me: bool = False,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        raw_payload: str | None = None,
    ) -> ItemUpsert:
        """``upsert_item``, also giving the row before and, when it was rewritten, after.

        One thread hand-off for the whole step: a sync calls this once per upstream item.
        """
        if not source:
            raise ValidationError(field="source", reason="must not be empty")
        now = datetime.now(UTC)
        # Local-source rows use id as external_id so (source, external_id) is
        # never NULL and ON CONFLICT fires correctly on re-upsert.
        key = (source, external_id if external_id is not None else id)
        values = (
            id,
            *key,
            external_url,
            title,
            body,
            int(is_task),
            int(done),
            utc_iso(done_at) if done_at else None,
            due_at.isoformat() if due_at else None,
            snoozed_until.isoformat() if snoozed_until else None,
            project_id,
            int(assigned_to_me),
            int(archived),
            utc_iso(created_at or now),
            utc_iso(updated_at or now),
            raw_payload,
        )

        def run(conn: sqlite3.Connection) -> ItemUpsert:
            before = None
            if external_id is not None:
                found = conn.execute(_ITEM_BY_KEY, key).fetchone()
                before = dict(found) if found is not None else None
            written = conn.execute(_UPSERT_ITEM, values).rowcount > 0
            stored = conn.execute("SELECT id FROM items WHERE source = ? AND external_id = ?", key)
            row = stored.fetchone()
            if row is None:
                raise RuntimeError(f"upsert stored no row for {key[0]}:{key[1]}")
            item_id = str(row[0])
            after = None
            if written and before is not None:
                changed = conn.execute(f"SELECT *, {ASSIGNEES} FROM items WHERE id = ?", (item_id,))
                found = changed.fetchone()
                after = dict(found) if found is not None else None
            return ItemUpsert(item_id=item_id, written=written, before=before, after=after)

        return await self.batch(run)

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
        not_overdue_before: datetime | None = None,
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
        if pinned is not None:
            wheres.append(f"id {'' if pinned else 'NOT '}IN (SELECT item_id FROM pinned_items)")
        hidden, hidden_params = visible_items_sql(
            include_archived=include_archived,
            include_snoozed=include_snoozed,
            archived_only=archived_only,
        )
        wheres.extend(hidden)
        params.extend(hidden_params)
        if project_id is not None:
            wheres.append("project_id = ?")
            params.append(project_id)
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
        # Every filter search_filters_sql knows is written there once, not again here.
        named = ItemQuery(
            is_task=is_task,
            done=done,
            no_project=no_project,
            assigned_to_me=assigned_to_me,
            ready_only=ready_only,
            updated_before=updated_before,
            project_name=project_name,
            tags=tags,
            blocked=blocked,
            assignee=assignee,
            mine_name=mine_name,
            item_type=item_type,
            state=state,
            overdue_before=overdue_before,
            not_overdue_before=not_overdue_before,
            due_from=due_from,
            due_until=due_until,
            no_due=no_due,
            snoozed_after=snoozed_after,
        )
        if text_match:
            # The Tasks search: part of the title, a tag, the project name or a local assignee.
            like = contains_pattern(text_match)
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
