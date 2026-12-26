"""Record reads across types: every project's types at once, and one text search over many types."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from notesmcp.cache._record_sql import record_order, where_sql
from notesmcp.cache._records import _record_row, _type_row
from notesmcp.cache._types import chunks, fence_sql, in_fence

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class RecordSearchMixin(CacheHost):
    async def list_record_types_of(self, project_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The active record types of several projects in one read, each project's in the
        order ``list_record_types`` gives them; projects outside the fence give none."""
        wanted = [p for p in dict.fromkeys(project_ids) if in_fence(self._fence, p)]
        rows: list[dict[str, Any]] = []
        for chunk in chunks(wanted):
            marks = ",".join("?" * len(chunk))
            sql = (
                f"SELECT * FROM record_types WHERE project_id IN ({marks}) AND archived = 0 "
                "ORDER BY created_at, id"
            )
            async with self._db.query(sql, chunk) as cur:
                rows.extend([_type_row(row) async for row in cur])
        return rows

    async def count_records_of(self, project_ids: Sequence[str]) -> dict[str, int]:
        """Active records per type id across several projects, in one read."""
        return await self._per_type(
            "SELECT type_id, COUNT(*) AS n FROM records WHERE archived = 0 "
            "AND project_id IN ({marks}) GROUP BY type_id",
            project_ids,
        )

    async def count_violations_of(self, project_ids: Sequence[str]) -> dict[str, int]:
        """Violating records per type id across several projects, in one read."""
        return await self._per_type(
            "SELECT v.type_id AS type_id, COUNT(*) AS n FROM record_violations v "
            "JOIN records r ON r.id = v.record_id WHERE r.project_id IN ({marks}) "
            "GROUP BY v.type_id",
            project_ids,
        )

    async def _per_type(self, sql: str, project_ids: Sequence[str]) -> dict[str, int]:
        wanted = [p for p in dict.fromkeys(project_ids) if in_fence(self._fence, p)]
        counts: dict[str, int] = {}
        for chunk in chunks(wanted):
            async with self._db.query(sql.format(marks=",".join("?" * len(chunk))), chunk) as cur:
                counts.update({str(row["type_id"]): int(row["n"]) async for row in cur})
        return counts

    async def get_record_types_by_ids(self, type_ids: Sequence[str]) -> list[dict[str, Any]]:
        """Record types for ``type_ids`` (any order), archived ones too; unknown ids and types
        outside the fence are skipped."""
        rows: list[dict[str, Any]] = []
        for chunk in chunks(list(dict.fromkeys(type_ids))):
            marks = ",".join("?" * len(chunk))
            sql = f"SELECT * FROM record_types WHERE id IN ({marks})"
            async with self._db.query(sql, chunk) as cur:
                rows.extend(
                    [_type_row(r) async for r in cur if in_fence(self._fence, r["project_id"])]
                )
        return rows

    async def list_active_record_types(self) -> list[dict[str, Any]]:
        """Every active record type of every readable project, by name."""
        clauses, params = fence_sql(self._fence, "project_id")
        where = " AND ".join(["archived = 0", *clauses])
        sql = f"SELECT * FROM record_types WHERE {where} ORDER BY lower(name), id"
        async with self._db.query(sql, params) as cur:
            return [_type_row(r) async for r in cur]

    async def search_records_of_types(
        self, searches: Sequence[tuple[str, Sequence[str]]], words: str, *, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        """Active records matching ``words`` in their type's text fields, across several types.

        ``searches`` is ``(type_id, text field names)`` per type, in the order the rows come:
        a type's records follow the type before them, each type's in creation order. Answers the
        page and the total; one count and one page query, however many types there are.
        """
        if not searches:
            return [], 0
        parts: list[str] = []
        params: list[Any] = []
        for type_id, names in searches:
            where, type_params = where_sql(type_id, [], False, (words, names))
            parts.append(f"({where})")
            params.extend(type_params)
        where = f"({' OR '.join(parts)})"
        fence, fence_params = fence_sql(self._fence, "project_id")
        if fence:
            where, params = f"{where} AND {fence[0]}", [*params, *fence_params]
        async with self._db.query(
            f"SELECT COUNT(*) AS n FROM records WHERE {where}", params
        ) as cur:
            counted = await cur.fetchone()
        assert counted is not None  # an aggregate always answers one row
        # The types in the order given, then creation order within each.
        position = "CASE type_id " + " ".join("WHEN ? THEN ?" for _ in searches) + " END"
        positions = [p for n, (type_id, _) in enumerate(searches) for p in (type_id, n)]
        order = record_order(None, None)
        sql = (
            f"SELECT *, {order.select} FROM records WHERE {where} "
            f"ORDER BY {position}, {order.order} LIMIT ? OFFSET ?"
        )
        bound = [*order.select_params, *params, *positions, *order.order_params, limit, offset]
        async with self._db.query(sql, bound) as cur:
            rows = [_record_row(row) async for row in cur]
        return rows, int(counted["n"])


__all__ = ["RecordSearchMixin"]
