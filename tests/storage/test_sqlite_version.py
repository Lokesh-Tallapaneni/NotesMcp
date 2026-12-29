"""A SQLite too old for the shared SQL is refused at open, before a database file is made."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.storage.sqlite.driver import SqliteDatabase


async def test_an_old_sqlite_is_refused_and_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ubuntu 22.04 has 3.37: a new database failed halfway through its migrations there."""
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 37, 2))
    path = tmp_path / "new" / "notes.db"
    with pytest.raises(ConfigError, match=r"SQLite 3\.39 or newer"):
        await SqliteDatabase(path).open()
    assert not path.parent.exists()


async def test_the_oldest_supported_sqlite_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 39, 0))
    database = SqliteDatabase(tmp_path / "notes.db")
    await database.open()
    await database.close()
