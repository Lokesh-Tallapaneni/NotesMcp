"""Item rows: the one insert-or-update, and the one filtered, ordered, paged read."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from notesmcp.cache._item_columns import ROW_EXTRAS, SUMMARY_COLUMNS
from notesmcp.cache._item_numbers import number_item
from notesmcp.cache._item_where import item_where
from notesmcp.cache._project_people import index_mentions
from notesmcp.cache._protocols import writes
from notesmcp.cache._purge import mark_archiving
from notesmcp.cache._types import (
    instant,
    utc_iso,
    visible_items_sql,
)
from notesmcp.cache._wikilinks import index_wikilinks, keep_old_title, relink_title
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Order, OrderBy

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.storage.contract import Database
else:
    CacheHost = object

Projection = Literal["row", "summary", "title", "count", "count_by_project"]
_PROJECTIONS: dict[Projection, str] = {
    "row": "*, " + ROW_EXTRAS,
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
   OR items.external_url IS DISTINCT FROM excluded.external_url
   OR items.title IS DISTINCT FROM excluded.title
   OR items.body IS DISTINCT FROM excluded.body
   OR items.is_task IS DISTINCT FROM excluded.is_task
   OR items.done IS DISTINCT FROM excluded.done
   OR items.done_at IS DISTINCT FROM excluded.done_at
   OR items.due_at IS DISTINCT FROM excluded.due_at
   OR items.snoozed_until IS DISTINCT FROM excluded.snoozed_until
   OR items.project_id IS DISTINCT FROM excluded.project_id
   OR items.assigned_to_me IS DISTINCT FROM excluded.assigned_to_me
   OR items.archived IS DISTINCT FROM excluded.archived
   OR items.updated_at IS DISTINCT FROM excluded.updated_at
   OR items.raw_payload IS DISTINCT FROM excluded.raw_payload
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


async def _follow_title(
    db: Database,
    item_id: str,
    title: str,
    archived: bool,
    before: dict[str, Any] | None,
    now: datetime,
) -> None:
    """Keep ``[[Title]]`` links right when an item appears, is renamed, archived or restored."""
    old = title
    if before is not None:
        placeholder = bool(before["is_placeholder"])
        old = title if placeholder else str(before["title"])
        if old == title and not placeholder and bool(before["archived"]) == archived:
            return
    if old != title:
        await keep_old_title(db, item_id, old, title)
    for changed in dict.fromkeys((title, old)):
        await relink_title(db, changed, now)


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
    async def stamp_item_updated(self, item_id: str, at: datetime) -> None:
        """Move an item's version (``updated_at``) after a change kept beside its row."""
        db = self._db
        await db.execute("UPDATE items SET updated_at = ? WHERE id = ?", (utc_iso(at), item_id))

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

        db = self._db
        found = await db.fetch_one(_ITEM_BY_KEY, key)
        before = dict(found) if found is not None else None
        written = await db.execute(_UPSERT_ITEM, values) > 0
        row = await db.fetch_one("SELECT id FROM items WHERE source = ? AND external_id = ?", key)
        if row is None:
            raise RuntimeError(f"upsert stored no row for {key[0]}:{key[1]}")
        item_id = str(row[0])
        if before is None:
            await number_item(db, item_id)
        if written and (before is None or before.get("body") != body):
            await index_mentions(db, item_id, body)
            await index_wikilinks(db, item_id, body)
        if written:
            await mark_archiving(db, item_id, archived, utc_iso(updated_at or now))
            await _follow_title(db, item_id, title, archived, before, now)
        after = None
        if written and before is not None:
            sql = f"SELECT *, {ROW_EXTRAS} FROM items WHERE id = ?"
            found = await db.fetch_one(sql, (item_id,))
            after = dict(found) if found is not None else None
        return ItemUpsert(item_id=item_id, written=written, before=before, after=after)

    async def find_item_rows(
        self,
        *,
        after: tuple[str, str] | None = None,
        order_by: OrderBy = "updated",
        order: Order = "desc",
        limit: int = 100,
        offset: int = 0,
        projection: Projection = "row",
        **filters: Any,
    ) -> list[dict[str, Any]]:
        """Item rows the filters (``item_where``'s arguments) pick, a page in sort order."""
        db = self._db
        sql: list[str] = [f"SELECT {_PROJECTIONS[projection]} FROM items"]
        wheres, params = item_where(self._fence, **filters)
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
        async with db.query(" ".join(sql), params) as cur:
            return [dict(row) async for row in cur]

    async def count_item_rows_each(
        self, groups: Mapping[str, Mapping[str, Any]], *, within: Mapping[str, Any]
    ) -> dict[str, int]:
        """How many rows each named filter set picks, in one pass over the rows ``within`` picks.

        Every group must pick a subset of ``within``'s rows (``within`` is the WHERE, each group
        a CASE), so the rows are read once instead of once per count.
        """
        cases: list[str] = []
        params: list[Any] = []
        for n, filters in enumerate(groups.values()):
            wheres, case_params = item_where(self._fence, **filters)
            picked = " AND ".join(wheres)
            cases.append(f"COALESCE(SUM(CASE WHEN {picked} THEN 1 ELSE 0 END), 0) AS c{n}")
            params.extend(case_params)
        outer, outer_params = item_where(self._fence, **within)
        sql = f"SELECT {', '.join(cases)} FROM items WHERE {' AND '.join(outer)}"
        async with self._db.query(sql, [*params, *outer_params]) as cur:
            row = await cur.fetchone()
        assert row is not None  # an aggregate always answers one row
        return {name: int(row[f"c{n}"]) for n, name in enumerate(groups)}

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
        match = self._db.search.phrase(words)
        # Offered only from what the lists show (the shared visibility rule).
        hidden, hidden_params = visible_items_sql("items.", fence=self._fence)
        async with self._db.query(
            "SELECT items.id, items.title, items.is_task, items.done "
            f"FROM items {match.joins} "
            f"WHERE {match.where} AND {' AND '.join(hidden)} AND items.id != ? "
            "AND instr(lower(items.body), ?) > 0 AND instr(lower(items.body), '[[' || ?) = 0 "
            "ORDER BY items.updated_at DESC LIMIT ?",
            (*match.params, *hidden_params, item_id, wanted, wanted, limit),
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
