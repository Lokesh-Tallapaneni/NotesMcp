"""SQLite-backed StorageAdapter — lifecycle, migrations, and item CRUD."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters.sqlite._row import item_to_params, row_to_item, row_to_project, row_to_tag
from notesmcp.core.errors import AdapterError, ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_tag_id
from notesmcp.core.models import Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "sqlite"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class SQLiteAdapter:
    """SQLite-backed StorageAdapter. Sync sqlite3 under the hood."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        self._conn: sqlite3.Connection | None = None

    @property
    def path(self) -> Path:
        return self._path

    def open(self) -> None:
        """Open the database file and apply connection-level pragmas."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        self._conn = conn
        logger.info("SQLiteAdapter opened", extra={"path": str(self._path)})

    def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def migrate(self) -> None:
        """Apply pending migrations in version order. Idempotent."""
        conn = self._require_conn()
        # _schema_version is owned here, not in migration files.
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {row[0] for row in conn.execute("SELECT version FROM _schema_version")}
        for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
            version = int(migration.stem.split("_", 1)[0])
            if version in applied:
                continue
            sql = migration.read_text(encoding="utf-8")
            try:
                conn.executescript(sql)
                conn.execute(
                    "INSERT INTO _schema_version(version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(UTC).isoformat()),
                )
            except sqlite3.Error as e:
                raise AdapterError(
                    backend=_BACKEND,
                    message=f"migration {version} failed: {e}",
                ) from e
            logger.info("migration applied", extra={"version": version})

    def _pragma(self, name: str) -> str | int:
        """Return the current value of a PRAGMA on this connection."""
        conn = self._require_conn()
        row = conn.execute(f"PRAGMA {name}").fetchone()
        value: str | int = row[0]
        return value

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise AdapterError(backend=_BACKEND, message="adapter not opened")
        return self._conn

    # items --------------------------------------------------------------

    def get_item(self, item_id: ItemId) -> Item:
        conn = self._require_conn()
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = frozenset(
            TagId(r[0])
            for r in conn.execute("SELECT tag_id FROM item_tags WHERE item_id = ?", (item_id,))
        )
        return row_to_item(row, tag_ids)

    def create_item(self, item: Item) -> None:
        conn = self._require_conn()
        try:
            conn.execute(
                "INSERT INTO items (id, title, body, is_task, done, done_at, due_at, "
                "snoozed_until, project_id, created_at, updated_at, archived) "
                "VALUES (:id, :title, :body, :is_task, :done, :done_at, :due_at, "
                ":snoozed_until, :project_id, :created_at, :updated_at, :archived)",
                item_to_params(item),
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {item.id} already exists") from e
        self._sync_item_tags(item.id, item.tag_ids)

    def update_item(self, item: Item) -> None:
        conn = self._require_conn()
        cur = conn.execute(
            "UPDATE items SET title=:title, body=:body, is_task=:is_task, done=:done, "
            "done_at=:done_at, due_at=:due_at, snoozed_until=:snoozed_until, "
            "project_id=:project_id, created_at=:created_at, updated_at=:updated_at, "
            "archived=:archived WHERE id=:id",
            item_to_params(item),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"item {item.id} not found")
        self._sync_item_tags(item.id, item.tag_ids)

    def _sync_item_tags(self, item_id: ItemId, tag_ids: frozenset[TagId]) -> None:
        conn = self._require_conn()
        conn.execute("DELETE FROM item_tags WHERE item_id = ?", (item_id,))
        conn.executemany(
            "INSERT INTO item_tags(item_id, tag_id) VALUES (?, ?)",
            [(item_id, tid) for tid in tag_ids],
        )

    def archive_item(self, item_id: ItemId) -> None:
        conn = self._require_conn()
        cur = conn.execute(
            "UPDATE items SET archived = 1, updated_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"item {item_id} not found")

    def find_items(self, query: ItemQuery) -> list[Item]:
        conn = self._require_conn()
        sql: list[str] = ["SELECT items.* FROM items"]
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
                f"items.id IN (SELECT item_id FROM item_tags "
                f"WHERE tag_id IN ({placeholders}) "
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
        order_col = {
            "created": "created_at",
            "updated": "updated_at",
            "due": "due_at",
            "title": "title",
        }[query.order_by]
        sql.append(f"ORDER BY items.{order_col} {'DESC' if query.order == 'desc' else 'ASC'}")
        sql.append("LIMIT ? OFFSET ?")
        params.extend([query.limit, query.offset])

        rows = conn.execute(" ".join(sql), params).fetchall()
        results = []
        for row in rows:
            tag_ids = frozenset(
                TagId(r[0])
                for r in conn.execute(
                    "SELECT tag_id FROM item_tags WHERE item_id = ?", (row["id"],)
                )
            )
            results.append(row_to_item(row, tag_ids))
        return results

    # projects -----------------------------------------------------------

    def get_project(self, project_id: ProjectId) -> Project:
        conn = self._require_conn()
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    def create_project(self, project: Project) -> None:
        conn = self._require_conn()
        try:
            conn.execute(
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

    def update_project(self, project: Project) -> None:
        conn = self._require_conn()
        if project.parent_id is not None and self._project_cycle(project.id, project.parent_id):
            raise CycleError(f"project {project.id} parent would create cycle")
        cur = conn.execute(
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

    def _project_cycle(self, project_id: ProjectId, new_parent_id: ProjectId) -> bool:
        conn = self._require_conn()
        cursor: str | None = new_parent_id
        seen: set[str] = set()
        while cursor is not None:
            if cursor == project_id:
                return True
            if cursor in seen:
                return False
            seen.add(cursor)
            row = conn.execute("SELECT parent_id FROM projects WHERE id = ?", (cursor,)).fetchone()
            cursor = row[0] if row else None
        return False

    def archive_project(self, project_id: ProjectId) -> None:
        conn = self._require_conn()
        cur = conn.execute(
            "UPDATE projects SET archived = 1, updated_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), project_id),
        )
        if cur.rowcount == 0:
            raise NotFoundError(f"project {project_id} not found")

    def list_projects(self, include_archived: bool = False) -> list[Project]:
        conn = self._require_conn()
        sql = "SELECT * FROM projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY LOWER(name)"
        return [row_to_project(r) for r in conn.execute(sql)]

    # tags ---------------------------------------------------------------

    def get_or_create_tag(self, name: str) -> Tag:
        conn = self._require_conn()
        row = conn.execute("SELECT * FROM tags WHERE name = ?", (name,)).fetchone()
        if row is not None:
            return row_to_tag(row)
        tag_id = new_tag_id()
        try:
            conn.execute("INSERT INTO tags(id, name) VALUES(?, ?)", (tag_id, name))
        except sqlite3.IntegrityError:
            # race / unique violation — re-read
            row = conn.execute("SELECT * FROM tags WHERE name = ?", (name,)).fetchone()
            if row is None:
                raise
            return row_to_tag(row)
        row = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
        return row_to_tag(row)

    def list_tags(self) -> list[Tag]:
        conn = self._require_conn()
        return [row_to_tag(r) for r in conn.execute("SELECT * FROM tags ORDER BY name")]

    # dependencies -------------------------------------------------------

    def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if self._dep_cycle(blocker=blocker, blocked=blocked):
            raise CycleError(f"dependency {blocker}->{blocked} would create cycle")
        conn = self._require_conn()
        try:
            conn.execute(
                "INSERT INTO dependencies(blocker_id, blocked_id) VALUES(?, ?)",
                (blocker, blocked),
            )
        except sqlite3.IntegrityError as e:
            raise AdapterError(backend="sqlite", message=str(e)) from e

    def _dep_cycle(self, *, blocker: ItemId, blocked: ItemId) -> bool:
        conn = self._require_conn()
        # Reachable from `blocked` via blocked-edges. If blocker reachable, adding cycles.
        stack: list[str] = [blocked]
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current == blocker:
                return True
            if current in seen:
                continue
            seen.add(current)
            for row in conn.execute(
                "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (current,)
            ):
                stack.append(row[0])
        return False

    def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        conn = self._require_conn()
        conn.execute(
            "DELETE FROM dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker, blocked),
        )

    def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        conn = self._require_conn()
        return sorted(
            ItemId(r[0])
            for r in conn.execute(
                "SELECT blocker_id FROM dependencies WHERE blocked_id = ?", (item_id,)
            )
        )

    def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        conn = self._require_conn()
        return sorted(
            ItemId(r[0])
            for r in conn.execute(
                "SELECT blocked_id FROM dependencies WHERE blocker_id = ?", (item_id,)
            )
        )

    # search -------------------------------------------------------------

    def search(self, text: str, limit: int = 50) -> list[Item]:
        conn = self._require_conn()
        rows = conn.execute(
            "SELECT items.* FROM items_fts JOIN items ON items.rowid = items_fts.rowid "
            "WHERE items_fts MATCH ? AND items.archived = 0 "
            "ORDER BY rank LIMIT ?",
            (text, limit),
        ).fetchall()
        results: list[Item] = []
        for row in rows:
            tag_ids = frozenset(
                TagId(r[0])
                for r in conn.execute(
                    "SELECT tag_id FROM item_tags WHERE item_id = ?", (row["id"],)
                )
            )
            results.append(row_to_item(row, tag_ids))
        return results
