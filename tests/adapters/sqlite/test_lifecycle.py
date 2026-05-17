import sqlite3
from pathlib import Path

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter


def test_open_creates_file(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    adapter = SQLiteAdapter(path=db)
    adapter.open()
    adapter.migrate()
    assert db.exists()
    adapter.close()


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    a1 = SQLiteAdapter(path=db)
    a1.open()
    a1.migrate()
    a1.close()
    a2 = SQLiteAdapter(path=db)
    a2.open()
    a2.migrate()  # must not raise
    a2.close()


def test_pragmas_applied(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    adapter = SQLiteAdapter(path=db)
    adapter.open()
    adapter.migrate()
    # journal_mode=WAL persists at the file level — readable from a second connection.
    conn = sqlite3.connect(db)
    journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()
    # foreign_keys is a per-connection pragma; verify via the adapter's own connection.
    fk = adapter._pragma("foreign_keys")
    adapter.close()
    assert journal_mode.lower() == "wal"
    assert fk == 1


def test_schema_version_recorded(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    adapter = SQLiteAdapter(path=db)
    adapter.open()
    adapter.migrate()
    conn = sqlite3.connect(db)
    versions = [
        row[0] for row in conn.execute("SELECT version FROM _schema_version ORDER BY version")
    ]
    conn.close()
    adapter.close()
    assert versions == [1]
