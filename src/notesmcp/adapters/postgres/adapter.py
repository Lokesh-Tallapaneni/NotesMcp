from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from notesmcp.adapters.postgres._row import item_to_params, row_to_item
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError
from notesmcp.core.ids import ItemId, TagId
from notesmcp.core.models import Item, ItemQuery

logger = logging.getLogger(__name__)

_BACKEND = "postgres"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class PostgresAdapter:
    """Async Postgres-backed StorageAdapter via psycopg3 + AsyncConnectionPool."""

    def __init__(self, *, url: str, pool_min: int = 1, pool_max: int = 10) -> None:
        self._url = url
        self._pool_min = pool_min
        self._pool_max = pool_max
        self._pool: AsyncConnectionPool | None = None

    async def open(self) -> None:
        self._pool = AsyncConnectionPool(
            conninfo=self._url,
            min_size=self._pool_min,
            max_size=self._pool_max,
            kwargs={"autocommit": True, "row_factory": dict_row},
            open=False,
        )
        await self._pool.open()
        host = urlsplit(self._url).hostname or "?"
        logger.info(
            "opened postgres pool",
            extra={
                "backend": _BACKEND,
                "url_host": host,
                "pool_min": self._pool_min,
                "pool_max": self._pool_max,
            },
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _require_pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise AdapterError(backend=_BACKEND, message="adapter not opened")
        return self._pool

    async def migrate(self) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS _schema_version "
                "(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL)"
            )
            async with conn.cursor() as cur:
                await cur.execute("SELECT version FROM _schema_version")
                rows = await cur.fetchall()
                applied = {row["version"] for row in rows}  # type: ignore[call-overload]
            for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
                version = int(migration.stem.split("_", 1)[0])
                if version in applied:
                    continue
                sql = migration.read_text(encoding="utf-8")
                try:
                    async with conn.transaction():
                        await conn.execute(sql)
                        await conn.execute(
                            "INSERT INTO _schema_version(version, applied_at) VALUES (%s, %s)",
                            (version, datetime.now(UTC)),
                        )
                except psycopg.Error as e:
                    raise AdapterError(
                        backend=_BACKEND,
                        message=f"migration {version} failed: {e}",
                    ) from e

    async def schema_versions(self) -> list[int]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("SELECT version FROM _schema_version ORDER BY version")
            rows = await cur.fetchall()
            return [row["version"] for row in rows]  # type: ignore[call-overload]

    async def get_item(self, item_id: ItemId) -> Item:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                    SELECT items.*,
                           COALESCE(array_agg(item_tags.tag_id)
                                    FILTER (WHERE item_tags.tag_id IS NOT NULL),
                                    ARRAY[]::text[]) AS tag_ids
                    FROM items
                    LEFT JOIN item_tags ON item_tags.item_id = items.id
                    WHERE items.id = %(id)s
                    GROUP BY items.id
                    """,
                {"id": item_id},
            )
            row = await cur.fetchone()
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = frozenset(TagId(t) for t in row["tag_ids"])  # type: ignore[call-overload]
        return row_to_item(row, tag_ids)  # type: ignore[arg-type]

    async def create_item(self, item: Item) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.transaction():
            try:
                await conn.execute(
                    """
                        INSERT INTO items
                        (id, title, body, is_task, done, done_at, due_at, snoozed_until,
                         project_id, created_at, updated_at, archived)
                        VALUES
                        (%(id)s, %(title)s, %(body)s, %(is_task)s, %(done)s, %(done_at)s,
                         %(due_at)s, %(snoozed_until)s, %(project_id)s,
                         %(created_at)s, %(updated_at)s, %(archived)s)
                        """,
                    item_to_params(item),
                )
            except psycopg.errors.UniqueViolation as e:
                raise ConflictError(f"item {item.id} already exists") from e
            except psycopg.errors.ForeignKeyViolation as e:
                raise NotFoundError(f"project {item.project_id} not found") from e
            await self._sync_item_tags(conn, item.id, item.tag_ids)

    async def update_item(self, item: Item) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                """
                    UPDATE items SET title=%(title)s, body=%(body)s, is_task=%(is_task)s,
                        done=%(done)s, done_at=%(done_at)s, due_at=%(due_at)s,
                        snoozed_until=%(snoozed_until)s, project_id=%(project_id)s,
                        created_at=%(created_at)s, updated_at=%(updated_at)s,
                        archived=%(archived)s
                    WHERE id=%(id)s
                    """,
                item_to_params(item),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"item {item.id} not found")
            await self._sync_item_tags(conn, item.id, item.tag_ids)

    async def _sync_item_tags(
        self,
        conn: psycopg.AsyncConnection[Any],
        item_id: ItemId,
        tag_ids: frozenset[TagId],
    ) -> None:
        await conn.execute("DELETE FROM item_tags WHERE item_id = %s", (item_id,))
        if tag_ids:
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO item_tags(item_id, tag_id) VALUES (%s, %s)",
                    [(item_id, tid) for tid in tag_ids],
                )

    async def archive_item(self, item_id: ItemId) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE items SET archived = TRUE, updated_at = %s WHERE id = %s",
                (datetime.now(UTC), item_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"item {item_id} not found")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        pool = self._require_pool()
        sql: list[str] = [
            "SELECT items.*, COALESCE(array_agg(item_tags.tag_id) "
            "FILTER (WHERE item_tags.tag_id IS NOT NULL), ARRAY[]::text[]) AS tag_ids "
            "FROM items",
            "LEFT JOIN item_tags ON item_tags.item_id = items.id",
        ]
        params: dict[str, Any] = {}
        wheres: list[str] = []

        if not query.include_archived:
            wheres.append("NOT items.archived")
            wheres.append(
                "(items.project_id IS NULL OR items.project_id NOT IN "
                "(SELECT id FROM projects WHERE archived))"
            )
        if not query.include_snoozed:
            wheres.append(
                "(items.snoozed_until IS NULL OR items.snoozed_until <= %(snooze_cut)s)"
            )
            params["snooze_cut"] = datetime.now(UTC)
        if query.project_id is not None:
            wheres.append("items.project_id = %(project_id)s")
            params["project_id"] = query.project_id
        if query.is_task is not None:
            wheres.append("items.is_task = %(is_task)s")
            params["is_task"] = query.is_task
        if query.done is not None:
            wheres.append("items.done = %(done)s")
            params["done"] = query.done
        if query.due_before is not None:
            wheres.append("items.due_at < %(due_before)s")
            params["due_before"] = query.due_before
        if query.due_after is not None:
            wheres.append("items.due_at >= %(due_after)s")
            params["due_after"] = query.due_after
        if query.tag_ids:
            wheres.append(
                "items.id IN (SELECT item_id FROM item_tags WHERE tag_id = ANY(%(tag_ids)s) "
                "GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = %(tag_count)s)"
            )
            params["tag_ids"] = list(query.tag_ids)
            params["tag_count"] = len(query.tag_ids)
        if query.ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                "WHERE d.blocked_id = items.id AND (NOT b.done OR b.archived))"
            )
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        sql.append("GROUP BY items.id")
        order_col = {
            "created": "created_at",
            "updated": "updated_at",
            "due": "due_at",
            "title": "title",
        }[query.order_by]
        sql.append(
            f"ORDER BY items.{order_col} {'DESC' if query.order == 'desc' else 'ASC'}"
        )
        sql.append("LIMIT %(limit)s OFFSET %(offset)s")
        params["limit"] = query.limit
        params["offset"] = query.offset

        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(" ".join(sql), params)
            rows = await cur.fetchall()
        return [
            row_to_item(r, frozenset(TagId(t) for t in r["tag_ids"]))  # type: ignore[arg-type,call-overload]
            for r in rows
        ]
