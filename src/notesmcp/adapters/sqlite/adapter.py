from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from notesmcp.adapters.sqlite._row import item_to_params, row_to_item, row_to_project, row_to_tag
from notesmcp.core.errors import AdapterError, ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_tag_id
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

_BACKEND = "sqlite"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class SQLiteAdapter:
    """Async SQLite-backed StorageAdapter via aiosqlite."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    @property
    def path(self) -> Path:
        return self._path

    async def open(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self._path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA synchronous=NORMAL")
        self._conn = conn

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _pragma(self, name: str) -> Any:
        conn = self._require_conn()
        async with conn.execute(f"PRAGMA {name}") as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def migrate(self) -> None:
        conn = self._require_conn()
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        async with conn.execute("SELECT version FROM _schema_version") as cur:
            applied = {row[0] async for row in cur}
        for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
            version = int(migration.stem.split("_", 1)[0])
            if version in applied:
                continue
            sql = migration.read_text(encoding="utf-8")
            try:
                await conn.executescript(sql)
                await conn.execute(
                    "INSERT INTO _schema_version(version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
            except sqlite3.Error as e:
                raise AdapterError(
                    backend=_BACKEND, message=f"migration {version} failed: {e}"
                ) from e

    async def sync(self) -> None:
        return None

    async def backend_info(self) -> BackendInfo:
        return {"backend": _BACKEND, "identity": {"path": self._path.name}, "is_remote": False}

    async def schema_versions(self) -> list[int]:
        conn = self._require_conn()
        async with conn.execute("SELECT version FROM _schema_version ORDER BY version") as cur:
            return [row[0] async for row in cur]

    def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise AdapterError(backend=_BACKEND, message="adapter not opened")
        return self._conn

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
        conn = self._require_conn()
        try:
            await conn.execute(
                "INSERT INTO items (id, title, body, is_task, done, done_at, due_at, "
                "snoozed_until, project_id, created_at, updated_at, archived) "
                "VALUES (:id, :title, :body, :is_task, :done, :done_at, :due_at, "
                ":snoozed_until, :project_id, :created_at, :updated_at, :archived)",
                item_to_params(item),
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {item.id} already exists") from e
        await self._sync_item_tags(item.id, item.tag_ids)

    async def update_item(self, item: Item) -> None:
        conn = self._require_conn()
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
        order_col = {
            "created": "created_at",
            "updated": "updated_at",
            "due": "due_at",
            "title": "title",
        }[query.order_by]
        sql.append(f"ORDER BY items.{order_col} {'DESC' if query.order == 'desc' else 'ASC'}")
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
        async with conn.execute("SELECT * FROM tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        if row is not None:
            return row_to_tag(row)
        tag_id = new_tag_id()
        try:
            await conn.execute("INSERT INTO tags(id, name) VALUES(?, ?)", (tag_id, name))
        except sqlite3.IntegrityError:
            async with conn.execute("SELECT * FROM tags WHERE name = ?", (name,)) as cur:
                row = await cur.fetchone()
            if row is None:
                raise
            return row_to_tag(row)
        async with conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)) as cur:
            row = await cur.fetchone()
        assert row is not None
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


def _parse_tag_csv(csv: str) -> frozenset[TagId]:
    if not csv:
        return frozenset()
    return frozenset(TagId(t) for t in csv.split(","))
