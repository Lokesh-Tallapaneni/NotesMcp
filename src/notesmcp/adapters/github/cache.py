from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from notesmcp.core.errors import AdapterError

_BACKEND = "github"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class _Cache:
    """Async aiosqlite-backed local cache for the GitHub adapter."""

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

    # Items ---------------------------------------------------------------
    async def upsert_item(self, row: dict[str, Any]) -> None:
        """Insert or replace an item row. row must include every column."""
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_items
              (id, gh_number, title, body, state, closed_at, due_at, snoozed_until,
               project_id, created_at, updated_at, archived, etag)
            VALUES (:id, :gh_number, :title, :body, :state, :closed_at, :due_at,
                    :snoozed_until, :project_id, :created_at, :updated_at, :archived, :etag)
            ON CONFLICT(id) DO UPDATE SET
              gh_number=excluded.gh_number, title=excluded.title, body=excluded.body,
              state=excluded.state, closed_at=excluded.closed_at,
              due_at=excluded.due_at, snoozed_until=excluded.snoozed_until,
              project_id=excluded.project_id, created_at=excluded.created_at,
              updated_at=excluded.updated_at, archived=excluded.archived,
              etag=excluded.etag
            """,
            row,
        )

    async def get_item_row(self, item_id: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM gh_items WHERE id = ?", (item_id,)
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_item_id_by_gh_number(self, gh_number: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_items WHERE gh_number = ?", (gh_number,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_archived(self, item_id: str, archived: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "UPDATE gh_items SET archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, datetime.now(UTC).isoformat(), item_id),
        )

    # Projects ------------------------------------------------------------
    async def upsert_project(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_projects (id, gh_milestone_id, name, archived, created_at, updated_at)
            VALUES (:id, :gh_milestone_id, :name, :archived, :created_at, :updated_at)
            ON CONFLICT(id) DO UPDATE SET
              gh_milestone_id=excluded.gh_milestone_id, name=excluded.name,
              archived=excluded.archived, updated_at=excluded.updated_at
            """,
            row,
        )

    async def get_project_id_by_gh_milestone_id(self, gh_id: int) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_projects WHERE gh_milestone_id = ?", (gh_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_project_gh_id(self, project_id: str) -> int | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT gh_milestone_id FROM gh_projects WHERE id = ?", (project_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # Tags ----------------------------------------------------------------
    async def upsert_tag(self, row: dict[str, Any]) -> None:
        conn = self._require_conn()
        await conn.execute(
            """
            INSERT INTO gh_tags (id, gh_label_id, name)
            VALUES (:id, :gh_label_id, :name)
            ON CONFLICT(id) DO UPDATE SET
              gh_label_id=excluded.gh_label_id, name=excluded.name
            """,
            row,
        )

    async def get_tag_id_by_name(self, name: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT id FROM gh_tags WHERE name = ?", (name,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def get_tag_name(self, tag_id: str) -> str | None:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT name FROM gh_tags WHERE id = ?", (tag_id,)
        ) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_item_tag_ids(self, item_id: str, tag_ids: set[str]) -> None:
        """Replace the full tag set for an item."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM gh_item_tags WHERE item_id = ?", (item_id,))
        await conn.executemany(
            "INSERT INTO gh_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def add_item_tags(self, item_id: str, tag_ids: set[str]) -> None:
        conn = self._require_conn()
        await conn.executemany(
            "INSERT OR IGNORE INTO gh_item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    async def remove_item_tags(self, item_id: str, tag_ids: set[str]) -> None:
        conn = self._require_conn()
        if not tag_ids:
            return
        placeholders = ",".join("?" * len(tag_ids))
        await conn.execute(
            f"DELETE FROM gh_item_tags WHERE item_id = ? AND tag_id IN ({placeholders})",
            (item_id, *tag_ids),
        )

    async def get_item_tag_ids(self, item_id: str) -> frozenset[str]:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT tag_id FROM gh_item_tags WHERE item_id = ?", (item_id,)
        ) as cur:
            rows = await cur.fetchall()
        return frozenset(r[0] for r in rows)
