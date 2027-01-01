"""References between records and links from records to items (local to this server)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fence_sql, fenced_items_sql

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


def _now() -> str:
    return datetime.now(UTC).isoformat()


class RecordLinksMixin(CacheHost):
    """SQL for ``record_refs`` (a record's reference fields) and ``record_item_links``."""

    @writes
    async def replace_record_refs(self, record_id: str, refs: Sequence[tuple[str, str]]) -> None:
        db = self._db
        await db.execute("DELETE FROM record_refs WHERE record_id = ?", (record_id,))
        await db.executemany(
            "INSERT INTO record_refs (record_id, field, target_id) VALUES (?, ?, ?) "
            "ON CONFLICT DO NOTHING",
            [(record_id, field, target) for field, target in refs],
        )

    @writes
    async def replace_type_refs(self, type_id: str, refs: Sequence[tuple[str, str, str]]) -> None:
        """Every reference of a type's records at once, as (record, field, target)."""
        db = self._db
        await db.execute(
            "DELETE FROM record_refs WHERE record_id IN (SELECT id FROM records WHERE type_id = ?)",
            (type_id,),
        )
        await db.executemany(
            "INSERT INTO record_refs (record_id, field, target_id) VALUES (?, ?, ?) "
            "ON CONFLICT DO NOTHING",
            list(refs),
        )

    async def list_referrers(
        self,
        record_id: str,
        *,
        limit: int,
        include_archived: bool = True,
        type_id: str | None = None,
        field: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Records pointing at this record, as ``{record_id, field, type_id}``, and the total."""
        db = self._db
        where, params = "r.target_id = ?", [record_id]
        if not include_archived:
            where += " AND x.archived = 0"
        if type_id is not None:
            where += " AND x.type_id = ?"
            params.append(type_id)
        if field is not None:
            where += " AND r.field = ?"
            params.append(field)
        fence, fence_params = fence_sql(self._fence, "x.project_id")
        if fence:
            where += f" AND {fence[0]}"
            params.extend(fence_params)
        join = "FROM record_refs r JOIN records x ON x.id = r.record_id"
        async with db.query(f"SELECT COUNT(*) AS n {join} WHERE {where}", params) as cur:
            total = int((await cur.fetchone())["n"])  # type: ignore[index]
        sql = (
            "SELECT r.record_id AS record_id, r.field AS field, x.type_id AS type_id "
            f"{join} WHERE {where} ORDER BY x.created_at, x.id LIMIT ?"
        )
        async with db.query(sql, [*params, limit]) as cur:
            return [dict(row) async for row in cur], total

    async def count_referrers_by_field(self, record_id: str) -> list[dict[str, Any]]:
        sql = (
            "SELECT x.type_id AS type_id, r.field AS field, COUNT(*) AS count "
            "FROM record_refs r JOIN records x ON x.id = r.record_id "
            "WHERE r.target_id = ? AND x.archived = 0{fence} GROUP BY x.type_id, r.field "
            "ORDER BY x.type_id, r.field"
        )
        fence, fence_params = fence_sql(self._fence, "x.project_id")
        sql = sql.format(fence="".join(f" AND {c}" for c in fence))
        async with self._db.query(sql, (record_id, *fence_params)) as cur:
            return [dict(row) async for row in cur]

    @writes
    async def link_record_item(self, record_id: str, item_id: str, link_type: str) -> None:
        await self._db.execute(
            "INSERT INTO record_item_links (record_id, item_id, link_type, created_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (record_id, item_id, link_type, _now()),
        )

    @writes
    async def unlink_record_item(self, record_id: str, item_id: str, link_type: str) -> bool:
        sql = "DELETE FROM record_item_links WHERE record_id = ? AND item_id = ? AND link_type = ?"
        return await self._db.execute(sql, (record_id, item_id, link_type)) == 1

    async def list_record_item_links(self, record_id: str) -> list[dict[str, Any]]:
        sql = (
            "SELECT item_id, link_type, created_at FROM record_item_links "
            "WHERE record_id = ?{fence} ORDER BY created_at, item_id"
        )
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with self._db.query(sql.format(fence=fence), (record_id, *fence_params)) as cur:
            return [dict(row) async for row in cur]

    async def list_records_linked_to(self, item_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The live records linked to any of these items, as ``{item_id, record_id}``."""
        fence, fence_params = fence_sql(self._fence, "x.project_id")
        items, item_params = fenced_items_sql(self._fence, "l.item_id")
        found: list[dict[str, Any]] = []
        for chunk in chunks(list(item_ids)):
            sql = (
                "SELECT l.item_id, l.record_id FROM record_item_links l "
                "JOIN records x ON x.id = l.record_id "
                f"WHERE x.archived = 0 AND l.item_id IN ({','.join('?' * len(chunk))})"
                f"{''.join(f' AND {c}' for c in fence)}{items} ORDER BY l.created_at, l.record_id"
            )
            async with self._db.query(sql, (*chunk, *fence_params, *item_params)) as cur:
                found.extend([dict(row) async for row in cur])
        return found

    async def list_all_record_item_links(self) -> list[dict[str, Any]]:
        """Every record-to-item link, oldest first (for the export)."""
        sql = (
            "SELECT record_id, item_id, link_type, created_at FROM record_item_links "
            "ORDER BY created_at, record_id, item_id, link_type"
        )
        async with self._db.query(sql) as cur:
            return [dict(row) async for row in cur]
