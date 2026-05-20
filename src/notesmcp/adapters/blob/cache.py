from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from notesmcp.core.errors import AdapterError, ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import new_tag_id

_BACKEND = "blob"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class _Cache:
    """Async aiosqlite-backed local cache for the blob adapter."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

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

    async def schema_versions(self) -> list[int]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT version FROM _schema_version ORDER BY version"
        ) as cur:
            return [row[0] async for row in cur]

    def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise AdapterError(backend=_BACKEND, message="cache not opened")
        return self._conn

    # items ------------------------------------------------------------------

    async def create_item(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        try:
            await conn.execute(
                "INSERT INTO blob_items "
                "(id, title, body, is_task, done, done_at, due_at, snoozed_until, "
                "project_id, created_at, updated_at, archived) "
                "VALUES (:id, :title, :body, :is_task, :done, :done_at, :due_at, "
                ":snoozed_until, :project_id, :created_at, :updated_at, :archived)",
                row,
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {row['id']} already exists") from e

    async def update_item(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE blob_items SET title=:title, body=:body, is_task=:is_task, done=:done, "
            "done_at=:done_at, due_at=:due_at, snoozed_until=:snoozed_until, "
            "project_id=:project_id, created_at=:created_at, updated_at=:updated_at, "
            "archived=:archived WHERE id=:id",
            row,
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"item {row['id']} not found")

    async def archive_item(self, item_id: str) -> None:
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE blob_items SET archived=1, updated_at=? WHERE id=?",
            (datetime.now(UTC).isoformat(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"item {item_id} not found")

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM blob_items WHERE id=?", (item_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    # projects ---------------------------------------------------------------

    async def create_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        try:
            await conn.execute(
                "INSERT INTO blob_projects(id, name, parent_id, archived, created_at, updated_at) "
                "VALUES (:id, :name, :parent_id, :archived, :created_at, :updated_at)",
                row,
            )
        except sqlite3.IntegrityError as e:
            msg = str(e).upper()
            if "FOREIGN KEY" in msg:
                raise NotFoundError(f"parent project {row['parent_id']} not found") from e
            raise ConflictError(f"project {row['id']} already exists") from e

    async def update_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        if row.get("parent_id") is not None and await self._project_cycle(
            row["id"], row["parent_id"]
        ):
            raise CycleError(f"project {row['id']} parent would create cycle")
        cur = await conn.execute(
            "UPDATE blob_projects SET name=:name, parent_id=:parent_id, archived=:archived, "
            "updated_at=:updated_at WHERE id=:id",
            row,
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"project {row['id']} not found")

    async def _project_cycle(self, project_id: str, new_parent_id: str) -> bool:
        conn = self._require_conn()
        cursor: str | None = new_parent_id
        seen: set[str] = set()
        while cursor is not None:
            if cursor == project_id:
                return True
            if cursor in seen:
                return False
            seen.add(cursor)
            async with conn.execute(
                "SELECT parent_id FROM blob_projects WHERE id=?", (cursor,)
            ) as c:
                r = await c.fetchone()
            cursor = r[0] if r else None
        return False

    async def archive_project(self, project_id: str) -> None:
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE blob_projects SET archived=1, updated_at=? WHERE id=?",
            (datetime.now(UTC).isoformat(), project_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"project {project_id} not found")

    async def get_project_row(self, project_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM blob_projects WHERE id=?", (project_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    # tags -------------------------------------------------------------------

    async def get_or_create_tag_row(self, name: str) -> dict[str, Any]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM blob_tags WHERE name=?", (name,)) as cur:
            row = await cur.fetchone()
        if row is not None:
            return dict(row)
        tag_id = new_tag_id()
        try:
            await conn.execute("INSERT INTO blob_tags(id, name) VALUES(?, ?)", (tag_id, name))
        except sqlite3.IntegrityError:
            async with conn.execute("SELECT * FROM blob_tags WHERE name=?", (name,)) as cur:
                row = await cur.fetchone()
            if row is None:
                raise
            return dict(row)
        async with conn.execute("SELECT * FROM blob_tags WHERE id=?", (tag_id,)) as cur:
            row = await cur.fetchone()
        assert row is not None
        return dict(row)

    async def get_tag_row(self, tag_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM blob_tags WHERE id=?", (tag_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    # item-tag membership ----------------------------------------------------

    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM blob_item_tags WHERE item_id=?", (item_id,))
        await conn.executemany(
            "INSERT INTO blob_item_tags(item_id, tag_id) VALUES(?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM blob_item_tags WHERE item_id=?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)

    # dependencies -----------------------------------------------------------

    async def add_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO blob_dependencies(blocker_id, blocked_id) VALUES (?, ?)",
            (blocker_id, blocked_id),
        )

    async def remove_dependency(self, blocker_id: str, blocked_id: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM blob_dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )

    async def list_blockers(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocker_id FROM blob_dependencies WHERE blocked_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def list_blocked_by(self, item_id: str) -> list[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blocked_id FROM blob_dependencies WHERE blocker_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sorted(r[0] for r in rows)

    async def has_dep_cycle(self, blocker_id: str, blocked_id: str) -> bool:
        """BFS downstream from blocked_id; returns True if blocker_id is reachable."""
        conn = self._require_conn()
        stack: list[str] = [blocked_id]
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current == blocker_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            async with conn.execute(
                "SELECT blocked_id FROM blob_dependencies WHERE blocker_id = ?", (current,)
            ) as cur:
                rows = await cur.fetchall()
            stack.extend(r[0] for r in rows)
        return False

    # filtered reads ---------------------------------------------------------

    async def find_item_rows(
        self,
        *,
        project_id: str | None = None,
        tag_ids: frozenset[str] = frozenset(),
        is_task: bool | None = None,
        done: bool | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        include_snoozed: bool = False,
        include_archived: bool = False,
        ready_only: bool = False,
        limit: int = 100,
        offset: int = 0,
        order_by: str = "updated",
        order: str = "desc",
    ) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql: list[str] = [
            "SELECT blob_items.*, "
            "COALESCE(GROUP_CONCAT(blob_item_tags.tag_id), '') AS tag_ids_csv "
            "FROM blob_items",
            "LEFT JOIN blob_item_tags ON blob_item_tags.item_id = blob_items.id",
        ]
        params: list[Any] = []
        wheres: list[str] = []

        if not include_archived:
            wheres.append("blob_items.archived = 0")
        if not include_snoozed:
            wheres.append("(blob_items.snoozed_until IS NULL OR blob_items.snoozed_until <= ?)")
            params.append(datetime.now(UTC).isoformat())
        if project_id is not None:
            wheres.append("blob_items.project_id = ?")
            params.append(project_id)
        if is_task is not None:
            wheres.append("blob_items.is_task = ?")
            params.append(int(is_task))
        if done is not None:
            wheres.append("blob_items.done = ?")
            params.append(int(done))
        if due_before is not None:
            wheres.append("blob_items.due_at < ?")
            params.append(due_before)
        if due_after is not None:
            wheres.append("blob_items.due_at >= ?")
            params.append(due_after)
        if tag_ids:
            placeholders = ",".join("?" * len(tag_ids))
            wheres.append(
                f"blob_items.id IN ("
                f"SELECT item_id FROM blob_item_tags WHERE tag_id IN ({placeholders}) "
                f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend(list(tag_ids))
            params.append(len(tag_ids))
        if ready_only:
            wheres.append(
                "NOT EXISTS (SELECT 1 FROM blob_dependencies d JOIN blob_items b "
                "ON b.id = d.blocker_id WHERE d.blocked_id = blob_items.id "
                "AND (b.done = 0 OR b.archived = 1))"
            )
        if wheres:
            sql.append("WHERE " + " AND ".join(wheres))
        sql.append("GROUP BY blob_items.id")
        order_col = {
            "created": "created_at",
            "updated": "updated_at",
            "due": "due_at",
            "title": "title",
        }[order_by]
        sql.append(f"ORDER BY blob_items.{order_col} {'DESC' if order == 'desc' else 'ASC'}")
        sql.append("LIMIT ? OFFSET ?")
        params.extend([limit, offset])

        async with conn.execute(" ".join(sql), params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def search_item_rows(self, text: str, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT blob_items.*, "
            "COALESCE(GROUP_CONCAT(blob_item_tags.tag_id), '') AS tag_ids_csv "
            "FROM blob_items_fts JOIN blob_items ON blob_items.rowid = blob_items_fts.rowid "
            "LEFT JOIN blob_item_tags ON blob_item_tags.item_id = blob_items.id "
            "WHERE blob_items_fts MATCH ? AND blob_items.archived = 0 "
            "GROUP BY blob_items.id ORDER BY rank LIMIT ?",
            (text, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_project_rows(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        sql = "SELECT * FROM blob_projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        async with conn.execute(sql) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM blob_tags ORDER BY name") as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # sync state -------------------------------------------------------------

    async def get_sync_state(self, key: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT value FROM blob_sync_state WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_sync_state(self, key: str, value: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO blob_sync_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # dump / load ------------------------------------------------------------

    async def dump_all(self) -> dict[str, list[dict[str, Any]]]:
        """Export every row in every table; no filters, includes archived."""
        conn = self._require_conn()

        async with conn.execute("SELECT * FROM blob_items") as cur:
            item_rows = await cur.fetchall()

        # resolve tag_ids per item
        items: list[dict[str, Any]] = []
        for row in item_rows:
            d = dict(row)
            async with conn.execute(
                "SELECT tag_id FROM blob_item_tags WHERE item_id = ?", (d["id"],)
            ) as cur:
                tag_rows = await cur.fetchall()
            d["tag_ids"] = [r[0] for r in tag_rows]
            items.append(d)

        async with conn.execute("SELECT * FROM blob_projects") as cur:
            projects = [dict(r) for r in await cur.fetchall()]

        async with conn.execute("SELECT * FROM blob_tags") as cur:
            tags = [dict(r) for r in await cur.fetchall()]

        async with conn.execute(
            "SELECT blocker_id, blocked_id FROM blob_dependencies"
        ) as cur:
            deps = [dict(r) for r in await cur.fetchall()]

        return {"items": items, "projects": projects, "tags": tags, "dependencies": deps}

    async def load_all(self, doc: dict[str, list[dict[str, Any]]]) -> None:
        """Wipe all tables and bulk-insert from doc. FK order matters."""
        conn = self._require_conn()
        # delete in FK-safe order
        await conn.execute("DELETE FROM blob_item_tags")
        await conn.execute("DELETE FROM blob_dependencies")
        await conn.execute("DELETE FROM blob_items")
        await conn.execute("DELETE FROM blob_tags")
        await conn.execute("DELETE FROM blob_projects")

        for p in doc.get("projects", []):
            await conn.execute(
                "INSERT INTO blob_projects(id, name, parent_id, archived, created_at, updated_at) "
                "VALUES (:id, :name, :parent_id, :archived, :created_at, :updated_at)",
                p,
            )

        for t in doc.get("tags", []):
            await conn.execute(
                "INSERT INTO blob_tags(id, name) VALUES (:id, :name)", t
            )

        for item in doc.get("items", []):
            item_row = {k: v for k, v in item.items() if k != "tag_ids"}
            tag_ids: list[str] = item.get("tag_ids", [])
            await conn.execute(
                "INSERT INTO blob_items "
                "(id, title, body, is_task, done, done_at, due_at, snoozed_until, "
                "project_id, created_at, updated_at, archived) "
                "VALUES (:id, :title, :body, :is_task, :done, :done_at, :due_at, "
                ":snoozed_until, :project_id, :created_at, :updated_at, :archived)",
                item_row,
            )
            await conn.executemany(
                "INSERT INTO blob_item_tags(item_id, tag_id) VALUES (?, ?)",
                [(item_row["id"], tid) for tid in tag_ids],
            )

        for dep in doc.get("dependencies", []):
            await conn.execute(
                "INSERT INTO blob_dependencies(blocker_id, blocked_id) "
                "VALUES (:blocker_id, :blocked_id)",
                dep,
            )
