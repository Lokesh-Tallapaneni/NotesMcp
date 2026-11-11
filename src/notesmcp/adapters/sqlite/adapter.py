from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.adapters.row_utils import parse_tag_csv as _parse_tag_csv
from notesmcp.adapters.sqlite._row import item_to_params, row_to_item, row_to_project, row_to_tag
from notesmcp.core.errors import AdapterError, ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_tag_id
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

_BACKEND = "sqlite"


class SQLiteAdapter(SqliteCacheBase):
    """Async SQLite-backed StorageAdapter via aiosqlite."""

    _BACKEND: ClassVar[str] = _BACKEND
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _NOT_OPEN_MESSAGE: ClassVar[str] = "adapter not opened"

    @property
    def path(self) -> Path:
        return self._path

    async def sync(self) -> None:
        return None

    async def backend_info(self) -> BackendInfo:
        return {"backend": _BACKEND, "identity": {"path": self._path.name}, "is_remote": False}

    # items --------------------------------------------------------------
    async def get_item(self, item_id: ItemId) -> Item:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT items.*, "
            "       COALESCE(GROUP_CONCAT(item_tags.tag_id), '') AS tag_ids_csv "
            "FROM items LEFT JOIN item_tags ON item_tags.item_id = items.id "
            "WHERE items.id = ? GROUP BY items.id",
            (item_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        return row_to_item(row, _parse_tag_csv(row["tag_ids_csv"]))

    async def create_item(self, item: Item) -> None:
        try:
            async with self.transaction() as conn:
                await conn.execute(
                    "INSERT INTO items (id, title, body, is_task, done, done_at, due_at, "
                    "snoozed_until, project_id, created_at, updated_at, archived) "
                    "VALUES (:id, :title, :body, :is_task, :done, :done_at, :due_at, "
                    ":snoozed_until, :project_id, :created_at, :updated_at, :archived)",
                    item_to_params(item),
                )
                await self._sync_item_tags(item.id, item.tag_ids)
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {item.id} cannot be saved: {e}") from e

    async def update_item(self, item: Item) -> None:
        try:
            async with self.transaction() as conn:
                cur = await conn.execute(
                    "UPDATE items SET title=:title, body=:body, is_task=:is_task, done=:done, "
                    "done_at=:done_at, due_at=:due_at, snoozed_until=:snoozed_until, "
                    "project_id=:project_id, created_at=:created_at, updated_at=:updated_at, "
                    "archived=:archived WHERE id=:id",
                    item_to_params(item),
                )
                if cur.rowcount == 0:
                    raise NotFoundError(f"item {item.id} not found")
                await self._sync_item_tags(item.id, item.tag_ids)
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {item.id} cannot be saved: {e}") from e

    async def _sync_item_tags(self, item_id: ItemId, tag_ids: frozenset[TagId]) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def archive_item(self, item_id: ItemId) -> None:
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE items SET archived = 1, updated_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"item {item_id} not found")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        conn = self._require_conn()
        sql: list[str] = [
            "SELECT items.*,"
            " COALESCE(GROUP_CONCAT(item_tags.tag_id), '') AS tag_ids_csv"
            " FROM items",
            "LEFT JOIN item_tags ON item_tags.item_id = items.id",
        ]
        params: list[Any] = []
        wheres: list[str] = []

        if not query.include_archived:
            wheres.append("items.archived = 0")
            wheres.append(
                "(items.project_id IS NULL OR items.project_id NOT IN "
                "(SELECT id FROM projects WHERE archived = 1))"
            )
        if not query.include_snoozed:
            wheres.append("(items.snoozed_until IS NULL OR items.snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if query.project_id is not None:
            wheres.append("items.project_id = ?")
            params.append(query.project_id)
        if query.is_task is not None:
            wheres.append("items.is_task = ?")
            params.append(int(query.is_task))
        if query.done is not None:
            wheres.append("items.done = ?")
            params.append(int(query.done))
        if query.due_before is not None:
            wheres.append("items.due_at < ?")
            params.append(query.due_before.isoformat())
        if query.due_after is not None:
            wheres.append("items.due_at >= ?")
            params.append(query.due_after.isoformat())
        if query.tag_ids:
            placeholders = ",".join("?" * len(query.tag_ids))
            wheres.append(
                f"items.id IN (SELECT item_id FROM item_tags WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(query.tag_ids))
            params.append(len(query.tag_ids))
        if query.ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                "WHERE d.blocked_id = items.id AND (b.done = 0 OR b.archived = 1))"
            )
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        sql.append("GROUP BY items.id")
        sql.append(
            f"ORDER BY items.{ORDER_BY_COLUMN[query.order_by]} {ORDER_DIRECTION[query.order]}"
        )
        sql.append("LIMIT ? OFFSET ?")
        params.extend([query.limit, query.offset])

        async with conn.execute(" ".join(sql), params) as cur:
            rows = await cur.fetchall()
        return [row_to_item(row, _parse_tag_csv(row["tag_ids_csv"])) for row in rows]

    # projects -----------------------------------------------------------
    async def get_project(self, project_id: ProjectId) -> Project:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)) as cur:
            row = await cur.fetchone()
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    async def create_project(self, project: Project) -> None:
        conn = self._require_conn()
        try:
            await conn.execute(
                "INSERT INTO projects(id, name, parent_id, archived, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?)",
                (
                    project.id,
                    project.name,
                    project.parent_id,
                    int(project.archived),
                    project.created_at.isoformat(),
                    project.updated_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as e:
            msg = str(e).upper()
            if "FOREIGN KEY" in msg:
                raise NotFoundError(f"parent project {project.parent_id} not found") from e
            raise ConflictError(f"project {project.id} already exists") from e

    async def update_project(self, project: Project) -> None:
        conn = self._require_conn()
        has_cycle = project.parent_id is not None and await self._project_cycle(
            project.id, project.parent_id
        )
        if has_cycle:
            raise CycleError(f"project {project.id} parent would create cycle")
        cur = await conn.execute(
            "UPDATE projects SET name=?, parent_id=?, archived=?, updated_at=? WHERE id=?",
            (
                project.name,
                project.parent_id,
                int(project.archived),
                project.updated_at.isoformat(),
                project.id,
            ),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"project {project.id} not found")

    async def _project_cycle(self, project_id: ProjectId, new_parent_id: ProjectId) -> bool:
        conn = self._require_conn()
        cursor: str | None = new_parent_id
        seen: set[str] = set()
        while cursor is not None:
            if cursor == project_id:
                return True
            if cursor in seen:
                return False
            seen.add(cursor)
            async with conn.execute("SELECT parent_id FROM projects WHERE id = ?", (cursor,)) as c:
                row = await c.fetchone()
            cursor = row[0] if row else None
        return False

    async def archive_project(self, project_id: ProjectId) -> None:
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE projects SET archived = 1, updated_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), project_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"project {project_id} not found")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        conn = self._require_conn()
        sql = "SELECT * FROM projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            return [row_to_project(r) for r in await cur.fetchall()]

    # tags ---------------------------------------------------------------
    async def get_or_create_tag(self, name: str) -> Tag:
        conn = self._require_conn()
        tag_id = new_tag_id()
        async with conn.execute(
            "INSERT INTO tags(id, name) VALUES(?, ?) "
            "ON CONFLICT(name) DO NOTHING RETURNING id, name",
            (tag_id, name),
        ) as cur:
            row = await cur.fetchone()
        if row is not None:
            return row_to_tag(row)
        async with conn.execute("SELECT * FROM tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        if row is None:
            # F13: post-INSERT-DO-NOTHING SELECT must find the row (a peer
            # inserted it concurrently). Surface any violation explicitly.
            raise AdapterError(
                backend="sqlite",
                message=f"tag {name!r} vanished between INSERT ON CONFLICT and SELECT",
            )
        return row_to_tag(row)

    async def list_tags(self) -> list[Tag]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM tags ORDER BY name") as cur:
            return [row_to_tag(r) for r in await cur.fetchall()]

    # dependencies -------------------------------------------------------
    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if await self._dep_cycle(blocker=blocker, blocked=blocked):
            raise CycleError(f"dependency {blocker}->{blocked} would create cycle")
        conn = self._require_conn()
        try:
            await conn.execute(
                "INSERT INTO dependencies(blocker_id, blocked_id) VALUES(?, ?)",
                (blocker, blocked),
            )
        except sqlite3.IntegrityError as e:
            raise AdapterError(backend=_BACKEND, message=str(e)) from e

    async def _dep_cycle(self, *, blocker: ItemId, blocked: ItemId) -> bool:
        conn = self._require_conn()
        stack: list[str] = [blocked]
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current == blocker:
                return True
            if current in seen:
                continue
            seen.add(current)
            async with conn.execute(
                "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (current,)
            ) as cur:
                rows = await cur.fetchall()
            stack.extend(r[0] for r in rows)
        return False

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker, blocked),
        )

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocker_id FROM dependencies WHERE blocked_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(ItemId(r[0]) for r in rows)

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(ItemId(r[0]) for r in rows)

    # search -------------------------------------------------------------
    async def search(self, text: str, limit: int = 50) -> list[Item]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT items.*, "
            "       COALESCE(GROUP_CONCAT(item_tags.tag_id), '') AS tag_ids_csv "
            "FROM items_fts JOIN items ON items.rowid = items_fts.rowid "
            "LEFT JOIN item_tags ON item_tags.item_id = items.id "
            "WHERE items_fts MATCH ? AND items.archived = 0 "
            "GROUP BY items.id "
            "ORDER BY rank LIMIT ?",
            (text, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [row_to_item(row, _parse_tag_csv(row["tag_ids_csv"])) for row in rows]
