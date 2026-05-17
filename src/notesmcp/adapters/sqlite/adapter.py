"""SQLite-backed StorageAdapter — lifecycle and migrations."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from notesmcp.core.errors import AdapterError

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
