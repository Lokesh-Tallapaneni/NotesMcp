from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from notesmcp.adapters._migrations import pending_migrations
from notesmcp.adapters.postgres._row import item_to_params, row_to_item, row_to_project, row_to_tag
from notesmcp.core.errors import AdapterError, ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_tag_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "postgres"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class BackendInfo(TypedDict):
    """Backend identity snapshot; never carries credentials."""

    backend: str
    identity: dict[str, str]
    is_remote: bool


class PostgresAdapter:
    """Legacy Postgres store (psycopg3 pool); only the `--doctor` schema check uses it until WP9."""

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
            for version, migration in pending_migrations(_MIGRATIONS_DIR, applied):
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

    async def sync(self) -> None:
        return None

    async def backend_info(self) -> BackendInfo:
        parts = urlsplit(self._url)
        identity: dict[str, str] = {}
        if parts.hostname:
            identity["host"] = parts.hostname
        if parts.port:
            identity["port"] = str(parts.port)
        if parts.path and parts.path != "/":
            identity["database"] = parts.path.lstrip("/")
        is_remote = parts.hostname not in (None, "", "localhost", "127.0.0.1", "::1")
        return {"backend": _BACKEND, "identity": identity, "is_remote": is_remote}

    async def list_schema_versions(self) -> list[int]:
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
            wheres.append("(items.snoozed_until IS NULL OR items.snoozed_until <= %(snooze_cut)s)")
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
        sql.append(
            f"ORDER BY items.{ORDER_BY_COLUMN[query.order_by]} {ORDER_DIRECTION[query.order]}"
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

    async def get_project(self, project_id: ProjectId) -> Project:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
            row = await cur.fetchone()
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)  # type: ignore[arg-type]

    async def create_project(self, project: Project) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            try:
                await conn.execute(
                    "INSERT INTO projects(id, name, parent_id, archived, created_at, updated_at) "
                    "VALUES(%s, %s, %s, %s, %s, %s)",
                    (
                        project.id,
                        project.name,
                        project.parent_id,
                        project.archived,
                        project.created_at,
                        project.updated_at,
                    ),
                )
            except psycopg.errors.UniqueViolation as e:
                raise ConflictError(f"project {project.id} already exists") from e
            except psycopg.errors.ForeignKeyViolation as e:
                raise NotFoundError(f"parent project {project.parent_id} not found") from e

    async def update_project(self, project: Project) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.transaction():
            if project.parent_id is not None and await self._project_cycle_locked(
                conn, project.id, project.parent_id
            ):
                raise CycleError(f"project {project.id} parent would create cycle")
            cur = await conn.execute(
                "UPDATE projects SET name=%s, parent_id=%s, archived=%s, updated_at=%s WHERE id=%s",
                (
                    project.name,
                    project.parent_id,
                    project.archived,
                    project.updated_at,
                    project.id,
                ),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"project {project.id} not found")

    async def _project_cycle_locked(
        self,
        conn: psycopg.AsyncConnection[Any],
        project_id: ProjectId,
        new_parent_id: ProjectId,
    ) -> bool:
        # Walk parent chain inside the caller's transaction, locking each ancestor
        # row with FOR UPDATE so a concurrent update_project cannot insert a cycle
        # between this check and the UPDATE that follows.
        cursor_id: str | None = new_parent_id
        seen: set[str] = set()
        while cursor_id is not None:
            if cursor_id == project_id:
                return True
            if cursor_id in seen:
                return False
            seen.add(cursor_id)
            async with conn.cursor() as c:
                await c.execute(
                    "SELECT parent_id FROM projects WHERE id = %s FOR UPDATE",
                    (cursor_id,),
                )
                row = await c.fetchone()
            cursor_id = row["parent_id"] if row else None
        return False

    async def archive_project(self, project_id: ProjectId) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE projects SET archived = TRUE, updated_at = %s WHERE id = %s",
                (datetime.now(UTC), project_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError(f"project {project_id} not found")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        pool = self._require_pool()
        sql = "SELECT * FROM projects"
        if not include_archived:
            sql += " WHERE NOT archived"
        sql += " ORDER BY LOWER(name)"
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(sql)
            rows = await cur.fetchall()
        return [row_to_project(r) for r in rows]  # type: ignore[arg-type]

    async def get_or_create_tag(self, name: str) -> Tag:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO tags(id, name) VALUES(%s, %s) "
                "ON CONFLICT(name) DO NOTHING "
                "RETURNING id, name",
                (new_tag_id(), name),
            )
            row = await cur.fetchone()
            if row is None:
                await cur.execute("SELECT id, name FROM tags WHERE name = %s", (name,))
                row = await cur.fetchone()
            if row is None:
                # The ON CONFLICT DO NOTHING branch only produces None when a
                # concurrent writer inserted the row between statements — the
                # follow-up SELECT is guaranteed to see it. Raise explicitly rather than
                # assert.
                raise AdapterError(
                    backend="postgres",
                    message=f"tag {name!r} vanished between INSERT ON CONFLICT and SELECT",
                )
            return row_to_tag(row)  # type: ignore[arg-type]

    async def list_tags(self) -> list[Tag]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("SELECT * FROM tags ORDER BY name")
            rows = await cur.fetchall()
        return [row_to_tag(r) for r in rows]  # type: ignore[arg-type]

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if await self._dep_cycle(blocker=blocker, blocked=blocked):
            raise CycleError(f"dependency {blocker}->{blocked} would create cycle")
        pool = self._require_pool()
        async with pool.connection() as conn:
            try:
                await conn.execute(
                    "INSERT INTO dependencies(blocker_id, blocked_id) VALUES(%s, %s)",
                    (blocker, blocked),
                )
            except psycopg.errors.ForeignKeyViolation as e:
                raise NotFoundError(f"item not found: {e}") from e
            except psycopg.errors.CheckViolation as e:
                # belt-and-braces; we already rejected self-loops in Python above
                raise CycleError("item cannot block itself") from e

    async def _dep_cycle(self, *, blocker: ItemId, blocked: ItemId) -> bool:
        pool = self._require_pool()
        stack: list[str] = [blocked]
        seen: set[str] = set()
        async with pool.connection() as conn:
            while stack:
                current = stack.pop()
                if current == blocker:
                    return True
                if current in seen:
                    continue
                seen.add(current)
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT blocked_id FROM dependencies WHERE blocker_id = %s",
                        (current,),
                    )
                    rows = await cur.fetchall()
                    for r in rows:
                        stack.append(r["blocked_id"])  # type: ignore[call-overload]
        return False

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            await conn.execute(
                "DELETE FROM dependencies WHERE blocker_id = %s AND blocked_id = %s",
                (blocker, blocked),
            )

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT blocker_id FROM dependencies WHERE blocked_id = %s",
                (item_id,),
            )
            rows = await cur.fetchall()
        return sorted(ItemId(r["blocker_id"]) for r in rows)  # type: ignore[call-overload]

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT blocked_id FROM dependencies WHERE blocker_id = %s",
                (item_id,),
            )
            rows = await cur.fetchall()
        return sorted(ItemId(r["blocked_id"]) for r in rows)  # type: ignore[call-overload]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT items.*,
                       COALESCE(array_agg(item_tags.tag_id)
                                FILTER (WHERE item_tags.tag_id IS NOT NULL),
                                ARRAY[]::text[]) AS tag_ids,
                       ts_rank(search_tsv, plainto_tsquery('english', %(q)s)) AS rank
                FROM items
                LEFT JOIN item_tags ON item_tags.item_id = items.id
                WHERE search_tsv @@ plainto_tsquery('english', %(q)s)
                  AND NOT items.archived
                GROUP BY items.id
                ORDER BY rank DESC
                LIMIT %(limit)s
                """,
                {"q": text, "limit": limit},
            )
            rows = await cur.fetchall()
        return [
            row_to_item(r, frozenset(TagId(t) for t in r["tag_ids"]))  # type: ignore[arg-type,call-overload]
            for r in rows
        ]
