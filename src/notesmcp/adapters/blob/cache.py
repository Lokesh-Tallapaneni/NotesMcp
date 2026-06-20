from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from notesmcp.adapters._sqlite_cache import PerBackendSqliteCache
from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import new_tag_id


class _Cache(PerBackendSqliteCache):
    """Async aiosqlite-backed local cache for the blob adapter."""

    _BACKEND: ClassVar[str] = "blob"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "migrations"
    _TABLE_PREFIX: ClassVar[str] = "blob"
    _DEPS_TABLE: ClassVar[str] = "blob_dependencies"
    _FTS_TABLE: ClassVar[str] = "blob_items_fts"
    _PROJECTS_TABLE: ClassVar[str | None] = "blob_projects"

    def _is_task_predicate(self, value: bool) -> tuple[str, list[Any]] | tuple[None, None]:
        return ("is_task = ?", [int(value)])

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
        if row.get("parent_id") is not None and await self.has_project_ancestor_cycle(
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
        tag_id = new_tag_id()
        async with conn.execute(
            "INSERT INTO blob_tags(id, name) VALUES(?, ?) "
            "ON CONFLICT(name) DO NOTHING RETURNING id, name",
            (tag_id, name),
        ) as cur:
            row = await cur.fetchone()
        if row is not None:
            return dict(row)
        async with conn.execute("SELECT * FROM blob_tags WHERE name=?", (name,)) as cur:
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

    # filtered reads ---------------------------------------------------------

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
        async with conn.execute("SELECT value FROM blob_sync_state WHERE key = ?", (key,)) as cur:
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

        async with conn.execute("SELECT blocker_id, blocked_id FROM blob_dependencies") as cur:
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
            await conn.execute("INSERT INTO blob_tags(id, name) VALUES (:id, :name)", t)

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
